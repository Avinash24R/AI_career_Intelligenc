"""SQLite cache and audit trail. Parameterised queries only."""
import hashlib
import json
import os
import sqlite3
import threading
import time
from pathlib import Path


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
