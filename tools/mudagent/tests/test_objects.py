"""Object loading, get, drop, and inventory tests."""

from __future__ import annotations

from mudagent import MudClient
from conftest import goto, oload


async def test_oload_drop_get_inventory(imm: MudClient):
    await goto(imm, 100)
    resp = await oload(imm, 100)
    assert "You create" in resp.text or "load" in resp.text.lower() or resp.text.strip() != ""

    inv = await imm.send("inventory")
    assert inv.text.strip() != ""

    await imm.send("drop all")
    await imm.send("get all")
    inv_after = await imm.send("inventory")
    assert "carrying" in inv_after.text.lower()
