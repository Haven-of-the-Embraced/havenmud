"""MCP server exposing 5 tools for interactive HavenMUD testing and co-play."""

from __future__ import annotations

from typing import Any, Literal, Optional

from mcp.server.mcpserver import MCPServer

from .client import MudClient
from .login import login_existing
from .server import MudServer

mcp = MCPServer("mudagent")

_server: Optional[MudServer] = None
_sessions: dict[str, MudClient] = {}


@mcp.tool()
async def mud_server(action: Literal["start", "stop"], port: int = 4050) -> dict[str, Any]:
    """Start or stop the isolated local HavenMUD (src/rom) server.

    Default port is 4050 so a local MUD client can connect to 127.0.0.1:4050
    (e.g. as Devimm / testpass) alongside the AI (Testimm / testpass).
    """
    global _server
    if action == "start":
        if _server is not None and _server.running:
            return {
                "status": "already_running",
                "host": _server.host,
                "port": _server.port,
            }
        _server = MudServer(port=port)
        bound_port = _server.start()
        return {
            "status": "started",
            "host": _server.host,
            "port": bound_port,
        }

    # action == "stop"
    for name, client in list(_sessions.items()):
        try:
            await client.send("quit", timeout=1.0)
        except (ConnectionError, OSError):
            pass
        await client.close()
        _sessions.pop(name, None)

    if _server is not None:
        _server.stop()
        _server = None
    return {"status": "stopped"}


@mcp.tool()
async def mud_login(
    session: str,
    character: str,
    password: str = "testpass",
    host: str = "127.0.0.1",
    port: Optional[int] = None,
) -> dict[str, Any]:
    """Connect to the managed server (or explicit loopback host:port) and log in."""
    if session in _sessions and _sessions[session].connected:
        return {"status": "already_connected", "session": session}

    target_port = port
    if target_port is None:
        if _server is None or not _server.running or _server.port is None:
            raise RuntimeError(
                "No managed server is running. Call mud_server(action='start') first or pass an explicit port."
            )
        target_port = _server.port

    client = MudClient(host=host, port=target_port)
    await client.connect()
    try:
        welcome = await login_existing(client, character, password)
    except Exception:
        await client.close()
        raise

    _sessions[session] = client
    return {
        "status": "logged_in",
        "session": session,
        "character": character,
        "host": host,
        "port": target_port,
        "welcome": welcome[-400:],
        "gmcp": dict(client.gmcp),
    }


@mcp.tool()
async def mud_send(session: str, command: str = "", timeout: float = 2.0) -> dict[str, Any]:
    """Send a command to a session (or pass command='' to drain buffered idle output)."""
    client = _sessions.get(session)
    if client is None or not client.connected:
        raise KeyError(f"Unknown or disconnected session: {session!r}")

    resp = await client.send(command, timeout=timeout)
    return {
        "session": session,
        "text": resp.text,
        "idle": resp.idle,
        "gmcp": resp.gmcp,
        "timed_out": resp.timed_out,
    }


@mcp.tool()
async def mud_state(session: Optional[str] = None) -> dict[str, Any]:
    """Return latest GMCP snapshot + unread buffered output for a session, or list all sessions."""
    if session is None:
        return {
            "server": {
                "running": bool(_server and _server.running),
                "host": _server.host if _server else "127.0.0.1",
                "port": _server.port if _server else None,
            },
            "sessions": {
                name: {"connected": c.connected, "host": c.host, "port": c.port}
                for name, c in _sessions.items()
            },
        }

    client = _sessions.get(session)
    if client is None:
        raise KeyError(f"Unknown session: {session!r}")

    return {
        "session": session,
        "connected": client.connected,
        "host": client.host,
        "port": client.port,
        "gmcp": dict(client.gmcp),
        "unread": client.drain(),
    }


@mcp.tool()
async def mud_logout(session: str) -> dict[str, Any]:
    """Send quit and close a session."""
    client = _sessions.pop(session, None)
    if client is None:
        return {"status": "not_found", "session": session}
    try:
        await client.send("quit", timeout=1.0)
    except (ConnectionError, OSError):
        pass
    await client.close()
    return {"status": "logged_out", "session": session}


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
