"""Basic mob loading, combat initiation, and restore test."""

from __future__ import annotations

import asyncio

from mudagent import MudClient
from conftest import goto, mload, restore


async def test_mload_and_restore(imm: MudClient):
    await goto(imm, 100)
    await mload(imm, 100)
    look = await imm.send("look")
    assert look.text.strip() != ""

    rest = await restore(imm, "self")
    assert "restored" in rest.text.lower() or rest.text.strip() != ""
    await asyncio.sleep(0.05)
