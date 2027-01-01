"""Command guardrails, rate limiting, and immortal tell pause/kill-switch."""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass

# Immortal/admin commands blocked for the autonomous brain unless explicitly allowlisted
BLOCKED_COMMANDS = {
    "shutdown",
    "reboot",
    "copyover",
    "delete",
    "purge",
    "slay",
    "force",
    "set",
    "stat",
    "vnum",
    "load",
    "goto",
    "transfer",
    "wizlock",
    "newlock",
    "ban",
    "allow",
    "disconnect",
    "freeze",
    "log",
    "trust",
    "advance",
    "restore",
}


@dataclass
class ControlSignal:
    action: str  # "pause" | "resume" | "stop"
    sender: str


class Guardrails:
    """Enforces mortal command boundaries, allowlist, rate limit, and kill-switch."""

    def __init__(
        self,
        *,
        max_commands_per_minute: int = 12,
        allowed_extra_commands: list[str] | None = None,
        controllers: list[str] | None = None,
    ) -> None:
        self.max_commands_per_minute = max(1, max_commands_per_minute)
        self.allowed_extra = {c.strip().lower() for c in (allowed_extra_commands or [])}
        self.controllers = {c.strip().lower() for c in (controllers or [])}
        self._timestamps: deque[float] = deque()
        self.paused: bool = False
        self.stopped: bool = False

    def check_control_tell(self, sender: str, message: str) -> ControlSignal | None:
        """Recognize pause/resume/stop commands sent via tell by a configured controller."""
        if sender.strip().lower() not in self.controllers:
            return None
        token = message.strip().lower().split(maxsplit=1)[0] if message.strip() else ""
        if token in ("!pause", "pause"):
            self.paused = True
            return ControlSignal(action="pause", sender=sender)
        if token in ("!resume", "resume"):
            self.paused = False
            return ControlSignal(action="resume", sender=sender)
        if token in ("!stop", "stop", "!kill"):
            self.stopped = True
            return ControlSignal(action="stop", sender=sender)
        return None

    def is_command_allowed(self, command: str) -> tuple[bool, str]:
        stripped = command.strip()
        if not stripped:
            return False, "empty command"
        if "\n" in stripped or "\r" in stripped:
            return False, "multiline command rejected"

        verb = stripped.split(maxsplit=1)[0].lower()
        if verb in self.allowed_extra:
            return True, "allowlisted"
        if verb in BLOCKED_COMMANDS:
            return False, f"blocked command: {verb}"
        return True, "mortal command"

    def allow_rate(self, now: float | None = None) -> bool:
        t = time.monotonic() if now is None else now
        cutoff = t - 60.0
        while self._timestamps and self._timestamps[0] < cutoff:
            self._timestamps.popleft()
        if len(self._timestamps) >= self.max_commands_per_minute:
            return False
        self._timestamps.append(t)
        return True
