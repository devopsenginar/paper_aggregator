"""Single FastAPI service; preserve the existing Flask accounts and HTML UI."""
import hmac
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from itsdangerous import BadSignature
from pydantic import BaseModel, Field, field_validator
from marshmallow import ValidationError
from marshmallow.validate import Email
from sqlalchemy import text
from starlette.middleware.wsgi import WSGIMiddleware

from app import create_app
from app.extensions import db
from app.models import Tag, User, ensure_user_email_schema, seed_tags
from app.notifications import Notifications
from app.search.providers import configured_providers
from app.search.service import SearchService
from app.search.store import create_store
from app.search.types import SearchQuery


class SavedSearch(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    query: SearchQuery
    email_consent: bool = False
    email: str | None = Field(default=None, max_length=254)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value):
        if value is not None:
            value = value.strip().lower()
            try:
                Email()(value)
            except ValidationError as exc:
                raise ValueError("Enter a valid email address") from exc
        return value


class InitialDigest(BaseModel):
    sid: str
    owner: int


def create_api(test_config=None, transport=None):
    legacy = create_app(test_config)
    def email_for_user(uid):
        with legacy.app_context():
            user = db.session.get(User, uid)
            return user.email if user else None

    @asynccontextmanager
    async def lifespan(api):
        if os.getenv("INITIALIZE_DATABASE", "true").lower() == "true":
            with legacy.app_context():
                db.create_all()
                ensure_user_email_schema()
                seed_tags()
        store = create_store(str(Path(legacy.instance_path) / "search.sqlite"))
        async with httpx.AsyncClient(timeout=httpx.Timeout(12, connect=4), limits=httpx.Limits(max_connections=6, max_keepalive_connections=4),
                headers={"User-Agent": os.getenv("PROVIDER_USER_AGENT", "PaperAggregator/0.2 (research MVP)")}, transport=transport) as client:
            service_type = SearchService
            if os.getenv("REDIS_URL"):
                from app.search.distributed import QueuedSearchService
                service_type = QueuedSearchService
            service = service_type(store, configured_providers(client, store))
            api.state.search = service
            notification_type = Notifications
            if os.getenv("NOTIFICATION_SERVICE_URL"):
                from app.notification_client import RemoteNotifications
                notification_type = RemoteNotifications
            api.state.notifications = notification_type(store, service, client, email_for_user)
            try:
                yield
            finally:
                await service.close()
                store.close()

    api = FastAPI(title="Research Paper Search", version="0.2.0", lifespan=lifespan)
    api.state.legacy = legacy

    def user_id(request: Request):
        serializer = legacy.session_interface.get_signing_serializer(legacy)
        try:
            session = serializer.loads(request.cookies.get(legacy.config["SESSION_COOKIE_NAME"], ""),
                                       max_age=int(legacy.permanent_session_lifetime.total_seconds()))
            uid = session.get("user_id")
            if type(uid) is int and email_for_user(uid) is not None:
                return uid
            # Legacy accounts may not have an email yet.
            with legacy.app_context():
                if type(uid) is int and db.session.get(User, uid):
                    return uid
        except BadSignature:
            pass
        raise HTTPException(401, "Login required.")

    def internal(request: Request):
        secret = os.getenv("SCHEDULER_SECRET", "")
        if not secret or not hmac.compare_digest(request.headers.get("authorization", ""), "Bearer " + secret):
            raise HTTPException(401, "Invalid scheduler credentials")

    def state_for(sid, owner):
        state = api.state.search.store.load(sid, owner)
        if not state:
            raise HTTPException(404, "Search session expired or not found")
        return state

    @api.get("/api/search")
    async def search(query: Annotated[SearchQuery, Query()], owner: int = Depends(user_id)):
        started = time.perf_counter()
        try:
            state, hit = await api.state.search.start(query, owner)
        except RuntimeError as exc:
            raise HTTPException(503, str(exc), headers={"Retry-After": "3"}) from exc
        return api.state.search.response(state, cache_hit=hit, started=started)

    @api.get("/api/search/{sid}")
    async def search_page(sid: str, page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=50),
                          owner: int = Depends(user_id)):
        started = time.perf_counter()
        return api.state.search.response(state_for(sid, owner), page, page_size, started=started)

    @api.post("/api/search/{sid}/expand", status_code=202)
    async def expand(sid: str, owner: int = Depends(user_id)):
        state = state_for(sid, owner)
        try:
            api.state.search.expand(state)
        except RuntimeError as exc:
            raise HTTPException(503, str(exc)) from exc
        return api.state.search.response(state, cache_hit=False)

    @api.get("/api/papers")
    async def legacy_papers(tag: str, limit: int = Query(10, ge=1, le=50), owner: int = Depends(user_id)):
        with legacy.app_context():
            if not db.session.query(Tag.id).filter_by(name=tag).first():
                raise HTTPException(404, "Tag not found.")
        state, _ = await api.state.search.start(SearchQuery(category=tag, sort="newest"), owner)
        return [{key: p.get(key) or "" for key in ("title", "authors", "abstract", "url", "published", "source_id", "source")}
                for p in state["papers"][:limit]]

    @api.get("/api/saved-searches")
    def saved_searches(owner: int = Depends(user_id)):
        return api.state.notifications.subscriptions(owner)

    @api.post("/api/saved-searches", status_code=201)
    async def save_search(payload: SavedSearch, owner: int = Depends(user_id)):
        try:
            sid, token = api.state.notifications.save(owner, payload.name, payload.query, payload.email_consent, email=payload.email)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        delivery = await api.state.notifications.initial_digest(sid, owner) if payload.email_consent else {"sent": False, "reason": "saved_only"}
        return {"id": sid, "email_enabled": payload.email_consent, "digest_sent": delivery["sent"], "delivery": delivery}

    @api.post("/api/saved-searches/{sid}/confirm")
    @api.post("/api/saved-searches/{sid}/resume")
    async def resend_confirmation(sid: str, owner: int = Depends(user_id)):
        with api.state.search.store.connect() as connection:
            row = connection.execute("SELECT * FROM subscriptions WHERE id=? AND owner=?", (sid, owner)).fetchone()
        if not row or row["consent_at"] is None:
            raise HTTPException(404, "Email subscription not found")
        with api.state.search.store.connect() as connection:
            connection.execute("UPDATE subscriptions SET enabled=1 WHERE id=? AND owner=?", (sid, owner))
        delivery = await api.state.notifications.initial_digest(sid, owner)
        return {"email_enabled": True, "digest_sent": delivery["sent"], "delivery": delivery}

    @api.post("/api/saved-searches/{sid}/pause", status_code=204)
    def pause_subscription(sid: str, owner: int = Depends(user_id)):
        with api.state.search.store.connect() as connection:
            connection.execute("UPDATE subscriptions SET enabled=0 WHERE id=? AND owner=?", (sid, owner))

    @api.delete("/api/saved-searches/{sid}", status_code=204)
    def delete_search(sid: str, owner: int = Depends(user_id)):
        with api.state.search.store.connect() as connection:
            connection.execute("DELETE FROM subscriptions WHERE id=? AND owner=?", (sid, owner))

    @api.get("/notifications/{action}/{token}", response_class=HTMLResponse)
    @api.post("/notifications/{action}/{token}", response_class=HTMLResponse)
    def notification_action(action: str, token: str, request: Request):
        if action not in ("confirm", "unsubscribe"):
            raise HTTPException(404)
        html = api.state.notifications.token_action(token, action, request.method == "POST")
        if not html:
            raise HTTPException(404)
        return HTMLResponse(html, headers={"Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})

    @api.post("/internal/notifications", dependencies=[Depends(internal)])
    async def notifications():
        return await api.state.notifications.run()

    @api.post("/internal/notifications/initial", dependencies=[Depends(internal)])
    async def initial_notification(payload: InitialDigest):
        return await api.state.notifications.initial_digest(payload.sid, payload.owner)

    @api.get("/ready")
    def ready():
        try:
            api.state.search.store.ping()
            if os.getenv("REDIS_URL"):
                api.state.search.redis.ping()
            with legacy.app_context():
                db.session.execute(text("SELECT 1"))
        except Exception as exc:
            raise HTTPException(503, "A required data service is unavailable") from exc
        return {"status": "ready", "instance": os.getenv("HOSTNAME", "local")}

    @api.get("/internal/metrics", dependencies=[Depends(internal)])
    def metrics():
        return api.state.search.metrics()

    api.mount("/", WSGIMiddleware(legacy))
    return api
