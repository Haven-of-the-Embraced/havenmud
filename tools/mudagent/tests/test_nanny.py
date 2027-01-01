"""Full new-character creation nanny walker test."""

from __future__ import annotations

import random
import string

from mudagent import MudClient, MudServer
from mudagent.login import create_character


async def test_create_new_character(mud_server: MudServer):
    suffix = "".join(random.choices(string.ascii_lowercase, k=6))
    char_name = f"Qa{suffix}"
    client = MudClient(mud_server.host, mud_server.port)
    await client.connect()
    try:
        welcome = await create_character(client, char_name, "testpass", enable_telnetga=True)
        assert "Welcome to Haven" in welcome
        look = await client.send("look")
        assert look.text.strip() != ""
        await client.send("quit", timeout=1.0)
    finally:
        await client.close()
