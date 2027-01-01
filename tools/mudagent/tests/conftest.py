"""Shared pytest fixtures and immortal helpers for HavenMUD QA tests."""

from __future__ import annotations

import pytest
import pytest_asyncio

from mudagent import MudClient, MudServer
from mudagent.login import login_existing


@pytest.fixture(scope="session")
def mud_server():
    """Spawn a single isolated src/rom instance for the test session."""
    with MudServer(port=0) as srv:
        yield srv


@pytest_asyncio.fixture
async def imm(mud_server: MudServer):
    """Logged-in level 110 IMPLEMENTOR (Testimm)."""
    client = MudClient(mud_server.host, mud_server.port)
    await client.connect()
    await login_existing(client, "Testimm", "testpass")
    yield client
    try:
        await client.send("quit", timeout=1.0)
    except (ConnectionError, OSError):
        pass
    await client.close()


@pytest_asyncio.fixture
async def dev(mud_server: MudServer):
    """Logged-in level 110 IMPLEMENTOR (Devimm) for co-play tests."""
    client = MudClient(mud_server.host, mud_server.port)
    await client.connect()
    await login_existing(client, "Devimm", "testpass")
    yield client
    try:
        await client.send("quit", timeout=1.0)
    except (ConnectionError, OSError):
        pass
    await client.close()


@pytest_asyncio.fixture
async def mortal(mud_server: MudServer):
    """Logged-in mortal character (Testmortal)."""
    client = MudClient(mud_server.host, mud_server.port)
    await client.connect()
    await login_existing(client, "Testmortal", "testpass")
    yield client
    try:
        await client.send("quit", timeout=1.0)
    except (ConnectionError, OSError):
        pass
    await client.close()


async def goto(client: MudClient, vnum: int):
    return await client.send(f"goto {vnum}")


async def mload(client: MudClient, vnum: int):
    return await client.send(f"load mob {vnum}")


async def oload(client: MudClient, vnum: int):
    return await client.send(f"load obj {vnum}")


async def restore(client: MudClient, target: str = "self"):
    return await client.send(f"restore {target}")
