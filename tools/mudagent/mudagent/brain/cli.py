"""CLI entrypoint for running a single mini-brain AI player sidecar."""

from __future__ import annotations

import argparse
import asyncio

from ..client import MudClient
from ..login import login_existing
from .config import load_persona
from .runner import BrainRunner


async def _amain(args: argparse.Namespace) -> None:
    persona = load_persona(args.persona)
    client = MudClient(host=args.host, port=args.port)
    await client.connect()
    try:
        await login_existing(client, persona.name, persona.password)
        runner = BrainRunner(persona, client, fuzz=args.fuzz)
        await runner.run_forever()
    finally:
        try:
            await client.send("quit", timeout=1.0)
        except (ConnectionError, OSError):
            pass
        await client.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a HavenMUD mini-brain AI player sidecar")
    parser.add_argument("--persona", required=True, help="Path to persona .json or .yaml file")
    parser.add_argument("--host", default="127.0.0.1", help="Loopback MUD host")
    parser.add_argument("--port", type=int, default=4050, help="MUD telnet port")
    parser.add_argument("--fuzz", action="store_true", help="Enable read-only QA fuzzing on heartbeat")
    args = parser.parse_args()
    asyncio.run(_amain(args))


if __name__ == "__main__":
    main()
