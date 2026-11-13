"""Shared search snapshots and notification ledger for container replicas."""
import os
import re
from contextlib import contextmanager

from psycopg2.extras import DictCursor
from psycopg2.pool import ThreadedConnectionPool

from app.search.store import Store


class Connection:
    """Keep existing parameterized ledger queries compatible with PostgreSQL."""
    def __init__(self, connection):
        self.connection = connection

    def execute(self, sql, parameters=()):
        cursor = self.connection.cursor(cursor_factory=DictCursor)
        if sql == "BEGIN IMMEDIATE":
            cursor.execute("SELECT pg_advisory_xact_lock(487021)")
            return cursor
        sql = sql.replace("?", "%s").replace("ORDER BY rowid", "ORDER BY created_order")
        if sql.startswith("INSERT OR IGNORE"):
            sql = sql.replace("INSERT OR IGNORE", "INSERT", 1) + " ON CONFLICT DO NOTHING"
        if sql.startswith("INSERT OR REPLACE INTO searches"):
            sql = sql.replace("INSERT OR REPLACE", "INSERT", 1)
            sql += " ON CONFLICT(id) DO UPDATE SET expires=EXCLUDED.expires, body=EXCLUDED.body"
        if sql.startswith("INSERT OR REPLACE INTO provider_usage"):
            sql = sql.replace("INSERT OR REPLACE", "INSERT", 1)
            sql += " ON CONFLICT(provider,day) DO UPDATE SET calls=EXCLUDED.calls"
        sql = re.sub(r"LIMIT -1 OFFSET", "OFFSET", sql)
        cursor.execute(sql, parameters)
        return cursor


class PostgresStore(Store):
    def __init__(self, url, initialize=True):
        self.pool = ThreadedConnectionPool(1, int(os.getenv("SEARCH_DB_POOL_SIZE", "5")),
            dsn=url.replace("postgresql+psycopg2://", "postgresql://"))
        if initialize:
            self.initialize()

    @contextmanager
    def connect(self):
        connection = self.pool.getconn()
        try:
            with connection:
                yield Connection(connection)
        finally:
            self.pool.putconn(connection)

    def initialize(self):
        with self.connect() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS searches (
                    id TEXT PRIMARY KEY, owner INTEGER NOT NULL, cache_key TEXT NOT NULL,
                    expires DOUBLE PRECISION NOT NULL, body TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS search_cache ON searches(owner,cache_key,expires);
                CREATE TABLE IF NOT EXISTS subscriptions (
                    id TEXT PRIMARY KEY, owner INTEGER NOT NULL, name TEXT NOT NULL, query TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 0, consent_at DOUBLE PRECISION, email TEXT,
                    token TEXT NOT NULL, last_check DOUBLE PRECISION NOT NULL DEFAULT 0,
                    last_attempt DOUBLE PRECISION NOT NULL DEFAULT 0,
                    follows_account_email INTEGER NOT NULL DEFAULT 1,
                    created_order BIGSERIAL UNIQUE);
                CREATE TABLE IF NOT EXISTS deliveries (
                    owner INTEGER NOT NULL, paper_key TEXT NOT NULL, batch TEXT NOT NULL,
                    PRIMARY KEY(owner,paper_key));
                CREATE TABLE IF NOT EXISTS mail_batches (
                    id TEXT PRIMARY KEY, subscription TEXT NOT NULL, created DOUBLE PRECISION NOT NULL,
                    sent INTEGER NOT NULL DEFAULT 0, body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS provider_usage (
                    provider TEXT NOT NULL, day TEXT NOT NULL, calls INTEGER NOT NULL,
                    PRIMARY KEY(provider,day));
            """)

    @contextmanager
    def session_lock(self, sid):
        # The transaction holds the lock while nested Store calls use pooled connections.
        with self.connect() as db:
            db.execute("SELECT pg_advisory_xact_lock(hashtextextended(?, 0))", (sid,))
            yield

    def ping(self):
        with self.connect() as db:
            db.execute("SELECT 1")

    def close(self):
        self.pool.closeall()
