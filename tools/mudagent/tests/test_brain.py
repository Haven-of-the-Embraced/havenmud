"""Unit tests for the mudagent mini-brain sidecar modules."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock

from mudagent.brain import (
    BrainMemory,
    BrainRunner,
    Guardrails,
    LLMReply,
    load_persona,
)
from mudagent.brain.runner import MudEvent, normalize_command, parse_events, try_fast_reply
from mudagent.client import MudResponse


def test_load_example_persona():
    persona = load_persona(Path(__file__).resolve().parents[1] / "personas" / "example_explorer.json")
    assert persona.name == "Testmortal"
    assert persona.enable_rag is True
    assert "Devimm" in persona.controllers


def test_guardrails_commands_and_rate_limit():
    g = Guardrails(max_commands_per_minute=2, allowed_extra_commands=["stat"], controllers=["Devimm"])
    assert g.is_command_allowed("say hello")[0] is True
    assert g.is_command_allowed("shutdown")[0] is False
    assert g.is_command_allowed("stat self")[0] is True
    assert g.is_command_allowed("say hi\nshutdown")[0] is False

    assert g.allow_rate(now=100.0) is True
    assert g.allow_rate(now=101.0) is True
    assert g.allow_rate(now=102.0) is False
    assert g.allow_rate(now=161.0) is True


def test_guardrails_control_tell():
    g = Guardrails(controllers=["Devimm"])
    assert g.check_control_tell("Random", "!pause") is None
    sig = g.check_control_tell("Devimm", "!pause")
    assert sig is not None and sig.action == "pause" and g.paused is True
    sig = g.check_control_tell("Devimm", "!resume")
    assert sig is not None and sig.action == "resume" and g.paused is False
    sig = g.check_control_tell("Devimm", "!stop")
    assert sig is not None and sig.action == "stop" and g.stopped is True


def test_sqlite_memory_persists_rooms_and_players(tmp_path: Path):
    db = tmp_path / "brain.sqlite"
    mem = BrainMemory(db)
    assert mem.record_room(150, "The Lychgate", "Code Specific VNUMs II") == 1
    assert mem.record_room(150) == 2
    mem.record_player("Devimm", "friendly")
    mem.record_player("Devimm", "asked about lore")
    player = mem.get_player("devimm")
    assert player is not None
    assert player["interactions"] == 2
    assert "friendly" in str(player["notes"])
    assert "asked about lore" in str(player["notes"])
    mem.close()


def test_normalize_command():
    assert normalize_command('emote: "glances around."') == "emote glances around."
    assert normalize_command("say: 'Hello there!'") == "say Hello there!"
    assert normalize_command('say "Hello there!"') == "say Hello there!"
    assert normalize_command('tell Devimm: "Check north."') == "tell Devimm Check north."
    assert normalize_command("`ooc Ready.`") == "ooc Ready."
    assert normalize_command("> say hi") == "say hi"
    assert normalize_command("NONE") == ""
    assert normalize_command("north\nlook") == "north"


def test_try_fast_reply():
    room = {"num": 150, "name": "The Lychgate", "exits": {"n": 151, "e": 152}}
    assert try_fast_reply(MudEvent("say", "Devimm", "Hello!"), room) == "say Hello, Devimm."
    assert (
        try_fast_reply(MudEvent("tell", "Devimm", "where are we?"), room)
        == "tell Devimm We are in The Lychgate (vnum 150)."
    )
    assert (
        try_fast_reply(MudEvent("ooc", "Devimm", "exits?"), room)
        == "ooc Exits from here: north, east."
    )
    assert try_fast_reply(MudEvent("say", "Devimm", "What happened to the old abbey?"), room) is None


async def test_runner_fast_path_skips_llm(tmp_path: Path):
    persona = load_persona(Path(__file__).resolve().parents[1] / "personas" / "example_explorer.json")
    persona.db_path = str(tmp_path / "mem.sqlite")
    persona.anomaly_log_path = str(tmp_path / "anomalies.jsonl")

    fake_client = AsyncMock()
    fake_client.gmcp = {"Room.Info": {"num": 150, "name": "Lychgate", "exits": {"n": 151}}}
    fake_client.send = AsyncMock(return_value=MudResponse(text="OK", idle=""))

    fake_llm = AsyncMock()
    fake_rag = AsyncMock()
    fake_rag.helpfile = AsyncMock(return_value="Syntax: look. Looks around the room.")

    runner = BrainRunner(persona, fake_client, llm=fake_llm, rag=fake_rag, log_fn=lambda _: None)
    await runner.handle_event(MudEvent("say", "Devimm", "hi"))
    fake_client.send.assert_awaited_with("say Hello, Devimm.")
    fake_llm.complete.assert_not_awaited()

    await runner.handle_event(MudEvent("ooc", "Devimm", "help look"))
    fake_rag.helpfile.assert_awaited_once_with("look")
    fake_client.send.assert_awaited_with("ooc Syntax: look. Looks around the room.")
    fake_llm.complete.assert_not_awaited()
    runner.memory.close()


def test_parse_events():
    text = "\n".join(
        [
            "Devimm says 'hello there'",
            "Testmortal says 'ignored self'",
            "Devimm tells you 'help?'",
            "Devimm OOCs 'anyone here?'",
        ]
    )
    evs = parse_events(text, "Testmortal")
    assert [(e.channel, e.actor, e.text) for e in evs] == [
        ("say", "Devimm", "hello there"),
        ("tell", "Devimm", "help?"),
        ("ooc", "Devimm", "anyone here?"),
    ]


async def test_runner_ooc_rag_and_anomaly(tmp_path: Path):
    persona = load_persona(Path(__file__).resolve().parents[1] / "personas" / "example_explorer.json")
    persona.db_path = str(tmp_path / "mem.sqlite")
    persona.anomaly_log_path = str(tmp_path / "anomalies.jsonl")

    fake_client = AsyncMock()
    fake_client.gmcp = {"Room.Info": {"num": 150, "name": "Lychgate", "exits": {"n": 151}}}
    fake_client.send = AsyncMock(return_value=MudResponse(text="BUG: test error", idle=""))

    fake_llm = AsyncMock()
    fake_llm.complete = AsyncMock(
        return_value=LLMReply(text="ooc Haven uses dark gothic lore.", latency_ms=12.0, prompt_tokens=10, completion_tokens=6)
    )

    fake_rag = AsyncMock()
    fake_rag.lookup = AsyncMock(return_value="Lore snippet about HavenMUD.")

    logs: list[str] = []
    runner = BrainRunner(persona, fake_client, llm=fake_llm, rag=fake_rag, log_fn=logs.append)
    await runner.handle_event(MudEvent("ooc", "Devimm", "What is this place?"))

    fake_rag.lookup.assert_awaited_once()
    fake_llm.complete.assert_awaited_once()
    fake_client.send.assert_awaited_with("ooc Haven uses dark gothic lore.")
    assert Path(persona.anomaly_log_path).is_file()
    assert "output_anomaly" in Path(persona.anomaly_log_path).read_text(encoding="utf-8")
    runner.memory.close()
