"""SQLite ledger: every unit of work (ingest step, answer, judgement) is keyed
and recorded, so experiments resume exactly where they stopped."""
import json
import sqlite3
import threading
import time


class Ledger:
    def __init__(self, path):
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("""CREATE TABLE IF NOT EXISTS units(
            key TEXT PRIMARY KEY, kind TEXT, status TEXT, data TEXT, updated REAL)""")
        self.lock = threading.Lock()

    def get(self, key):
        with self.lock:
            r = self.db.execute("SELECT status, data FROM units WHERE key=?", (key,)).fetchone()
        return (r[0], json.loads(r[1])) if r else (None, None)

    def done(self, key):
        return self.get(key)[0] == "done"

    def put(self, key, kind, status, data):
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO units VALUES (?,?,?,?,?)",
                            (key, kind, status, json.dumps(data), time.time()))

    def rows(self, kind=None, prefix=""):
        q, a = "SELECT key, kind, status, data FROM units WHERE key LIKE ?", [prefix + "%"]
        if kind:
            q += " AND kind=?"
            a.append(kind)
        with self.lock:
            return [(k, kd, s, json.loads(d)) for k, kd, s, d in self.db.execute(q, a).fetchall()]
