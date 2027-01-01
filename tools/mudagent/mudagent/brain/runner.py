"""Hybrid event-driven + heartbeat brain runner with anomaly log and read-only fuzzer."""

from __future__ import annotations

import asyncio
import json
import random
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from ..client import MudClient
from .config import PersonaConfig
from .guardrails import Guardrails
from .llm import LLMClient
from .memory import BrainMemory
from .rag import HavenBrainRAG

_SAY_RE = re.compile(r"^([A-Za-z]+) says '(.+)'$")
_TELL_RE = re.compile(r"^([A-Za-z]+) tells you '(.+)'$")
_OOC_RE = re.compile(r"^([A-Za-z]+) OOCs? '(.+)'$|^\[OOC\] ([A-Za-z]+): (.+)$")

_FUZZ_COMMANDS = [
    "look",
    "look sign",
    "exits",
    "score",
    "inventory",
    "who",
    "help",
]

_ANOMALY_RE = re.compile(
    r"(BUG|ERROR|Segmentation|assertion|NULL pointer|invalid vnum|Huh\?)", re.IGNORECASE
)

_GREETING_RE = re.compile(
    r"^(hi|hello|hey|greetings|yo|good\s+(morning|evening|night|day))(\s+[A-Za-z]+)?[.!?]*$",
    re.IGNORECASE,
)
_WHERE_RE = re.compile(
    r"^(where\s+(are\s+we|am\s+i)|what\s+room(\s+is\s+this)?)[.!?]*$",
    re.IGNORECASE,
)
_EXITS_RE = re.compile(
    r"^(exits|what\s+are\s+the\s+exits|which\s+way(\s+can\s+we\s+go)?|where\s+can\s+we\s+go)[.!?]*$",
    re.IGNORECASE,
)
_HELP_TOPIC_RE = re.compile(r"^help\s+([A-Za-z0-9_-]+)[.!?]*$", re.IGNORECASE)

_DIRECTION_MAP = {
    "n": "north",
    "s": "south",
    "e": "east",
    "w": "west",
    "u": "up",
    "d": "down",
}
_ROOM_REFRESH_CMDS = {"look", "l", *set(_DIRECTION_MAP.keys()), *set(_DIRECTION_MAP.values())}


def _reply_prefix(ev: MudEvent) -> str:
    if ev.channel == "tell":
        return f"tell {ev.actor} "
    if ev.channel == "ooc":
        return "ooc "
    return "say "


def try_fast_reply(ev: MudEvent, room: dict[str, object]) -> Optional[str]:
    """Handle common greetings, location, and exits deterministically without hitting the LLM."""
    text = ev.text.strip()
    if not text:
        return None
    prefix = _reply_prefix(ev)
    if _GREETING_RE.match(text):
        return f"{prefix}Hello, {ev.actor}."
    if _WHERE_RE.match(text):
        name = str(room.get("name") or "").strip()
        vnum = room.get("num")
        if name:
            suffix = f" (vnum {vnum})" if isinstance(vnum, int) else ""
            return f"{prefix}We are in {name}{suffix}."
    if _EXITS_RE.match(text):
        exits = room.get("exits")
        if isinstance(exits, dict) and exits:
            dirs = ", ".join(_DIRECTION_MAP.get(str(d), str(d)) for d in exits.keys())
            return f"{prefix}Exits from here: {dirs}."
        return f"{prefix}I don't see any obvious exits here."
    return None

_VERB_COLON_RE = re.compile(
    r"^(say|emote|ooc|gossip|shout|yell|pose)\s*:\s*(.+)$", re.IGNORECASE
)
_TARGET_VERB_COLON_RE = re.compile(
    r"^(tell|whisper|reply)\s+([A-Za-z]+)\s*:\s*(.+)$", re.IGNORECASE
)


def _strip_wrapping_quotes(text: str) -> str:
    s = text.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ('"', "'"):
        return s[1:-1].strip()
    return s


def normalize_command(raw: str) -> str:
    """Normalize small-LLM output into valid single-line ROM command syntax."""
    if not raw:
        return ""
    line = raw.strip().splitlines()[0].strip()
    if line.startswith("`") and line.endswith("`") and len(line) >= 2:
        line = line[1:-1].strip()
    if line.startswith(("> ", "- ")):
        line = line[2:].strip()
    if not line or line.upper() == "NONE":
        return ""

    m = _TARGET_VERB_COLON_RE.match(line)
    if m:
        verb, target, body = m.group(1).lower(), m.group(2), _strip_wrapping_quotes(m.group(3))
        return f"{verb} {target} {body}".strip() if body else ""

    m = _VERB_COLON_RE.match(line)
    if m:
        verb, body = m.group(1).lower(), _strip_wrapping_quotes(m.group(2))
        return f"{verb} {body}".strip() if body else ""

    # Strip quotes around the argument even when there was no colon (e.g. say "hi")
    parts = line.split(maxsplit=1)
    if len(parts) == 2:
        verb = parts[0].lower()
        if verb in ("say", "emote", "ooc", "gossip", "shout", "yell", "pose"):
            return f"{verb} {_strip_wrapping_quotes(parts[1])}".strip()
        if verb in ("tell", "whisper"):
            sub = parts[1].split(maxsplit=1)
            if len(sub) == 2:
                return f"{verb} {sub[0]} {_strip_wrapping_quotes(sub[1])}".strip()
    return line


