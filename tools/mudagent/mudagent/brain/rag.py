"""Optional haven-brain RAG hook for grounding lore, rules, and help answers."""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from typing import Optional

DEFAULT_HAVEN_BRAIN_BIN = "/home/matthew/.local/bin/haven-brain"


class HavenBrainRAG:
    """Thin async wrapper around the local haven-brain CLI (fail-soft if unavailable)."""

    def __init__(self, binary: Optional[str] = None, timeout: float = 5.0) -> None:
        if binary:
            self.binary: Optional[str] = binary
        else:
            found = shutil.which("haven-brain")
            self.binary = found or DEFAULT_HAVEN_BRAIN_BIN
        self.timeout = timeout

    def _run_search(self, query: str, limit: int = 3, mode: str = "bm25") -> str:
        if not self.binary:
            return ""
        try:
            proc = subprocess.run(
                [self.binary, "search", query, "--top-k", str(limit), "--mode", mode, "--json"],
                capture_output=True,
                text=True,
                timeout=self.timeout,
                check=False,
            )
            if proc.returncode != 0 or not proc.stdout.strip():
                return ""
            data = json.loads(proc.stdout)
            items = data.get("results") if isinstance(data, dict) else data
            if isinstance(items, list):
                snippets = [
                    str(item.get("content") or item.get("snippet") or item.get("text") or "").strip()
                    for item in items[:limit]
                    if isinstance(item, dict)
                ]
                return "\n".join(s for s in snippets if s)[:1200]
            return str(data)[:1200]
        except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
            return ""

    def _run_helpfile(self, keyword: str) -> str:
        if not self.binary or not keyword.strip():
            return ""
        try:
            proc = subprocess.run(
                [self.binary, "helpfile", keyword.strip()],
                capture_output=True,
                text=True,
                timeout=self.timeout,
                check=False,
            )
            if proc.returncode != 0 or not proc.stdout.strip():
                return ""
            data = json.loads(proc.stdout)
            entries = data.get("entries") if isinstance(data, dict) else None
            if isinstance(entries, list) and entries:
                raw = str(entries[0].get("text") or "").strip()
                compact = " ".join(raw.split())
                return compact[:240]
            return ""
        except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
            return ""

    async def lookup(self, query: str, limit: int = 3, mode: str = "bm25") -> str:
        if not query.strip():
            return ""
        return await asyncio.to_thread(self._run_search, query, limit, mode)

    async def helpfile(self, keyword: str) -> str:
        if not keyword.strip():
            return ""
        return await asyncio.to_thread(self._run_helpfile, keyword)
