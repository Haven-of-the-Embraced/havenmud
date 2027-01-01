"""Nanny (login & character creation) walker for HavenMUD."""

from __future__ import annotations

import re

from .client import MudClient


async def login_existing(
    client: MudClient,
    name: str,
    password: str = "testpass",
    *,
    timeout: float = 5.0,
) -> str:
    """Log in an existing character through the ROM nanny prompts to CON_PLAYING."""
    await client.wait_for(r"By what name do you wish to be known\?", timeout=timeout)
    await client.send_line(name)

    resp = await client.wait_for(
        r"Password|Did I get that right", timeout=timeout
    )
    if re.search(r"Did I get that right", resp, re.IGNORECASE):
        raise ValueError(
            f"Character {name!r} does not exist on the server. Use create_character() instead."
        )

    await client.send_line(password)
    resp = await client.wait_for(
        r"Reconnect \(Y/N\)|(?:Press|Hit) Return|Welcome to Haven|already playing",
        timeout=timeout,
    )

    if re.search(r"already playing|Reconnect", resp, re.IGNORECASE):
        await client.send_line("Y")
        return await client.wait_for(r"Reconnecting|Welcome to Haven", timeout=timeout)

    for _ in range(4):
        if re.search(r"Welcome to Haven", resp, re.IGNORECASE):
            break
        await client.send_line("")
        resp = await client.wait_for(
            r"Welcome to Haven|(?:Press|Hit) Return", timeout=timeout
        )

    # Give the server a moment to emit the initial room description + prompt
    await client.send("", timeout=0.2)
    return resp


async def create_character(
    client: MudClient,
    name: str,
    password: str = "testpass",
    *,
    colour: bool = False,
    sex: str = "M",
    archetype: str = "0",
    vampire: bool = False,
    clan: str = "Brujah",
    enable_telnetga: bool = True,
    timeout: float = 5.0,
) -> str:
    """Walk the full new-character creation nanny flow to CON_PLAYING."""
    await client.wait_for(r"By what name do you wish to be known\?", timeout=timeout)
    await client.send_line(name)

    resp = await client.wait_for(
        r"Did I get that right|Password", timeout=timeout
    )
    if re.search(r"Password", resp, re.IGNORECASE):
        raise ValueError(f"Character {name!r} already exists on the server.")

    await client.send_line("Y")
    await client.wait_for(r"Give me a password", timeout=timeout)
    await client.send_line(password)

    await client.wait_for(r"Please retype password", timeout=timeout)
    await client.send_line(password)

    await client.wait_for(r"\[Y\]es or \[N\]o|ANSI|colour|color", timeout=timeout)
    await client.send_line("Y" if colour else "N")

    await client.wait_for(r"\[M\]ale or \[F\]emale", timeout=timeout)
    await client.send_line(sex)

    await client.wait_for(r"Available Archetypes|CUSTOM", timeout=timeout)
    await client.send_line(str(archetype))

    await client.wait_for(r"start the game as a Vampire", timeout=timeout)
    await client.send_line("Y" if vampire else "N")

    if vampire:
        await client.wait_for(r"Please choose a clan", timeout=timeout)
        await client.send_line(clan)

    # MOTD -> enter game
    await client.wait_for(r"Press Return|\[Hit Return|MOTD|Continue", timeout=timeout)
    await client.send_line("")
    welcome = await client.wait_for(r"Welcome to Haven", timeout=timeout)

    if enable_telnetga:
        await client.send("telnetga", timeout=timeout)

    return welcome
