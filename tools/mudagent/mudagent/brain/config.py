"""Persona and OpenAI-compatible backend configuration loader."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class BackendConfig:
    base_url: str = "http://127.0.0.1:11434/v1"
    model: str = "llama3.2:3b"
    api_key: str = ""
    api_key_env: str = "OPENAI_API_KEY"
    temperature: float = 0.7
    max_tokens: int = 180
    timeout: float = 30.0


@dataclass
class PersonaConfig:
    name: str
    password: str = "testpass"
    clan: str = "Human"
    tone: str = "curious, grounded, concise"
    goals: list[str] = field(default_factory=lambda: ["explore rooms", "chat naturally"])
    heartbeat_seconds: float = 30.0
    max_commands_per_minute: int = 12
    allowed_extra_commands: list[str] = field(default_factory=list)
    controllers: list[str] = field(default_factory=lambda: ["Devimm", "Testimm"])
    db_path: str = ""
    anomaly_log_path: str = ""
    enable_rag: bool = True
    backend: BackendConfig = field(default_factory=BackendConfig)

    @property
    def ic_system_prompt(self) -> str:
        goals_text = "; ".join(self.goals)
        return (
            f"You are {self.name} ({self.clan}) inside HavenMUD, a dark gothic World of Darkness MUD. "
            f"Tone: {self.tone}. Goals: {goals_text}. "
            "Stay strictly in-character for room speech (say/emote). "
            "Reply with ONE plain ROM command line, or NONE to stay quiet. "
            "Use exact ROM syntax with NO colon after the verb and NO wrapping quotes, e.g.:\n"
            "say Good evening.\n"
            "emote glances around quietly."
        )

    @property
    def ooc_system_prompt(self) -> str:
        return (
            f"You are {self.name}, a helpful AI player/assistant on OOC and tells in HavenMUD. "
            "Answer concisely out-of-character. When lore/help context is provided, ground your answer in it. "
            "Reply with ONE plain ROM command line with NO colon after the verb and NO wrapping quotes, e.g.:\n"
            "ooc Haven uses dark gothic lore.\n"
            "tell <who> Here is what I found.\n"
            "Or reply NONE."
        )


def _load_raw(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() in (".yaml", ".yml"):
        try:
            import yaml  # type: ignore[import-untyped]
        except ImportError as exc:
            raise RuntimeError(
                f"PyYAML is required to load {path}. Install it or use a .json persona file."
            ) from exc
        data = yaml.safe_load(text)
    else:
        data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError(f"Persona file {path} must contain a mapping/object")
    return data


def load_persona(path: str | Path) -> PersonaConfig:
    p = Path(path)
    raw = _load_raw(p)
    backend_raw = raw.pop("backend", {}) or {}
    backend = BackendConfig(**backend_raw)
    return PersonaConfig(**raw, backend=backend)