@dataclass
class MudEvent:
    channel: str  # "say" | "tell" | "ooc"
    actor: str
    text: str


def parse_events(raw_text: str, self_name: str) -> list[MudEvent]:
    events: list[MudEvent] = []
    self_lower = self_name.lower()
    for line in raw_text.splitlines():
        line = line.strip()
        if not line:
            continue
        m = _SAY_RE.match(line)
        if m and m.group(1).lower() != self_lower:
            events.append(MudEvent("say", m.group(1), m.group(2)))
            continue
        m = _TELL_RE.match(line)
        if m and m.group(1).lower() != self_lower:
            events.append(MudEvent("tell", m.group(1), m.group(2)))
            continue
        m = _OOC_RE.match(line)
        if m:
            actor = m.group(1) or m.group(3)
            text = m.group(2) or m.group(4)
            if actor.lower() != self_lower:
                events.append(MudEvent("ooc", actor, text))
    return events


class AnomalyLogger:
    """Appends weird room text, stuck loops, or command errors to a JSONL file."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def log(self, kind: str, detail: str, room_vnum: Optional[int] = None) -> None:
        entry = {
            "ts": round(time.time(), 2),
            "kind": kind,
            "room_vnum": room_vnum,
            "detail": detail[:600],
        }
        with self.path.open("a", encoding="utf-8") as fp:
            fp.write(json.dumps(entry) + "\n")


class BrainRunner:
    """Drives a single MudClient with hybrid event-driven + heartbeat LLM decisions."""

    def __init__(
        self,
        persona: PersonaConfig,
        client: MudClient,
        *,
        llm: Optional[LLMClient] = None,
        memory: Optional[BrainMemory] = None,
        rag: Optional[HavenBrainRAG] = None,
        guardrails: Optional[Guardrails] = None,
        fuzz: bool = False,
        log_fn: Callable[[str], None] = print,
    ) -> None:
        self.persona = persona
        self.client = client
        self.llm = llm or LLMClient(persona.backend)
        default_db = Path(persona.db_path) if persona.db_path else Path(
            f"tools/mudagent/brain_{persona.name.lower()}.sqlite"
        )
        self.memory = memory or BrainMemory(default_db)
        self.rag = rag if rag is not None else (HavenBrainRAG() if persona.enable_rag else None)
        self.guardrails = guardrails or Guardrails(
            max_commands_per_minute=persona.max_commands_per_minute,
            allowed_extra_commands=persona.allowed_extra_commands,
            controllers=persona.controllers,
        )
        anomaly_path = persona.anomaly_log_path or f"tools/mudagent/anomalies_{persona.name.lower()}.jsonl"
        self.anomalies = AnomalyLogger(anomaly_path)
        self.fuzz = fuzz
        self.log = log_fn
        self._last_heartbeat = 0.0
        self._recent_rooms: list[int] = []
        self._last_room_text: str = ""

    def _current_room_info(self) -> dict[str, object]:
        info = self.client.gmcp.get("Room.Info")
        return info if isinstance(info, dict) else {}

    def _record_room_gmcp(self) -> Optional[int]:
        info = self._current_room_info()
        vnum = info.get("num")
        if isinstance(vnum, int):
            self.memory.record_room(
                vnum,
                str(info.get("name", "")),
                str(info.get("area", "")),
            )
            self._recent_rooms.append(vnum)
            if len(self._recent_rooms) > 10:
                self._recent_rooms.pop(0)
            if len(self._recent_rooms) >= 6 and len(set(self._recent_rooms[-6:])) == 1:
                self.anomalies.log("stuck_loop", f"Repeated room {vnum} 6 times", room_vnum=vnum)
            return vnum
        return None

    async def _send_guarded(self, command: str) -> str:
        allowed, reason = self.guardrails.is_command_allowed(command)
        if not allowed:
            self.log(f"[guard] blocked {command!r}: {reason}")
            return ""
        if not self.guardrails.allow_rate():
            self.log(f"[guard] rate-limited {command!r}")
            return ""
        resp = await self.client.send(command)
        verb = command.strip().split(maxsplit=1)[0].lower()
        if verb in _ROOM_REFRESH_CMDS and resp.text.strip():
            self._last_room_text = " ".join(resp.text.strip().split())[:300]
        combined = (resp.idle + "\n" + resp.text).strip()
        if _ANOMALY_RE.search(combined):
            self.anomalies.log("output_anomaly", combined, room_vnum=self._record_room_gmcp())
        else:
            self._record_room_gmcp()
        self.log(f"[act] > {command}")
        return combined

    async def handle_event(self, ev: MudEvent) -> None:
        if ev.channel == "tell":
            sig = self.guardrails.check_control_tell(ev.actor, ev.text)
            if sig is not None:
                self.log(f"[control] {sig.action} from {sig.sender}")
                await self.client.send(f"tell {sig.sender} Acknowledged: {sig.action}.")
                return

        if self.guardrails.paused or self.guardrails.stopped:
            return

        self.memory.record_player(ev.actor, f"{ev.channel}: {ev.text[:120]}")
        self.memory.record_event(ev.channel, ev.actor, ev.text)

        room = self._current_room_info()
        fast_cmd = try_fast_reply(ev, room)
        if fast_cmd is not None:
            self.log(f"[fast] ({ev.channel}) -> {fast_cmd!r}")
            await self._send_guarded(fast_cmd)
            return

        is_ooc = ev.channel in ("ooc", "tell")
        if is_ooc and self.rag is not None:
            m_help = _HELP_TOPIC_RE.match(ev.text.strip())
            if m_help:
                snippet = await self.rag.helpfile(m_help.group(1))
                if snippet:
                    help_cmd = f"{_reply_prefix(ev)}{snippet}"
                    self.log(f"[fast/help] ({ev.channel}) -> {help_cmd!r}")
                    await self._send_guarded(help_cmd)
                    return

        sys_prompt = self.persona.ooc_system_prompt if is_ooc else self.persona.ic_system_prompt

        rag_context = ""
        if is_ooc and self.rag is not None and ("?" in ev.text or "help" in ev.text.lower()):
            rag_context = await self.rag.lookup(ev.text)

        player = self.memory.get_player(ev.actor)
        user_msg = (
            f"Room: {json.dumps(room)}\n"
            f"Player memory: {json.dumps(player)}\n"
            f"Event ({ev.channel}) from {ev.actor}: {ev.text}\n"
        )
        if self._last_room_text:
            user_msg += f"Room description: {self._last_room_text}\n"
        if rag_context:
            user_msg += f"haven-brain context:\n{rag_context}\n"

        reply = await self.llm.complete(
            [
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": user_msg},
            ]
        )
        self.log(
            f"[think] ({ev.channel}/{reply.latency_ms}ms/"
            f"{reply.prompt_tokens}+{reply.completion_tokens}tok) -> {reply.text!r}"
        )
        cmd = normalize_command(reply.text)
        if cmd:
            await self._send_guarded(cmd)

    async def heartbeat(self) -> None:
        if self.guardrails.paused or self.guardrails.stopped:
            return
        if self.fuzz:
            cmd = random.choice(_FUZZ_COMMANDS)
            await self._send_guarded(cmd)
            return

        room = self._current_room_info()
        exits = room.get("exits") if isinstance(room.get("exits"), dict) else {}
        if exits:
            # Prefer least-visited exit room
            direction_map = {"n": "north", "s": "south", "e": "east", "w": "west", "u": "up", "d": "down"}
            best_dir = min(
                exits.keys(),
                key=lambda d: self.memory.room_visits(exits[d]) if isinstance(exits[d], int) else 0,
            )
            await self._send_guarded(direction_map.get(best_dir, best_dir))
        else:
            await self._send_guarded("look")

    async def step(self) -> None:
        """Run one poll cycle: drain idle output, handle events, and tick heartbeat if due."""
        drained = await self.client.send("")
        if drained.text:
            for ev in parse_events(drained.text, self.persona.name):
                await self.handle_event(ev)

        now = time.monotonic()
        if now - self._last_heartbeat >= self.persona.heartbeat_seconds:
            self._last_heartbeat = now
            await self.heartbeat()

    async def run_forever(self, poll_interval: float = 0.5) -> None:
        self._last_heartbeat = time.monotonic()
        self.log(f"[brain] {self.persona.name} started (fuzz={self.fuzz})")
        try:
            while not self.guardrails.stopped and self.client.connected:
                await self.step()
                await asyncio.sleep(poll_interval)
        finally:
            self.log(f"[brain] {self.persona.name} stopped")
