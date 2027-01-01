"""Lightweight per-character SQLite memory (players + visited room vnums)."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Optional


class BrainMemory:
    """Persists player relationship notes and visited room vnums across restarts."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path))
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS rooms (
                vnum INTEGER PRIMARY KEY,
                name TEXT NOT NULL DEFAULT '',
                area TEXT NOT NULL DEFAULT '',
                visits INTEGER NOT NULL DEFAULT 1,
                last_visited REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS players (
                name TEXT PRIMARY KEY,
                notes TEXT NOT NULL DEFAULT '',
                interactions INTEGER NOT NULL DEFAULT 0,
                last_seen REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                channel TEXT NOT NULL,
                actor TEXT NOT NULL,
                text TEXT NOT NULL
            );
            """
        )
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def record_room(self, vnum: int, name: str = "", area: str = "") -> int:
        """Record a room visit and return total visits to that vnum."""
        now = time.time()
        self._conn.execute(
            """
            INSERT INTO rooms (vnum, name, area, visits, last_visited)
            VALUES (?, ?, ?, 1, ?)
            ON CONFLICT(vnum) DO UPDATE SET
                name = CASE WHEN excluded.name != '' THEN excluded.name ELSE rooms.name END,
                area = CASE WHEN excluded.area != '' THEN excluded.area ELSE rooms.area END,
                visits = rooms.visits + 1,
                last_visited = excluded.last_visited
            """,
            (vnum, name, area, now),
        )
        self._conn.commit()
        row = self._conn.execute("SELECT visits FROM rooms WHERE vnum = ?", (vnum,)).fetchone()
        return int(row["visits"]) if row else 1

    def room_visits(self, vnum: int) -> int:
        row = self._conn.execute("SELECT visits FROM rooms WHERE vnum = ?", (vnum,)).fetchone()
        return int(row["visits"]) if row else 0

    def record_player(self, name: str, note: str = "") -> None:
        key = name.strip()
        if not key:
            return
        now = time.time()
        self._conn.execute(
            """
            INSERT INTO players (name, notes, interactions, last_seen)
            VALUES (?, ?, 1, ?)
            ON CONFLICT(name) DO UPDATE SET
                interactions = players.interactions + 1,
                last_seen = excluded.last_seen,
                notes = CASE
                    WHEN excluded.notes != '' THEN
                        CASE WHEN players.notes = '' THEN excluded.notes
                             ELSE substr(players.notes || '; ' || excluded.notes, -500)
                        END
                    ELSE players.notes
                END
            """,
            (key, note.strip(), now),
        )
        self._conn.commit()

    def get_player(self, name: str) -> Optional[dict[str, object]]:
        row = self._conn.execute(
            "SELECT name, notes, interactions, last_seen FROM players WHERE lower(name) = lower(?)",
            (name.strip(),),
        ).fetchone()
        return dict(row) if row else None

    def record_event(self, channel: str, actor: str, text: str) -> None:
        self._conn.execute(
            "INSERT INTO events (ts, channel, actor, text) VALUES (?, ?, ?, ?)",
            (time.time(), channel, actor, text[:500]),
        )
        self._conn.commit()

    def recent_events(self, limit: int = 10) -> list[dict[str, object]]:
        rows = self._conn.execute(
            "SELECT channel, actor, text FROM events ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in reversed(rows)]
