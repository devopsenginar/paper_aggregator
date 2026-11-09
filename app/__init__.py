"""Application factory and Flask application setup for the paper aggregator."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from flask import Flask, jsonify, redirect, render_template, request, session, url_for
from werkzeug.exceptions import HTTPException

from app.config import Config
from app.extensions import db
from app.providers import get_provider  # noqa: F401
from app.routes.health import blp as health_blp
from app.routes.papers import blp as papers_blp
from app.routes.tags import blp as tags_blp
from app.routes.users import blp as users_blp


def create_app(test_config: Mapping[str, Any] | None = None) -> Flask:
    """Create and configure the Flask application.

    Args:
        test_config: Optional settings that override environment configuration.

    Returns:
        A configured Flask application instance.
    """
    app = Flask(__name__)
    app.config.from_object(Config)
    if test_config is not None:
        app.config.update(test_config)

    db.init_app(app)

    from flask_smorest import Api

    api = Api(app)
    api.register_blueprint(health_blp)
    api.register_blueprint(users_blp)
    api.register_blueprint(tags_blp)
    api.register_blueprint(papers_blp)

    @app.before_request
    def require_login() -> tuple[Any, int] | None:
        """Require a login for application APIs and enforce user-level isolation.

        Returns:
            A JSON error response when access is not allowed, otherwise None.
        """
        if request.endpoint is None or not request.path.startswith("/api/"):
            return None

        public_routes = {
            ("GET", "/api/health"),
            ("POST", "/api/users"),
            ("POST", "/api/login"),
        }
        if (request.method, request.path) in public_routes:
            return None

        user_id = session.get("user_id")
        if user_id is None:
            return jsonify({"message": "Login required.", "code": 401}), 401

        route_user_id = (request.view_args or {}).get("user_id")
        if route_user_id is not None and route_user_id != user_id:
            return jsonify({"message": "You can only access your own account.", "code": 403}), 403
        return None

    @app.get("/")
    def index() -> str:
        """Render the login page or authenticated research workspace.

        Returns:
            The page appropriate to the current session.
        """
        from app.models import User

        user = db.session.get(User, session.get("user_id")) if session.get("user_id") else None
        if user is None:
            session.clear()
        return render_template("index.html", user=user)

    @app.get("/profile")
    def profile() -> Any:
        """Render the account and followed-topic management page.

        Returns:
            The profile page, or a redirect to the sign-in page if logged out.
        """
        from app.models import User

        user_id = session.get("user_id")
        user = db.session.get(User, user_id) if user_id else None
        if user is None:
            session.clear()
            return redirect(url_for("index"))
        return render_template("profile.html", user=user)

    @app.errorhandler(HTTPException)
    def handle_http_error(error: HTTPException) -> tuple[Any, int]:
        """Return HTTP errors in the API's documented JSON format.

        Args:
            error: The HTTP exception raised by Flask or a route.

        Returns:
            A JSON response and the associated HTTP status code.
        """
        data = getattr(error, "data", {})
        body = {
            "message": data.get("message", error.description),
            "code": error.code,
        }
        if "errors" in data:
            body["errors"] = data["errors"]
        elif "messages" in data:
            body["errors"] = data["messages"]
        return jsonify(body), error.code or 500

    @app.cli.command("init-db")
    def init_db() -> None:
        """Create database tables and seed the built-in arXiv tags.

        Returns:
            None.
        """
        from app.models import ensure_user_email_schema, seed_tags

        db.create_all()
        ensure_user_email_schema()
        seed_tags()
        print("Database tables created and tags seeded.")

    return app
