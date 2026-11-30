"""Persistent search, subscription, delivery, and provider-usage storage."""
import json
import os
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import psycopg2
from psycopg2.extras import RealDictCursor


_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS searches (
        id TEXT PRIMARY KEY, owner INTEGER NOT NULL, cache_key TEXT NOT NULL,
        expires DOUBLE PRECISION NOT NULL, body TEXT NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS search_cache ON searches(owner,cache_key,expires)",
    """CREATE TABLE IF NOT EXISTS subscriptions (
        id TEXT PRIMARY KEY, owner INTEGER NOT NULL, name TEXT NOT NULL, query TEXT NOT NULL,
        enabled INTEGER NOT NULL DEFAULT 0, consent_at DOUBLE PRECISION, email TEXT, token TEXT NOT NULL,
        last_check DOUBLE PRECISION NOT NULL DEFAULT 0, last_attempt DOUBLE PRECISION NOT NULL DEFAULT 0,
        follows_account_email INTEGER NOT NULL DEFAULT 1, created DOUBLE PRECISION NOT NULL DEFAULT 0
    )""",
    """CREATE TABLE IF NOT EXISTS deliveries (
        owner INTEGER NOT NULL, paper_key TEXT NOT NULL, batch TEXT NOT NULL,
        PRIMARY KEY(owner,paper_key)
    )""",
    """CREATE TABLE IF NOT EXISTS mail_batches (
        id TEXT PRIMARY KEY, subscription TEXT NOT NULL, created DOUBLE PRECISION NOT NULL,
        sent INTEGER NOT NULL DEFAULT 0, body TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS provider_usage (
        provider TEXT NOT NULL, day TEXT NOT NULL, calls INTEGER NOT NULL,
        PRIMARY KEY(provider,day)
    )""",
)


class _PostgresConnection:
    def __init__(self, connection):
        self._cursor = connection.cursor(cursor_factory=RealDictCursor)

    def execute(self, statement, parameters=()):
        if statement.strip().upper() == "BEGIN IMMEDIATE":
            self._cursor.execute(
                "SELECT pg_advisory_xact_lock(hashtext(%s)::bigint)",
                ("paper_aggregator_store_writes",),
            )
        else:
            self._cursor.execute(statement.replace("?", "%s"), parameters)
        return self._cursor


class Store:
    def __init__(self, database):
        self.path = str(database)
        self.is_postgres = self.path.startswith(("postgresql://", "postgresql+"))
        if self.is_postgres:
            self.database_url = self.path.replace(
                "postgresql+psycopg2://", "postgresql://", 1
            )
        else:
            self.path = str(Path(database))
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)

        with self.connect() as db:
            for statement in _SCHEMA:
                db.execute(statement)
            if self.is_postgres:
                for column, definition in (
                    ("last_attempt", "DOUBLE PRECISION NOT NULL DEFAULT 0"),
                    ("follows_account_email", "INTEGER NOT NULL DEFAULT 1"),
                    ("created", "DOUBLE PRECISION NOT NULL DEFAULT 0"),
                ):
                    db.execute(
                        f"ALTER TABLE subscriptions ADD COLUMN IF NOT EXISTS {column} {definition}"
                    )
            else:
                columns = {
                    row["name"] for row in db.execute("PRAGMA table_info(subscriptions)")
                }
                for column, definition in (
                    ("last_attempt", "REAL NOT NULL DEFAULT 0"),
                    ("follows_account_email", "INTEGER NOT NULL DEFAULT 1"),
                    ("created", "REAL NOT NULL DEFAULT 0"),
                ):
                    if column not in columns:
                        db.execute(
                            f"ALTER TABLE subscriptions ADD COLUMN {column} {definition}"
                        )
                db.execute("UPDATE subscriptions SET created=rowid WHERE created=0")

    @contextmanager
    def connect(self):
        if self.is_postgres:
            connection = psycopg2.connect(self.database_url)
            try:
                yield _PostgresConnection(connection)
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            finally:
                connection.close()
            return

        connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA busy_timeout=5000")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def load(self, sid, owner):
        with self.connect() as db:
            row = db.execute(
                "SELECT body FROM searches WHERE id=? AND owner=? AND expires>?",
                (sid, owner, time.time()),
            ).fetchone()
            return json.loads(row["body"]) if row else None

    def cached(self, key, owner, max_stale=0, exclude_id=""):
        with self.connect() as db:
            row = db.execute(
                """SELECT body FROM searches
                WHERE cache_key=? AND owner=? AND expires>? AND id!=?
                ORDER BY expires DESC LIMIT 1""",
                (key, owner, time.time() - max_stale, exclude_id),
            ).fetchone()
            return json.loads(row["body"]) if row else None

    def save(self, state, ttl):
        state["expires"] = min(state.get("expires", time.time() + ttl), time.time() + ttl)
        with self.connect() as db:
            db.execute("DELETE FROM searches WHERE expires<?", (time.time() - 86400,))
            db.execute(
                """INSERT INTO searches(id,owner,cache_key,expires,body) VALUES(?,?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET owner=excluded.owner, cache_key=excluded.cache_key,
                expires=excluded.expires, body=excluded.body""",
                (state["id"], state["owner"], state["key"], state["expires"], json.dumps(state)),
            )
            cap = max(8, int(os.getenv("MAX_CACHE_SESSIONS", "200")))
            db.execute(
                """DELETE FROM searches WHERE id IN (
                    SELECT id FROM (
                        SELECT id, ROW_NUMBER() OVER (ORDER BY expires DESC) AS position
                        FROM searches
                    ) ranked WHERE position > ?
                )""",
                (cap,),
            )

    def reserve_provider_call(self, provider, daily_limit):
        day = datetime.now(timezone.utc).date().isoformat()
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM provider_usage WHERE day<?", (day,))
            row = db.execute(
                "SELECT calls FROM provider_usage WHERE provider=? AND day=?",
                (provider, day),
            ).fetchone()
            count = row["calls"] if row else 0
            if count >= daily_limit:
                return False
            db.execute(
                """INSERT INTO provider_usage(provider,day,calls) VALUES(?,?,?)
                ON CONFLICT(provider,day) DO UPDATE SET calls=excluded.calls""",
                (provider, day, count + 1),
            )
        return True
