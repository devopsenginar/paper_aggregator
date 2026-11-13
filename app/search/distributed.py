"""Stateless HTTP replicas submit retrieval to Redis-backed RQ workers."""
import asyncio
import os
import time
import uuid

from redis import Redis
from rq import Queue
from rq.job import Callback, Job
from rq.exceptions import NoSuchJobError

from app.search.service import SearchService


class QueuedSearchService(SearchService):
    def __init__(self, store, providers):
        super().__init__(store, providers)
        self.redis = Redis.from_url(os.environ["REDIS_URL"])
        self.queue = Queue("search", connection=self.redis)
        self.queue_limit = max(1, int(os.getenv("SEARCH_QUEUE_LIMIT", "8")))

    def is_running(self, sid):
        job_id = self.redis.get(f"search:job:{sid}")
        if not job_id:
            return False
        try:
            return Job.fetch(job_id.decode(), connection=self.redis).get_status(refresh=True) in (
                "queued", "started", "deferred", "scheduled")
        except NoSuchJobError:
            return False

    def active_count(self):
        self.redis.zremrangebyscore("search:active", "-inf", time.time())
        ids = self.redis.zrange("search:active", 0, -1)
        inactive = [sid for sid in ids if not self.is_running(sid.decode())]
        if inactive:
            self.redis.zrem("search:active", *inactive)
        return int(self.redis.zcard("search:active"))

    def enqueue(self, state, targets):
        if self.active_count() >= self.queue_limit:
            raise RuntimeError("Search queue is full; retry shortly")
        sid = state["id"]
        job_id = f"search-{sid}-{uuid.uuid4().hex}"
        # Publish the job pointer before RQ makes work visible to a worker.
        self.redis.set(f"search:job:{sid}", job_id, ex=3600)
        self.redis.zadd("search:active", {sid: time.time() + 720})
        try:
            self.queue.enqueue("app.worker.retrieve", sid, state["owner"], targets,
                job_id=job_id, job_timeout=120, ttl=600, result_ttl=60, failure_ttl=86400,
                on_failure=Callback("app.worker.failed"))
        except Exception:
            self.redis.delete(f"search:job:{sid}")
            self.redis.zrem("search:active", sid)
            raise

    async def start(self, query, owner):
        key = self.cache_key(query)
        with self.redis.lock("search:admission", timeout=15, blocking_timeout=5):
            state = self.store.cached(key, owner)
            if state:
                return state, True
            if self.active_count() >= self.queue_limit:
                raise RuntimeError("Search queue is full; retry shortly")
            state = self.new_state(query, owner, key)
            self.store.save(state, self.ttl)
            try:
                self.enqueue(state, self.initial_targets(query))
            except Exception:
                with self.store.connect() as db:
                    db.execute("DELETE FROM searches WHERE id=?", (state["id"],))
                raise
        deadline = time.monotonic() + float(os.getenv("SEARCH_FIRST_RESULT_TIMEOUT", "8"))
        while time.monotonic() < deadline:
            state = self.store.load(state["id"], owner)
            if not state or not self.is_running(state["id"]):
                break
            if state["papers"]:
                await asyncio.sleep(.5)
                state = self.store.load(state["id"], owner)
                break
            await asyncio.sleep(.1)
        if state is None:
            raise RuntimeError("Search session expired while waiting for a worker")
        return state, False

    def launch(self, state, targets):
        with self.redis.lock("search:admission", timeout=15, blocking_timeout=5):
            self.enqueue(state, targets)

    def expand(self, state):
        with self.store.session_lock(state["id"]):
            latest = self.store.load(state["id"], state["owner"])
            if latest:
                super().expand(latest)

    def response(self, state, *args, **kwargs):
        with self.store.session_lock(state["id"]):
            latest = self.store.load(state["id"], state["owner"])
            return super().response(latest or state, *args, **kwargs)

    async def wait_complete(self, state):
        deadline = time.monotonic() + 720
        while self.is_running(state["id"]):
            if time.monotonic() > deadline:
                raise RuntimeError("Search worker did not finish in time")
            await asyncio.sleep(.2)
        return self.store.load(state["id"], state["owner"])

    def metrics(self):
        result = super().metrics()
        result.update(active_searches=self.active_count(), queued_searches=self.queue.count)
        for name, metrics in result["providers"].items():
            calls, successes = self.redis.mget(f"provider:{name}:calls", f"provider:{name}:successes")
            calls, successes = int(calls or 0), int(successes or 0)
            metrics.update(calls=calls, successes=successes, success_ratio=successes / calls if calls else None)
        return result

    async def close(self):
        # Jobs belong to workers; stopping an API replica must not cancel them.
        self.redis.close()
