"""Initialize container databases and import read-only SQLite seed snapshots once."""
import os
import sqlite3
from datetime import datetime
from pathlib import Path

from sqlalchemy import text

from app import create_app
from app.extensions import db
from app.models import ensure_user_email_schema, seed_tags
from app.search.store import create_store


def bootstrap():
    app = create_app()
    with app.app_context():
        db.create_all()
        ensure_user_email_schema()
        store = create_store()
        try:
            store.initialize()
            with db.engine.begin() as connection:
                connection.execute(text("CREATE TABLE IF NOT EXISTS deployment_bootstrap (id INTEGER PRIMARY KEY)"))
                connection.execute(text("SELECT pg_advisory_xact_lock(487022)"))
                if connection.execute(text("SELECT 1 FROM deployment_bootstrap WHERE id=1")).first():
                    print("Database already initialized; keeping existing data.")
                    return
                seed_dir = Path(os.getenv("SQLITE_SEED_DIR", "/seed"))
                snapshots = [(seed_dir / "accounts.sqlite", ("users", "tags", "user_tags")),
                             (seed_dir / "search.sqlite", ("searches", "subscriptions", "deliveries", "mail_batches", "provider_usage"))]
                if connection.execute(text("SELECT count(*) FROM users")).scalar_one():
                    raise RuntimeError("Refusing a seed import into an existing account database")
                for source, tables in snapshots:
                    if not source.is_file():
                        continue
                    with sqlite3.connect(f"file:{source}?mode=ro", uri=True) as snapshot:
                        snapshot.row_factory = sqlite3.Row
                        for table in tables:
                            rows = snapshot.execute(f'SELECT * FROM "{table}"').fetchall()
                            for row in rows:
                                values = dict(row)
                                if table == "users" and values.get("created_at"):
                                    values["created_at"] = datetime.fromisoformat(values["created_at"])
                                columns = ",".join(f'"{name}"' for name in values)
                                parameters = ",".join(f":{name}" for name in values)
                                connection.execute(text(f'INSERT INTO "{table}" ({columns}) VALUES ({parameters})'), values)
                            print(f"Imported {len(rows)} {table} rows.")
                for table in ("users", "tags", "user_tags"):
                    connection.execute(text(f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), COALESCE(MAX(id), 1), MAX(id) IS NOT NULL) FROM {table}"))
                connection.execute(text("INSERT INTO deployment_bootstrap VALUES (1)"))
            seed_tags()
        finally:
            store.close()


if __name__ == "__main__":
    bootstrap()
