"""Bounded orchestration, cached private search sessions, and append-only paging."""
import asyncio
import hashlib
import logging
import os
import time
import uuid
from collections import deque

from app.search.ranking import fuse, stable_order
from app.search.providers import ProviderError, request_calls
from app.search.types import Paper, SearchQuery

log = logging.getLogger(__name__)


class SearchService:
    def __init__(self, store, providers):
        self.store, self.providers = store, providers
        self.ttl = int(os.getenv("SEARCH_CACHE_TTL", "1200"))
        self.max_candidates = max(1000, min(10000, int(os.getenv("MAX_CANDIDATES", "3000"))))
        defaults = {"arxiv": ("ARXIV_CANDIDATES", 200), "semantic_scholar": ("S2_CANDIDATES", 100),
                    "openalex": ("OPENALEX_CANDIDATES", 100), "crossref": ("CROSSREF_CANDIDATES", 100)}
        self.initial = {}
        for provider in providers:
            variable, default = defaults[provider.name]
            self.initial[provider.name] = max(1, min(2000, int(os.getenv(variable, str(default)))))
        self.slots = asyncio.Semaphore(max(1, int(os.getenv("SEARCH_CONCURRENCY", "2"))))
        self.jobs, self.ready = {}, {}
        self.hits = self.requests = 0
        self.cooldowns = {}
        if url := os.getenv("REDIS_URL"):
            from app.search.coordination import Cooldowns
            self.cooldowns = Cooldowns(url)
        self.latencies = deque(maxlen=1000)

    async def start(self, query: SearchQuery, owner: int):
        key = self.cache_key(query)
        state = self.store.cached(key, owner)
        if state:
            return state, True
        if len(self.jobs) >= 8:
            raise RuntimeError("Search queue is full; retry shortly")
        state = self.new_state(query, owner, key)
        self.store.save(state, self.ttl)
        self.launch(state, self.initial_targets(query))
        await self.ready[state["id"]].wait()
        # Let nearby provider responses join RRF before the first visible prefix freezes.
        if task := self.jobs.get(state["id"]):
            await asyncio.wait({task}, timeout=.5)
        return self.store.load(state["id"], owner), False

    def cache_key(self, query):
        signature = "catalogs-v2:" + ",".join(p.name for p in self.providers) + query.model_dump_json()
        return hashlib.sha256(signature.encode()).hexdigest()

    def new_state(self, query, owner, key):
        return {"id": uuid.uuid4().hex, "owner": owner, "key": key,
                 "query": query.model_dump(mode="json"), "lists": {}, "papers": [],
                 "cursors": {p.name: 0 for p in self.providers}, "errors": {}, "loading": True,
                 "api_calls": 0, "retrieval_ms": 0, "frozen": 0, "created_at": time.time(),
                 "provider_status": {p.name: "loading" for p in self.providers}, "provider_skipped": {},
                 "stale": False, "initial_complete": False}

    def initial_targets(self, query):
        targets = dict(self.initial)
        if query.sort != "relevance" and "semantic_scholar" in targets:
            targets["semantic_scholar"] = 1000  # bulk API has fixed batches, no limit parameter
        remaining = self.max_candidates
        for name in targets:
            targets[name] = min(targets[name], remaining)
            remaining -= targets[name]
        return targets

    def is_running(self, sid):
        return sid in self.jobs

    async def wait_complete(self, state):
        if task := self.jobs.get(state["id"]):
            await task
        return self.store.load(state["id"], state["owner"])

    def launch(self, state, targets):
        sid = state["id"]
        self.ready[sid] = asyncio.Event()
        task = asyncio.create_task(self.retrieve(state, targets))
        self.jobs[sid] = task
        def done(finished):
            self.jobs.pop(sid, None)
            self.ready.pop(sid, None)
            if not finished.cancelled() and finished.exception():
                log.error("Search task failed", exc_info=finished.exception())
        task.add_done_callback(done)

    async def retrieve(self, state, targets):
        started = time.perf_counter()
        query = SearchQuery(**state["query"])
        async def provider_work(provider):
            name = provider.name
            reason = getattr(provider, "skip_reason", lambda q: None)(query)
            if reason:
                state["provider_skipped"][name] = reason
                state["provider_status"][name] = "unsupported"
                state["cursors"][name] = None
                return
            rows = state["lists"].setdefault(name, [])
            cooldown = self.cooldowns.get(name)
            if cooldown and cooldown[0] > time.time():
                state["errors"][name] = cooldown[1]
                state["provider_status"][name] = "cooldown"
                return
            state["provider_status"][name] = "loading"
            deadline = time.monotonic() + 35
            while len(rows) < targets.get(name, 0) and state["cursors"][name] is not None:
                counter = [0]
                request_calls.set(counter)
                try:
                    page = await asyncio.wait_for(provider.fetch(query, state["cursors"][name], targets[name] - len(rows)), timeout=max(.001, deadline - time.monotonic()))
                    rows.extend(p.model_dump(mode="json") for p in page.papers)
                    state["cursors"][name] = page.cursor
                    state["errors"].pop(name, None)
                    self.cooldowns.pop(name, None)
                    if not page.papers:
                        break
                except Exception as exc:
                    # Each provider fails independently; exception text never leaks API keys.
                    code = exc.code if isinstance(exc, ProviderError) else type(exc).__name__
                    state["errors"][name] = code
                    self.cooldowns[name] = (time.time() + getattr(exc, "retry_after", 60), code)
                    break
                finally:
                    state["api_calls"] += counter[0]
            state["provider_status"][name] = "error" if name in state["errors"] else "ok" if rows else "empty"
            with self.store.session_lock(state["id"]):
                ranked = fuse({n: [Paper(**p) for p in ps] for n, ps in state["lists"].items()}, query)
                latest = self.store.load(state["id"], state["owner"])
                state["frozen"] = max(state["frozen"], latest.get("frozen", 0) if latest else 0)
                previous = latest["papers"] if latest else state["papers"]
                ordered = stable_order([Paper(**p) for p in previous[:state["frozen"]]], ranked)
                state["papers"] = [p.model_dump(mode="json") for p in ordered]
                state["retrieval_ms"] = round((time.perf_counter() - started) * 1000, 2)
                self.store.save(state, self.ttl)
            if state["papers"]:
                self.ready[state["id"]].set()
        try:
            async with self.slots:
                await asyncio.gather(*(provider_work(p) for p in self.providers))
        finally:
            statuses = [s for s in state["provider_status"].values() if s != "unsupported"]
            if statuses and all(s in ("error", "cooldown") for s in statuses) and not state["papers"]:
                old = self.store.cached(state["key"], state["owner"], max_stale=86400, exclude_id=state["id"])
                if old and old["papers"] and time.time() - old.get("data_created_at", old["created_at"]) <= 86400:
                    state["papers"], state["lists"] = old["papers"], old["lists"]
                    state["stale"], state["data_created_at"] = True, old.get("data_created_at", old["created_at"])
                    state["cursors"] = {name: None for name in state["cursors"]}
            with self.store.session_lock(state["id"]):
                latest = self.store.load(state["id"], state["owner"])
                state["frozen"] = max(state["frozen"], latest.get("frozen", 0) if latest else 0)
                state["loading"] = False
                state["initial_complete"] = True
                state["retrieval_ms"] = round((time.perf_counter() - started) * 1000, 2)
                self.store.save(state, self.ttl if any(state["lists"].values()) and not state["stale"] else min(60, self.ttl))
            self.ready[state["id"]].set()

    def expand(self, state):
        if self.is_running(state["id"]):
            return
        if state.get("stale"):
            return
        if len(self.jobs) >= 8:
            raise RuntimeError("Search queue is full; retry shortly")
        sizes = {p.name: len(state["lists"].get(p.name, [])) for p in self.providers}
        if sum(sizes.values()) >= self.max_candidates:
            return
        targets, remaining = {}, self.max_candidates - sum(sizes.values())
        for name, size in sizes.items():
            cap = (1000 if state["query"]["sort"] == "relevance" else 10000000) if name == "semantic_scholar" else 30000
            step = min(max(self.initial[name], size), remaining, cap - size)
            if name == "semantic_scholar" and state["query"]["sort"] != "relevance":
                step = min(1000, remaining // 1000 * 1000)
            targets[name] = size + max(0, step)
            remaining -= max(0, step)
        state["loading"] = True
        self.store.save(state, self.ttl)
        self.launch(state, targets)

    def response(self, state, page=1, page_size=20, cache_hit=True, started=None):
        offset = (page - 1) * page_size
        total = len(state["papers"])
        candidates = sum(len(rows) for rows in state["lists"].values())
        frozen = max(state.get("frozen", 0), min(total, offset + page_size))
        if state.get("initial_complete", True) and frozen != state.get("frozen", 0):
            state["frozen"] = frozen
            self.store.save(state, self.ttl)
        elapsed = round((time.perf_counter() - started) * 1000, 2) if started else 0
        self.requests += 1
        self.hits += int(cache_hit)
        self.latencies.append(elapsed)
        log.info("search session=%s cache_hit=%s api_calls=%s elapsed_ms=%s", state["id"], cache_hit, state["api_calls"], elapsed)
        return {"session_id": state["id"], "papers": state["papers"][offset:offset + page_size],
                "page": page, "page_size": page_size, "total": total, "candidates": candidates,
                "loading": state["loading"] and self.is_running(state["id"]),
                "has_more": offset + page_size < total,
                "can_expand": candidates < self.max_candidates and any(c is not None for c in state["cursors"].values()),
                "provider_errors": state["errors"], "cache_hit": cache_hit,
                "provider_status": state.get("provider_status", {}), "provider_skipped": state.get("provider_skipped", {}),
                "provider_counts": {name: len(rows) for name, rows in state["lists"].items()},
                "stale": state.get("stale", False), "data_age_seconds": round(time.time() - state.get("data_created_at", state.get("created_at", time.time()))),
                "provisional": not state.get("initial_complete", True),
                "api_calls": state["api_calls"], "elapsed_ms": elapsed, "retrieval_ms": state["retrieval_ms"],
                "ranking": "RRF k=60; existing session positions frozen, new papers appended"}

    def metrics(self):
        latencies = sorted(self.latencies)
        def percentile(p):
            return latencies[min(len(latencies) - 1, int((len(latencies) - 1) * p))] if latencies else None
        return {"requests": self.requests, "cache_hit_ratio": self.hits / self.requests if self.requests else 0,
                "p50_ms": percentile(.5), "p95_ms": percentile(.95), "active_searches": len(self.jobs),
                "providers": {p.name: {"calls": p.http.calls, "successes": p.http.successes,
                    "success_ratio": p.http.successes / p.http.calls if p.http.calls else None} for p in self.providers}}

    async def close(self):
        tasks = list(self.jobs.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
