"""Keep email work in its own service while HTTP replicas own account requests."""
import os

from app.notifications import Notifications


class RemoteNotifications(Notifications):
    async def call(self, path, payload=None):
        try:
            response = await self.client.post(
                os.environ["NOTIFICATION_SERVICE_URL"].rstrip("/") + path,
                json=payload, headers={"Authorization": "Bearer " + os.environ["SCHEDULER_SECRET"]},
                timeout=300)
            response.raise_for_status()
            return response.json()
        except Exception:
            return {"sent": False, "reason": "delivery_service_unavailable"}

    async def initial_digest(self, sid, owner):
        return await self.call("/internal/notifications/initial", {"sid": sid, "owner": owner})

    async def run(self):
        return await self.call("/internal/notifications")
