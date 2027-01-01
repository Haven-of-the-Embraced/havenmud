"""Concurrent co-play test: Devimm acts while Testimm is idle."""

from __future__ import annotations

import asyncio

from mudagent import MudClient
from conftest import goto


async def test_coplay_idle_buffer_captures_say(imm: MudClient, dev: MudClient):
    await goto(imm, 100)
    await goto(dev, 100)

    # Drain any arrival text
    await imm.send("")
    await dev.send("say coplay check 123")
    await asyncio.sleep(0.25)

    drained = await imm.send("")
    assert "coplay check 123" in drained.text
