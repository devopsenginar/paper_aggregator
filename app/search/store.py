"""Small WAL SQLite store; expired snapshots are pruned on writes."""
import json
import os
import sqlite3
import time
from contextlib import contextmanager
from contextlib import nullcontext
from pathlib import Path


class Store:
    def session_lock(self, sid):
        return nullcontext()

    def ping(self):
        with self.connect() as db:
            db.execute("SELECT 1")

    def close(self):
        pass

    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = str(path)
        with self.connect() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS searches (
                    id TEXT PRIMARY KEY, owner INTEGER NOT NULL, cache_key TEXT NOT NULL,
                    expires REAL NOT NULL, body TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS search_cache ON searches(owner,cache_key,expires);
                CREATE TABLE IF NOT EXISTS subscriptions (
                    id TEXT PRIMARY KEY, owner INTEGER NOT NULL, name TEXT NOT NULL, query TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 0, consent_at REAL, email TEXT, token TEXT NOT NULL,
                    last_check REAL NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS deliveries (
                    owner INTEGER NOT NULL, paper_key TEXT NOT NULL, batch TEXT NOT NULL,
                    PRIMARY KEY(owner,paper_key));
                CREATE TABLE IF NOT EXISTS mail_batches (
                    id TEXT PRIMARY KEY, subscription TEXT NOT NULL, created REAL NOT NULL,
                    sent INTEGER NOT NULL DEFAULT 0, body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS provider_usage (
                    provider TEXT NOT NULL, day TEXT NOT NULL, calls INTEGER NOT NULL,
                    PRIMARY KEY(provider,day));
            """)
            if "last_attempt" not in {row[1] for row in db.execute("PRAGMA table_info(subscriptions)")}:
                db.execute("ALTER TABLE subscriptions ADD COLUMN last_attempt REAL NOT NULL DEFAULT 0")
            if "follows_account_email" not in {row[1] for row in db.execute("PRAGMA table_info(subscriptions)")}:
                db.execute("ALTER TABLE subscriptions ADD COLUMN follows_account_email INTEGER NOT NULL DEFAULT 1")

    @contextmanager
    def connect(self):
        with sqlite3.connect(self.path, timeout=5) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA busy_timeout=5000")
            yield db

    def load(self, sid, owner):
        with self.connect() as db:
            row = db.execute("SELECT body FROM searches WHERE id=? AND owner=? AND expires>?", (sid, owner, time.time())).fetchone()
            return json.loads(row[0]) if row else None

    def cached(self, key, owner, max_stale=0, exclude_id=""):
        with self.connect() as db:
            row = db.execute("SELECT body FROM searches WHERE cache_key=? AND owner=? AND expires>? AND id!=? ORDER BY expires DESC LIMIT 1", (key, owner, time.time() - max_stale, exclude_id)).fetchone()
            return json.loads(row[0]) if row else None

    def save(self, state, ttl):
        state["expires"] = min(state.get("expires", time.time() + ttl), time.time() + ttl)
        with self.connect() as db:
            db.execute("DELETE FROM searches WHERE expires<?", (time.time() - 86400,))
            db.execute("INSERT OR REPLACE INTO searches VALUES (?,?,?,?,?)", (
                state["id"], state["owner"], state["key"], state["expires"], json.dumps(state)))
            cap = max(8, int(os.getenv("MAX_CACHE_SESSIONS", "200")))
            db.execute("DELETE FROM searches WHERE id IN (SELECT id FROM searches ORDER BY expires DESC LIMIT -1 OFFSET ?)", (cap,))

    def reserve_provider_call(self, provider, daily_limit):
        from datetime import datetime, timezone
        day = datetime.now(timezone.utc).date().isoformat()
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM provider_usage WHERE day<?", (day,))
            row = db.execute("SELECT calls FROM provider_usage WHERE provider=? AND day=?", (provider, day)).fetchone()
            count = row[0] if row else 0
            if count >= daily_limit:
                return False
            db.execute("INSERT OR REPLACE INTO provider_usage VALUES(?,?,?)", (provider, day, count + 1))
        return True


def create_store(default_path=None):
    if url := os.getenv("SEARCH_DATABASE_URL"):
        from app.search.postgres import PostgresStore
        return PostgresStore(url, initialize=os.getenv("INITIALIZE_DATABASE", "true").lower() == "true")
    return Store(os.getenv("SEARCH_DB_PATH", default_path or "instance/search.sqlite"))
