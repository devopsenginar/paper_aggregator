"""Only this container's RQ worker heartbeat satisfies its health check."""
import os
from datetime import datetime, timezone

from redis import Redis
from rq import Worker


if __name__ == "__main__":
    redis = Redis.from_url(os.environ["REDIS_URL"])
    hostname = os.environ["HOSTNAME"]
    workers = [worker for worker in Worker.all(connection=redis) if worker.hostname == hostname]
    assert any(worker.last_heartbeat and (datetime.now(timezone.utc) - worker.last_heartbeat).total_seconds() < 90
               for worker in workers), "This container has no live RQ worker"
