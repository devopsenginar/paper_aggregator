"""RQ entrypoints: each worker process performs one bounded search job."""
import asyncio
import os

import httpx
from redis import Redis
from rq import Queue, Worker

from app.search.providers import configured_providers
from app.search.service import SearchService
from app.search.store import create_store


def retrieve(sid, owner, targets):
    async def run():
        store = create_store()
        try:
            state = store.load(sid, owner)
            if not state:
                return
            async with httpx.AsyncClient(timeout=httpx.Timeout(12, connect=4),
                    limits=httpx.Limits(max_connections=6),
                    headers={"User-Agent": os.getenv("PROVIDER_USER_AGENT", "PaperAggregator/0.2 (research MVP)")}) as client:
                service = SearchService(store, configured_providers(client, store))
                service.ready[sid] = asyncio.Event()
                await service.retrieve(state, targets)
        finally:
            store.close()
    asyncio.run(run())


def failed(job, connection, exception_type, exception_value, traceback):
    sid, owner, _ = job.args
    store = create_store()
    try:
        with store.session_lock(sid):
            state = store.load(sid, owner)
            if state:
                state["loading"] = False
                state["initial_complete"] = True
                state["errors"]["worker"] = "job_failed"
                store.save(state, 60)
        connection.zrem("search:active", sid)
    finally:
        store.close()


if __name__ == "__main__":
    connection = Redis.from_url(os.environ["REDIS_URL"])
    Worker([Queue("search", connection=connection)], connection=connection, worker_ttl=60).work()
