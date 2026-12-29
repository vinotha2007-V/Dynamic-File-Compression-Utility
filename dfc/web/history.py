"""Persistent compression history in SQLite (real records only)."""

from __future__ import annotations

import os
import sqlite3
import time
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    kind TEXT NOT NULL,
    filename TEXT NOT NULL,
    codec TEXT,
    mode TEXT,
    original_size INTEGER,
    compressed_size INTEGER,
    ratio REAL,
    elapsed REAL,
    status TEXT NOT NULL
);
"""


def db_path() -> Path:
    base = os.environ.get("DFC_DATA_DIR")
    root = Path(base) if base else Path.home() / ".dfc"
    root.mkdir(parents=True, exist_ok=True)
    return root / "web_history.db"


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path()))
    conn.execute(_SCHEMA)
    return conn


def record(kind: str, filename: str, codec=None, mode=None,
           original_size=None, compressed_size=None, ratio=None,
           elapsed=None, status: str = "ok") -> int:
    with _conn() as conn:
        cur = conn.execute(
            "INSERT INTO history(ts,kind,filename,codec,mode,original_size,"
            "compressed_size,ratio,elapsed,status) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (time.time(), kind, filename, codec, mode, original_size,
             compressed_size, ratio, elapsed, status))
        return int(cur.lastrowid)


def list_history(limit: int = 100) -> list[dict]:
    with _conn() as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT * FROM history ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


def stats() -> dict:
    """Per-codec aggregates computed from real history only."""
    with _conn() as conn:
        rows = conn.execute(
            "SELECT codec, COUNT(*) n, AVG(ratio) avg_ratio, "
            "AVG(elapsed) avg_elapsed, SUM(original_size) total_in, "
            "SUM(compressed_size) total_out FROM history "
            "WHERE kind='compress' AND status='ok' AND codec IS NOT NULL "
            "GROUP BY codec"
        ).fetchall()
    out = []
    for r in rows:
        out.append({
            "codec": r[0], "count": r[1],
            "avg_ratio": round(r[2], 4) if r[2] is not None else None,
            "avg_elapsed": round(r[3], 4) if r[3] is not None else None,
            "total_original": r[4] or 0,
            "total_compressed": r[5] or 0,
        })
    return {"codecs": out, "total_records": len(list_history(10000))}
