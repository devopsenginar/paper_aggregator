"""Read-only homepage load through the application's public Ingress."""

from locust import HttpUser, between, task


class WebsiteUser(HttpUser):
    # Short think time helps generate CPU load for the HPA demonstration.
    wait_time = between(0.05, 0.2)

    @task
    def homepage(self):
        with self.client.get("/", timeout=15, catch_response=True) as response:
            if response.status_code == 200 and "<html" not in response.text.lower():
                response.failure("Expected the application HTML homepage")
