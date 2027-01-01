"""Asyncio telnet client for local HavenMUD sessions with GMCP and IAC GA framing."""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field
from typing import Any, Optional

# Telnet protocol bytes
IAC = 255
DONT = 254
DO = 253
WONT = 252
WILL = 251
SB = 250
GA = 249
SE = 240
GMCP = 201

LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
# ROM/Haven colour codes: {x or `x (double literal escapes handled)
_ROM_COLOUR_RE = re.compile(r"\{[a-zA-Z0-9{}]")


def strip_ansi(text: str) -> str:
    """Strip ANSI escape sequences and normalize CRLF to LF."""
    text = text.replace("\r\n", "\n").replace("\r", "")
    text = _ANSI_RE.sub("", text)
    return text


def _ensure_loopback(host: str) -> None:
    if host.strip().lower() not in LOOPBACK_HOSTS:
        raise ValueError(
            f"Refusing non-loopback host {host!r}. mudagent only connects to localhost/127.0.0.1/::1."
        )


@dataclass
class MudResponse:
    """Result of sending a command (or draining idle output)."""

    text: str
    idle: str = ""
    gmcp: dict[str, Any] = field(default_factory=dict)
    timed_out: bool = False


class MudClient:
    """Asyncio telnet client with background idle buffering, GMCP parsing, and IAC GA framing."""

    def __init__(self, host: str = "127.0.0.1", port: int = 4050) -> None:
        _ensure_loopback(host)
        self.host = host
        self.port = port
        self._reader: Optional[asyncio.StreamReader] = None
        self._writer: Optional[asyncio.StreamWriter] = None
        self._reader_task: Optional[asyncio.Task[None]] = None

        self._buffer: list[str] = []
        self._raw_buffer = bytearray()
        self._data_event = asyncio.Event()
        self._ga_event = asyncio.Event()
        self._closed = False
        self.gmcp: dict[str, Any] = {}
        self.gmcp_updates: dict[str, Any] = {}

    @property
    def connected(self) -> bool:
        return self._writer is not None and not self._closed

    async def connect(self, timeout: float = 5.0) -> None:
        _ensure_loopback(self.host)
        self._reader, self._writer = await asyncio.wait_for(
            asyncio.open_connection(self.host, self.port), timeout=timeout
        )
        self._closed = False
        self._reader_task = asyncio.create_task(self._read_loop())

    async def close(self) -> None:
        self._closed = True
        if self._reader_task is not None:
            self._reader_task.cancel()
            try:
                await self._reader_task
            except asyncio.CancelledError:
                pass
            self._reader_task = None
        if self._writer is not None:
            self._writer.close()
            try:
                await self._writer.wait_closed()
            except OSError:
                pass
            self._writer = None
        self._reader = None

    async def _send_raw(self, data: bytes) -> None:
        if self._writer is None or self._closed:
            raise ConnectionError("Not connected to MUD server")
        self._writer.write(data)
        await self._writer.drain()

    async def _send_gmcp(self, package: str, payload: Any = None) -> None:
        body = package if payload is None else f"{package} {json.dumps(payload)}"
        await self._send_raw(bytes([IAC, SB, GMCP]) + body.encode("utf-8") + bytes([IAC, SE]))

    async def _read_loop(self) -> None:
        assert self._reader is not None
        try:
            while not self._closed:
                chunk = await self._reader.read(4096)
                if not chunk:
                    break
                await self._process_bytes(chunk)
        except asyncio.CancelledError:
            raise
        except OSError:
            pass
        finally:
            self._closed = True
            self._data_event.set()
            self._ga_event.set()

    async def _process_bytes(self, data: bytes) -> None:
        text_bytes = bytearray()
        i = 0
        n = len(data)
        while i < n:
            b = data[i]
            if b != IAC:
                text_bytes.append(b)
                i += 1
                continue

            if i + 1 >= n:
                break
            cmd = data[i + 1]
            if cmd == IAC:
                text_bytes.append(IAC)
                i += 2
            elif cmd == GA:
                if text_bytes:
                    self._append_text(bytes(text_bytes))
                    text_bytes.clear()
                self._ga_event.set()
                i += 2
            elif cmd in (WILL, WONT, DO, DONT):
                if i + 2 >= n:
                    break
                opt = data[i + 2]
                if cmd == WILL and opt == GMCP:
                    await self._send_raw(bytes([IAC, DO, GMCP]))
                    await self._send_gmcp(
                        "Core.Hello", {"client": "mudagent", "version": "0.1.0"}
                    )
                    await self._send_gmcp("Core.Supports.Set", ["Room 1", "Char 1"])
                i += 3
            elif cmd == SB:
                # Find IAC SE
                end = data.find(bytes([IAC, SE]), i + 2)
                if end == -1:
                    break
                opt = data[i + 2] if i + 2 < end else -1
                if opt == GMCP:
                    payload_bytes = data[i + 3 : end]
                    self._handle_gmcp(payload_bytes)
                i = end + 2
            else:
                i += 2

        if text_bytes:
            self._append_text(bytes(text_bytes))

    def _append_text(self, raw: bytes) -> None:
        decoded = strip_ansi(raw.decode("utf-8", errors="replace"))
        if decoded:
            self._buffer.append(decoded)
            self._data_event.set()

    def _handle_gmcp(self, payload_bytes: bytes) -> None:
        msg = payload_bytes.decode("utf-8", errors="replace").strip()
        if not msg:
            return
        parts = msg.split(" ", 1)
        pkg = parts[0]
        if len(parts) == 2:
            try:
                value = json.loads(parts[1])
            except json.JSONDecodeError:
                value = parts[1]
        else:
            value = {}
        self.gmcp[pkg] = value
        self.gmcp_updates[pkg] = value

    def drain(self) -> str:
        """Return and clear buffered text without writing to the socket."""
        out = "".join(self._buffer)
        self._buffer.clear()
        self._data_event.clear()
        return out

    def drain_gmcp_updates(self) -> dict[str, Any]:
        updates = dict(self.gmcp_updates)
        self.gmcp_updates.clear()
        return updates

    async def wait_for(self, pattern: str, timeout: float = 5.0) -> str:
        """Accumulate incoming text until `pattern` (regex) matches or timeout expires."""
        regex = re.compile(pattern, re.IGNORECASE | re.DOTALL)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        accumulated = self.drain()
        if regex.search(accumulated):
            return accumulated

        while True:
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise TimeoutError(
                    f"Timed out after {timeout}s waiting for pattern {pattern!r}. "
                    f"Received so far:\n{accumulated[-800:]}"
                )
            self._data_event.clear()
            try:
                await asyncio.wait_for(self._data_event.wait(), timeout=remaining)
            except asyncio.TimeoutError:
                continue
            chunk = self.drain()
            if chunk:
                accumulated += chunk
                if regex.search(accumulated):
                    return accumulated
            if self._closed:
                if regex.search(accumulated):
                    return accumulated
                raise ConnectionError(
                    f"Connection closed while waiting for {pattern!r}. Received:\n{accumulated[-800:]}"
                )

    async def send_line(self, line: str) -> None:
        await self._send_raw((line + "\r\n").encode("utf-8"))

    async def send(self, command: str = "", timeout: float = 2.0) -> MudResponse:
        """Send a command and wait for IAC GA (or timeout). Empty command drains idle output."""
        if command == "":
            return MudResponse(
                text=self.drain(),
                idle="",
                gmcp=self.drain_gmcp_updates(),
                timed_out=False,
            )

        idle = self.drain()
        self.drain_gmcp_updates()
        self._ga_event.clear()
        await self.send_line(command)

        timed_out = False
        try:
            await asyncio.wait_for(self._ga_event.wait(), timeout=timeout)
        except asyncio.TimeoutError:
            timed_out = True

        # Give a tiny grace window for any trailing bytes queued right with GA
        await asyncio.sleep(0.02)
        text = self.drain()
        gmcp = self.drain_gmcp_updates()
        return MudResponse(text=text, idle=idle, gmcp=gmcp, timed_out=timed_out)
