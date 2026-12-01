"""SQLite storage: accounts, the list of conversions, and nothing about visitors' documents
beyond a file name, a size and two dates."""
from __future__ import annotations

import sqlite3
import threading
from typing import Any, Iterable, List, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY,
  email TEXT NOT NULL UNIQUE COLLATE NOCASE,
  pw_hash TEXT NOT NULL,
  keep_files INTEGER NOT NULL DEFAULT 1,       -- keep converted files in the history
  session_version INTEGER NOT NULL DEFAULT 1,  -- raised to sign every device out
  created_at INTEGER NOT NULL,
  last_seen_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs(
  id TEXT PRIMARY KEY,
  user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
  visitor TEXT,                                -- random id of the browser session, never an address
  src_name TEXT NOT NULL,
  src_fmt TEXT NOT NULL,
  src_size INTEGER NOT NULL,
  target TEXT NOT NULL,
  status TEXT NOT NULL,                        -- queued | finalising | done | error
  message TEXT NOT NULL DEFAULT '',
  out_name TEXT,
  out_size INTEGER,
  out_path TEXT,                               -- where the converted file is now (NULL once deleted)
  kept INTEGER NOT NULL DEFAULT 0,             -- 1: stored in the account's history
  created_at INTEGER NOT NULL,
  finished_at INTEGER,
  expires_at INTEGER,                          -- when the converted file is deleted
  file_deleted_at INTEGER
);
CREATE INDEX IF NOT EXISTS jobs_user ON jobs(user_id, created_at);
CREATE INDEX IF NOT EXISTS jobs_visitor ON jobs(visitor);
CREATE INDEX IF NOT EXISTS jobs_expiry ON jobs(expires_at);
CREATE INDEX IF NOT EXISTS jobs_status ON jobs(status);
CREATE TABLE IF NOT EXISTS pending_ends(
  visitor TEXT PRIMARY KEY,
  due_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS password_resets(
  token_hash TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS reviews(
  id INTEGER PRIMARY KEY,
  rating INTEGER NOT NULL,                     -- 1 to 5
  comment TEXT NOT NULL DEFAULT '',
  about TEXT NOT NULL DEFAULT '',              -- "PDF vers Word": the kind of conversion, never a file name
  status TEXT NOT NULL,                        -- pending | published | rejected | expired
  created_at INTEGER NOT NULL,
  decided_at INTEGER
);
CREATE INDEX IF NOT EXISTS reviews_status ON reviews(status, decided_at);
CREATE TABLE IF NOT EXISTS journal(             -- what was sent and converted, for the site's owner only
  id INTEGER PRIMARY KEY,
  at INTEGER NOT NULL,
  job_id TEXT,
  src_name TEXT NOT NULL,
  src_fmt TEXT NOT NULL DEFAULT '',
  target TEXT NOT NULL DEFAULT '',
  src_size INTEGER NOT NULL DEFAULT 0,
  out_size INTEGER,
  status TEXT NOT NULL,                        -- queued | done | error | refused
  message TEXT NOT NULL DEFAULT '',
  ip TEXT NOT NULL DEFAULT '',
  device TEXT NOT NULL DEFAULT '',             -- mobile | tablette | ordinateur
  user_id INTEGER,
  email TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS journal_at ON journal(at);
CREATE INDEX IF NOT EXISTS journal_job ON journal(job_id);
CREATE TABLE IF NOT EXISTS conv_hourly(         -- anonymous counters: conversions per hour
  day TEXT NOT NULL, hour INTEGER NOT NULL, ok INTEGER NOT NULL, n INTEGER NOT NULL,
  PRIMARY KEY(day, hour, ok)
);
CREATE TABLE IF NOT EXISTS visits(              -- anonymous counters: pages seen and visitors per hour and device
  day TEXT NOT NULL, hour INTEGER NOT NULL, device TEXT NOT NULL, views INTEGER NOT NULL, visitors INTEGER NOT NULL,
  PRIMARY KEY(day, hour, device)
);
CREATE TABLE IF NOT EXISTS visit_keys(          -- scrambled fingerprints of today's visitors, erased when the day ends
  day TEXT NOT NULL, key TEXT NOT NULL, PRIMARY KEY(day, key)
);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS stats_daily(
  day TEXT NOT NULL, src TEXT NOT NULL, target TEXT NOT NULL, ok INTEGER NOT NULL, n INTEGER NOT NULL,
  PRIMARY KEY(day, src, target, ok)
);
"""


class DB:
    def __init__(self, path: str):
        self.path = path
        self._local = threading.local()

    def _con(self) -> sqlite3.Connection:
        con = getattr(self._local, "con", None)
        if con is None:
            con = sqlite3.connect(self.path, timeout=15, isolation_level=None)
            con.row_factory = sqlite3.Row
            con.execute("PRAGMA foreign_keys=ON")
            con.execute("PRAGMA busy_timeout=15000")
            self._local.con = con
        return con

    def init(self) -> None:
        con = self._con()
        con.execute("PRAGMA journal_mode=WAL")
        con.executescript(SCHEMA)

    def all(self, sql: str, args: Iterable[Any] = ()) -> List[sqlite3.Row]:
        return self._con().execute(sql, tuple(args)).fetchall()

    def one(self, sql: str, args: Iterable[Any] = ()) -> Optional[sqlite3.Row]:
        return self._con().execute(sql, tuple(args)).fetchone()

    def run(self, sql: str, args: Iterable[Any] = ()) -> int:
        """Execute a change; returns the number of rows it touched."""
        return self._con().execute(sql, tuple(args)).rowcount

    def insert(self, sql: str, args: Iterable[Any] = ()) -> int:
        return self._con().execute(sql, tuple(args)).lastrowid

    def close(self) -> None:
        con = getattr(self._local, "con", None)
        if con is not None:
            con.close()
            self._local.con = None
