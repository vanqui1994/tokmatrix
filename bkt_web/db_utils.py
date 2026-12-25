"""SQLite connection defaults shared by the web app and workers."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path


def connect_db(path: str | Path, *, timeout: float = 30.0) -> sqlite3.Connection:
    last_err = None
    for attempt in range(5):
        conn = None
        try:
            conn = sqlite3.connect(str(path), timeout=timeout)
            conn.execute("PRAGMA busy_timeout=30000")
            conn.execute("PRAGMA foreign_keys=ON")
            return conn
        except sqlite3.OperationalError as exc:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
            last_err = exc
            time.sleep(0.15 * (attempt + 1))
    raise last_err  # type: ignore[misc]


def configure_database(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=20000")
