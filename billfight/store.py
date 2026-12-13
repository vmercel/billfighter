"""SQLite persistence: step traces and run metrics only. Bill text and letters are never stored."""
import os
import sqlite3
import threading

_lock = threading.Lock()
_conn: sqlite3.Connection | None = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, value TEXT, ts REAL);
CREATE TABLE IF NOT EXISTS runs (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, thread_id TEXT, question TEXT, outcome TEXT,
  model_calls INTEGER, tokens INTEGER, cost_usd REAL, latency_s REAL, cache_hits INTEGER);
CREATE TABLE IF NOT EXISTS steps (id INTEGER PRIMARY KEY AUTOINCREMENT, thread_id TEXT, node TEXT, agent TEXT, kind TEXT,
  status TEXT, t_start REAL, t_end REAL, dur_ms INTEGER DEFAULT 0, tokens_in INTEGER DEFAULT 0, tokens_out INTEGER DEFAULT 0,
  cost_usd REAL DEFAULT 0, models TEXT DEFAULT '', cache_hits INTEGER DEFAULT 0, parents TEXT DEFAULT '[]',
  reasoning TEXT DEFAULT '', summary TEXT DEFAULT '', detail TEXT DEFAULT '{}', attempt INTEGER DEFAULT 1);
CREATE INDEX IF NOT EXISTS steps_thread ON steps(thread_id, id);
"""


def conn() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(os.getenv("BILL_DB", "billfight.db"), check_same_thread=False)
        _conn.execute("PRAGMA journal_mode=WAL")
        _conn.execute("PRAGMA busy_timeout=5000")
        _conn.executescript(SCHEMA)
        try:
            _conn.execute("ALTER TABLE steps ADD COLUMN options TEXT DEFAULT '[]'")
        except sqlite3.OperationalError:
            pass
        _conn.commit()
    return _conn


def reset_for_tests(path: str) -> None:
    global _conn
    _conn = None
    os.environ["BILL_DB"] = path


def execute(sql: str, args: tuple = ()):
    with _lock:
        c = conn()
        cur = c.execute(sql, args)
        c.commit()
        return cur


def query(sql: str, args: tuple = ()) -> list[tuple]:
    with _lock:
        return conn().execute(sql, args).fetchall()
