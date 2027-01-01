"""Isolated local HavenMUD (src/rom) server spawner."""

from __future__ import annotations

import atexit
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Optional

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_ROM_BIN = REPO_ROOT / "src" / "rom"
DEFAULT_FIXTURES_DIR = REPO_ROOT / "tools" / "mudagent" / "fixtures" / "player"

_ACTIVE_SERVERS: set[MudServer] = set()


def _is_port_free(port: int, host: str = "127.0.0.1") -> bool:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind((host, port))
        return True
    except OSError:
        return False
    finally:
        sock.close()


def find_free_port_pair(host: str = "127.0.0.1", start: int = 4100, end: int = 4900) -> int:
    """Return a port where both `port` (game) and `port + 1` (bot socket) are free."""
    for port in range(start, end, 2):
        if _is_port_free(port, host) and _is_port_free(port + 1, host):
            return port
    raise RuntimeError(f"No free port pair found in {start}..{end} on {host}")


def _cleanup_all() -> None:
    for server in list(_ACTIVE_SERVERS):
        server.stop()


atexit.register(_cleanup_all)


class MudServer:
    """Spawns src/rom inside an isolated temp directory replicating ROM's ../ layout."""

    def __init__(
        self,
        port: int = 0,
        *,
        rom_bin: Path = DEFAULT_ROM_BIN,
        repo_root: Path = REPO_ROOT,
        fixtures_dir: Optional[Path] = DEFAULT_FIXTURES_DIR,
        startup_timeout: float = 15.0,
    ) -> None:
        self.requested_port = port
        self.host = "127.0.0.1"
        self.port: Optional[int] = None
        self.rom_bin = Path(rom_bin)
        self.repo_root = Path(repo_root)
        self.fixtures_dir = Path(fixtures_dir) if fixtures_dir is not None else None
        self.startup_timeout = startup_timeout

        self._tmpdir: Optional[Path] = None
        self._proc: Optional[subprocess.Popen[bytes]] = None
        self._log_file = None

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    @property
    def runtime_dir(self) -> Optional[Path]:
        return self._tmpdir

    @property
    def log_path(self) -> Optional[Path]:
        return self._tmpdir / "log" / "rom.log" if self._tmpdir else None

    def start(self) -> int:
        if self.running and self.port is not None:
            return self.port

        if not self.rom_bin.is_file():
            raise FileNotFoundError(
                f"ROM binary not found at {self.rom_bin}. Build it first with: make -C src -j2"
            )

        if self.requested_port == 0:
            self.port = find_free_port_pair(self.host)
        else:
            if not _is_port_free(self.requested_port, self.host):
                raise RuntimeError(f"Port {self.requested_port} is already in use on {self.host}")
            if not _is_port_free(self.requested_port + 1, self.host):
                raise RuntimeError(
                    f"Bot port {self.requested_port + 1} (port+1) is already in use on {self.host}"
                )
            self.port = self.requested_port

        self._tmpdir = Path(tempfile.mkdtemp(prefix=f"mudagent_{self.port}_"))
        (self._tmpdir / "src").mkdir()
        (self._tmpdir / "gods").mkdir()
        (self._tmpdir / "log").mkdir()
        (self._tmpdir / "player" / "bk").mkdir(parents=True)

        shutil.copytree(self.repo_root / "area", self._tmpdir / "area")
        shutil.copytree(self.repo_root / "data", self._tmpdir / "data")

        if self.fixtures_dir and self.fixtures_dir.is_dir():
            for item in self.fixtures_dir.iterdir():
                if item.is_file() and not item.name.startswith("."):
                    shutil.copy2(item, self._tmpdir / "player" / item.name)

        log_path = self._tmpdir / "log" / "rom.log"
        self._log_file = open(log_path, "wb")

        self._proc = subprocess.Popen(
            [str(self.rom_bin), str(self.port)],
            cwd=str(self._tmpdir / "src"),
            stdout=self._log_file,
            stderr=subprocess.STDOUT,
        )
        _ACTIVE_SERVERS.add(self)

        deadline = time.monotonic() + self.startup_timeout
        while time.monotonic() < deadline:
            if self._proc.poll() is not None:
                tail = self._read_log_tail()
                self.stop()
                raise RuntimeError(
                    f"src/rom exited early with code {self._proc.returncode if self._proc else '?'}.\n{tail}"
                )
            try:
                with socket.create_connection((self.host, self.port), timeout=0.2):
                    return self.port
            except OSError:
                time.sleep(0.1)

        tail = self._read_log_tail()
        self.stop()
        raise TimeoutError(
            f"src/rom did not accept connections on {self.host}:{self.port} "
            f"within {self.startup_timeout}s.\n{tail}"
        )

    def _read_log_tail(self, limit: int = 2000) -> str:
        if not self.log_path or not self.log_path.is_file():
            return ""
        try:
            text = self.log_path.read_text(errors="replace")
            return text[-limit:]
        except OSError:
            return ""

    def stop(self) -> None:
        _ACTIVE_SERVERS.discard(self)
        proc = self._proc
        self._proc = None
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    pass

        if self._log_file is not None:
            try:
                self._log_file.close()
            except OSError:
                pass
            self._log_file = None

        if self._tmpdir is not None:
            shutil.rmtree(self._tmpdir, ignore_errors=True)
            self._tmpdir = None

        self.port = None

    def __enter__(self) -> MudServer:
        self.start()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.stop()
