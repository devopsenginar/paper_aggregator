"""Redis coordination shared by independently scaled search workers."""
import asyncio
import json
import time

from redis import Redis
from redis.asyncio import Redis as AsyncRedis


class ProviderLock:
    """Serialize one provider across workers and preserve its next allowed request."""
    def __init__(self, url, name, transport):
        self.redis = AsyncRedis.from_url(url, decode_responses=True)
        self.name, self.transport = name, transport
        self.local = asyncio.Lock()

    async def __aenter__(self):
        await self.local.acquire()
        self.lock = self.redis.lock(f"provider:{self.name}:lock", timeout=60, thread_local=False)
        try:
            await self.lock.acquire()
            next_request = float(await self.redis.get(f"provider:{self.name}:next") or 0)
            self.transport.next_request = time.monotonic() + max(0, next_request - time.time())
        except BaseException:
            self.local.release()
            raise

    async def __aexit__(self, *exc):
        try:
            delay = max(0, self.transport.next_request - time.monotonic())
            await self.redis.set(f"provider:{self.name}:next", time.time() + delay, ex=max(60, int(delay) + 60))
            await self.lock.release()
        finally:
            self.local.release()

    async def record(self, metric):
        await self.redis.incr(f"provider:{self.name}:{metric}")


class Cooldowns:
    def __init__(self, url):
        self.redis = Redis.from_url(url, decode_responses=True)

    def get(self, name):
        value = self.redis.get(f"provider:{name}:cooldown")
        return json.loads(value) if value else None

    def __setitem__(self, name, value):
        self.redis.set(f"provider:{name}:cooldown", json.dumps(value), ex=max(1, int(value[0] - time.time()) + 1))

    def pop(self, name, default=None):
        self.redis.delete(f"provider:{name}:cooldown")
