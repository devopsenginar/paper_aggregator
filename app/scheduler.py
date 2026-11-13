"""One scheduler container triggers the existing notification cadence."""
import logging
import os
import signal
import threading
from pathlib import Path

import httpx

log = logging.getLogger(__name__)


def main():
    logging.basicConfig(level=logging.INFO)
    stopped = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stopped.set())
    signal.signal(signal.SIGINT, lambda *_: stopped.set())
    interval = max(30, int(os.getenv("SCHEDULER_POLL_SECONDS", "300")))
    base = os.environ["NOTIFICATION_SERVICE_URL"].rstrip("/")
    with httpx.Client(timeout=1800) as client:
        while not stopped.is_set():
            try:
                response = client.post(base + "/internal/notifications",
                    headers={"Authorization": "Bearer " + os.environ["SCHEDULER_SECRET"]})
                response.raise_for_status()
                log.info("Notification check completed: HTTP %s", response.status_code)
            except httpx.HTTPError:
                log.warning("Notification service unavailable; will retry on the next check")
            Path("/tmp/scheduler-heartbeat").touch()
            stopped.wait(interval)


if __name__ == "__main__":
    main()
