"""SQLite cache and audit trail. Parameterised queries only."""
import hashlib
import json
import os
import re
import sqlite3
import threading
import time
from pathlib import Path

_SUFFIXES = {"pvt", "private", "ltd", "limited", "llp", "llc", "inc", "incorporated", "corp", "corporation",
             "co", "company", "gmbh", "technologies", "technology", "solutions", "labs", "software", "services",
             "india", "the"}


def company_key(name: str) -> str:
    """"Acme Technologies Pvt. Ltd." and "ACME" are the same company."""
    words = re.findall(r"[a-z0-9]+", name.lower())
    core = [w for w in words if w not in _SUFFIXES]
    return "".join(core or words)


class Store:
    def __init__(self, data_dir: Path, ttl_hours: int = 168):
        data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = data_dir / "career.db"
        self.ttl = ttl_hours * 3600
        self._lock = threading.Lock()
        self._db = sqlite3.connect(self.path, check_same_thread=False, timeout=30)
        os.chmod(self.path, 0o600)
        with self._lock, self._db:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, value TEXT, expires REAL)")
            self._db.execute("CREATE TABLE IF NOT EXISTS audit (ts REAL, run_id TEXT, kind TEXT, data TEXT)")
            # Companies already analysed. No expiry: a later run must not pick them again.
            self._db.execute("CREATE TABLE IF NOT EXISTS seen "
                             "(key TEXT PRIMARY KEY, company TEXT, run_id TEXT, ts REAL)")
            self._db.execute("CREATE TABLE IF NOT EXISTS forgotten (key TEXT PRIMARY KEY)")
            self._db.execute("DELETE FROM cache WHERE expires < ?", (time.time(),))

    @staticmethod
    def key(*parts: str) -> str:
        return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()

    def get(self, key: str):
        with self._lock:
            row = self._db.execute("SELECT value FROM cache WHERE key = ? AND expires >= ?",
                                   (key, time.time())).fetchone()
        return json.loads(row[0]) if row else None

    def put(self, key: str, value, ttl: int | None = None) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO cache VALUES (?, ?, ?)",
                             (key, json.dumps(value), time.time() + (ttl or self.ttl)))

    def mark_seen(self, company: str, run_id: str = "", imported: bool = False) -> None:
        if key := company_key(company):
            with self._lock, self._db:
                if imported and self._db.execute("SELECT 1 FROM forgotten WHERE key = ?", (key,)).fetchone():
                    return
                self._db.execute("DELETE FROM forgotten WHERE key = ?", (key,))
                self._db.execute("INSERT OR IGNORE INTO seen VALUES (?, ?, ?, ?)",
                                 (key, company, run_id, time.time()))

    def is_seen(self, company: str) -> bool:
        with self._lock:
            return self._db.execute("SELECT 1 FROM seen WHERE key = ?", (company_key(company),)).fetchone() is not None

    def seen_companies(self) -> list[tuple[str, str, float]]:
        with self._lock:
            return self._db.execute("SELECT company, run_id, ts FROM seen ORDER BY ts").fetchall()

    def forget(self, company: str) -> bool:
        with self._lock, self._db:
            self._db.execute("INSERT OR IGNORE INTO forgotten VALUES (?)", (company_key(company),))
            return self._db.execute("DELETE FROM seen WHERE key = ?", (company_key(company),)).rowcount > 0

    def audit(self, run_id: str, kind: str, data: dict) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT INTO audit VALUES (?, ?, ?, ?)",
                             (time.time(), run_id, kind, json.dumps(data, default=str)))

    def audit_rows(self, run_id: str) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT ts, kind, data FROM audit WHERE run_id = ? ORDER BY ts",
                                    (run_id,)).fetchall()
        return [{"ts": ts, "kind": kind, **json.loads(data)} for ts, kind, data in rows]

    def close(self) -> None:
        self._db.close()
