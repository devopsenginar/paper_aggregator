"""Health check endpoint."""

from flask.views import MethodView
from flask_smorest import Blueprint

from app.schemas import HealthSchema

blp = Blueprint("health", __name__, url_prefix="/api", description="Service health")


@blp.route("/health")
class HealthResource(MethodView):
    """Expose a lightweight health check for local and deployment demos."""

    @blp.response(200, HealthSchema)
    def get(self) -> dict[str, str]:
        """Return the service's current health status.

        Returns:
            A JSON object with status set to ``ok``.
        """
        return {"status": "ok"}
