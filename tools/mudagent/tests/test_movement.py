"""Movement and GMCP Room.Info tests."""

from __future__ import annotations

from mudagent import MudClient
from conftest import goto


async def test_goto_and_move_east(imm: MudClient):
    r1 = await goto(imm, 100)
    assert "Room.Info" in imm.gmcp
    start_num = imm.gmcp["Room.Info"].get("num")
    assert start_num == 100 or "Exits:" in r1.text

    r2 = await imm.send("east")
    assert "Room.Info" in imm.gmcp
    assert "You cannot go that way" not in r2.text
    after_num = imm.gmcp["Room.Info"].get("num")
    assert after_num != 100
