"""Opt-in research digests and conservative free-tier budgets."""
import asyncio
import json
import os
import secrets
import time
from datetime import datetime, timezone

from app.email_content import confirmation_content, digest_content, preference_page

from app.search.ranking import aliases
from app.search.types import Paper, SearchQuery


class Notifications:
    def __init__(self, store, service, client, email_for_user):
        self.store, self.service, self.client = store, service, client
        self.email_for_user = email_for_user
        self.lock = asyncio.Lock()
        self.enabled = os.getenv("NOTIFICATIONS_ENABLED", "false").lower() == "true"
        self.key = os.getenv("RESEND_API_KEY", "")
        self.sender = os.getenv("RESEND_FROM", "")
        self.base_url = os.getenv("PUBLIC_BASE_URL", "http://localhost:5000").rstrip("/")

    def subscriptions(self, owner):
        with self.store.connect() as db:
            return [dict(row) for row in db.execute(
                "SELECT id,name,query,email,enabled,consent_at,last_check FROM subscriptions WHERE owner=? ORDER BY created DESC", (owner,))]

    def save(self, owner, name, query, consent=False, email=None):
        sid, token, account_email = secrets.token_hex(16), secrets.token_urlsafe(32), self.email_for_user(owner)
        email = email.strip().lower() if email else account_email
        with self.store.connect() as db:
            if consent:
                existing = db.execute("SELECT id,token FROM subscriptions WHERE owner=? AND email=? AND query=? AND consent_at IS NOT NULL",
                    (owner, email, query.model_dump_json())).fetchone()
                if existing:
                    db.execute("UPDATE subscriptions SET enabled=1,name=?,follows_account_email=? WHERE id=?", (name, int(email == account_email), existing["id"]))
                    return existing["id"], existing["token"]
            if db.execute(
                "SELECT count(*) AS subscription_count FROM subscriptions WHERE owner=?",
                (owner,),
            ).fetchone()["subscription_count"] >= 20:
                raise ValueError("Maximum 20 saved searches per account")
            db.execute(
                """INSERT INTO subscriptions(
                    id,owner,name,query,consent_at,email,token,follows_account_email,enabled,created
                ) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (sid, owner, name, query.model_dump_json(), time.time() if consent else None,
                 email, token, int(email == account_email), int(consent), time.time()),
            )
        return sid, token

    async def initial_digest(self, sid, owner):
        """Following is consent: send current matching research without an email challenge."""
        if not (self.enabled and self.key and self.sender):
            return {"sent": False, "reason": "not_configured"}
        async with self.lock:
            with self.store.connect() as db:
                row = db.execute("SELECT * FROM subscriptions WHERE id=? AND owner=?", (sid, owner)).fetchone()
                recent = db.execute("SELECT sent FROM mail_batches WHERE subscription=? AND created>? AND body LIKE ? ORDER BY created DESC LIMIT 1", (sid, time.time()-60, '%"List-Unsubscribe"%')).fetchone()
            if not row or not row["enabled"] or not row["consent_at"] or not self.recipient_valid(row):
                return {"sent": False, "reason": "inactive"}
            if recent:
                return {"sent": False, "reason": "recently_sent" if recent["sent"] else "retry_later"}
            query = SearchQuery(**json.loads(row["query"]))
            try:
                state, _ = await self.service.start(query, owner)
                if task := self.service.jobs.get(state["id"]):
                    await task
                state = self.store.load(state["id"], owner)
            except RuntimeError:
                return {"sent": False, "reason": "sources_unavailable"}
            if not state or state.get("stale"):
                return {"sent": False, "reason": "sources_unavailable"}
            selected, paper_keys = [], set()
            with self.store.connect() as db:
                for item in state["papers"]:
                    paper = Paper(**item)
                    keys = aliases(paper)
                    if any(db.execute("SELECT 1 FROM deliveries WHERE owner=? AND paper_key=?", (owner, key)).fetchone() for key in keys):
                        continue
                    selected.append(paper)
                    paper_keys.update(keys)
                    if len(selected) == 20:
                        break
            if not selected:
                return {"sent": False, "reason": "already_received" if state["papers"] else "no_results"}
            unsubscribe = f"{self.base_url}/notifications/unsubscribe/{row['token']}"
            batch = self.reserve(sid, {"from": self.sender, "to": [row["email"]],
                **digest_content(row["name"], query, selected, unsubscribe, self.base_url),
                "headers": {"List-Unsubscribe": f"<{unsubscribe}>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"}}, owner, paper_keys)
            if not batch:
                return {"sent": False, "reason": "daily_limit"}
            with self.store.connect() as db:
                db.execute("UPDATE subscriptions SET last_attempt=? WHERE id=?", (time.time(), sid))
            sent = await self.send(batch)
            return {"sent": sent, "reason": "sent" if sent else "delivery_failed", "papers": len(selected)}

    def recipient_valid(self, row):
        account_email = self.email_for_user(row["owner"])
        return bool(account_email and (not row["follows_account_email"] or row["email"] == account_email))

    def reserve(self, sid, body, owner=None, paper_keys=()):
        now = datetime.now(timezone.utc)
        batch = secrets.token_hex(16)
        daily = min(90, max(0, int(os.getenv("RESEND_DAILY_BUDGET", "90"))))
        monthly = min(2700, max(0, int(os.getenv("RESEND_MONTHLY_BUDGET", "2700"))))
        day = now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        month = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            # Reserved/uncertain sends consume quota too; prevents retries exceeding budget.
            if (db.execute(
                    "SELECT count(*) AS batch_count FROM mail_batches WHERE created>=?", (day,)
                ).fetchone()["batch_count"] >= daily
                    or db.execute(
                        "SELECT count(*) AS batch_count FROM mail_batches WHERE created>=?", (month,)
                    ).fetchone()["batch_count"] >= monthly):
                return None
            db.execute(
                "INSERT INTO mail_batches(id,subscription,created,sent,body) VALUES(?,?,?,0,?)",
                (batch, sid, time.time(), json.dumps(body)),
            )
            for key in paper_keys:
                db.execute(
                    """INSERT INTO deliveries(owner,paper_key,batch) VALUES(?,?,?)
                    ON CONFLICT(owner,paper_key) DO NOTHING""",
                    (owner, key, batch),
                )
        return batch

    async def send(self, batch):
        with self.store.connect() as db:
            row = db.execute("SELECT * FROM mail_batches WHERE id=?", (batch,)).fetchone()
        if not row or row["sent"] or time.time() - row["created"] >= 23 * 3600:
            return False  # Resend idempotency window is 24 h; ambiguous sends need review.
        body = json.loads(row["body"])
        with self.store.connect() as db:
            subscription = db.execute("SELECT * FROM subscriptions WHERE id=?", (row["subscription"],)).fetchone()
        if not subscription or not self.recipient_valid(subscription):
            return False
        if body.get("headers", {}).get("List-Unsubscribe") and not subscription["enabled"]:
            return False
        try:
            response = await self.client.post("https://api.resend.com/emails", json=body,
                headers={"Authorization": f"Bearer {self.key}", "Idempotency-Key": batch})
            response.raise_for_status()
        except Exception:
            return False
        with self.store.connect() as db:
            db.execute("UPDATE mail_batches SET sent=1 WHERE id=?", (batch,))
        await asyncio.sleep(.15)
        return True

    async def confirmation(self, sid, token):
        if not (self.enabled and self.key and self.sender):
            return False
        async with self.lock:
            with self.store.connect() as db:
                row = db.execute("SELECT * FROM subscriptions WHERE id=? AND consent_at IS NOT NULL", (sid,)).fetchone()
                recent = db.execute("SELECT 1 FROM mail_batches WHERE subscription=? AND created>?", (sid, time.time()-60)).fetchone()
            if not row or not row["email"] or recent or row["enabled"] or not self.recipient_valid(row):
                return False
            link = f"{self.base_url}/notifications/confirm/{token}"
            batch = self.reserve(sid, {"from": self.sender, "to": [row["email"]], **confirmation_content(row["name"], link)})
            return await self.send(batch) if batch else False

    async def run(self):
        if not (self.enabled and self.key and self.sender):
            return {"enabled": False, "sent": 0}
        if self.lock.locked():
            return {"enabled": True, "busy": True, "sent": 0}
        sent = 0
        async with self.lock:
            cutoff = time.time() - max(3600, int(os.getenv("NOTIFICATION_INTERVAL", "86400")))
            with self.store.connect() as db:
                rows = [dict(row) for row in db.execute(
                    "SELECT * FROM subscriptions WHERE enabled=1 AND consent_at IS NOT NULL AND last_attempt<=? ORDER BY last_attempt LIMIT 20", (cutoff,))]
            for row in rows:
                with self.store.connect() as db:
                    db.execute("UPDATE subscriptions SET last_attempt=? WHERE id=?", (time.time(), row["id"]))
                if not self.recipient_valid(row):
                    with self.store.connect() as db:
                        db.execute("UPDATE subscriptions SET enabled=0 WHERE id=?", (row["id"],))
                    continue
                with self.store.connect() as db:
                    pending = db.execute("SELECT id FROM mail_batches WHERE subscription=? AND sent=0 ORDER BY created", (row["id"],)).fetchall()
                for batch in pending:
                    sent += int(await self.send(batch["id"]))
                query = SearchQuery(**json.loads(row["query"]))
                query.sort = "newest"
                since = datetime.fromtimestamp(row["last_check"] or row["consent_at"], timezone.utc).date()
                query.date_from = max(query.date_from, since) if query.date_from else since
                if query.date_to and query.date_from > query.date_to:
                    continue
                state, _ = await self.service.start(query, row["owner"])
                if state["id"] in self.service.jobs:
                    await self.service.jobs[state["id"]]
                state = self.store.load(state["id"], row["owner"])
                if state.get("stale"):
                    continue  # outage cache is useful for browsing, never for a new-paper digest
                def unseen(snapshot):
                    selected, paper_keys = [], set()
                    with self.store.connect() as db:
                        for item in snapshot["papers"]:
                            paper = Paper(**item)
                            keys = aliases(paper)
                            previous = next((found for key in keys if (found := db.execute(
                                "SELECT batch FROM deliveries WHERE owner=? AND paper_key=?", (row["owner"], key)).fetchone())), None)
                            if previous:
                                for key in keys:
                                    db.execute(
                                        """INSERT INTO deliveries(owner,paper_key,batch) VALUES(?,?,?)
                                        ON CONFLICT(owner,paper_key) DO NOTHING""",
                                        (row["owner"], key, previous["batch"]),
                                    )
                                continue
                            selected.append(paper)
                            paper_keys.update(keys)
                            if len(selected) == 20:
                                break
                    return selected, paper_keys
                selected, paper_keys = unseen(state)
                while len(selected) < 20 and not state["errors"] and any(c is not None for c in state["cursors"].values()):
                    before = sum(len(ps) for ps in state["lists"].values())
                    self.service.expand(state)
                    task = self.service.jobs.get(state["id"])
                    if not task:
                        break
                    await task
                    state = self.store.load(state["id"], row["owner"])
                    selected, paper_keys = unseen(state)
                    if sum(len(ps) for ps in state["lists"].values()) == before:
                        break
                if selected:
                    unsubscribe = f"{self.base_url}/notifications/unsubscribe/{row['token']}"
                    batch = self.reserve(row["id"], {"from": self.sender, "to": [row["email"]],
                        **digest_content(row["name"], query, selected, unsubscribe, self.base_url),
                        "headers": {"List-Unsubscribe": f"<{unsubscribe}>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"}},
                        row["owner"], paper_keys)
                    if not batch:
                        break
                    sent += int(await self.send(batch))
                if not state["errors"] and not any(c is not None for c in state["cursors"].values()) and len(selected) < 20:
                    with self.store.connect() as db:
                        db.execute("UPDATE subscriptions SET last_check=? WHERE id=?", (time.time(), row["id"]))
        return {"enabled": True, "sent": sent}

    def token_action(self, token, action, apply=False):
        with self.store.connect() as db:
            row = db.execute("SELECT * FROM subscriptions WHERE token=?", (token,)).fetchone()
            if not row:
                return None
            if apply:
                if action == "confirm" and (row["consent_at"] is None or not self.recipient_valid(row)):
                    return None
                db.execute("UPDATE subscriptions SET enabled=? WHERE token=?", (int(action == "confirm"), token))
            label = "Confirm notifications" if action == "confirm" else "Unsubscribe"
            return preference_page(label, row["name"], apply)
