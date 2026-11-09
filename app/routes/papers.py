"""Live paper retrieval endpoint."""

from typing import Any

from flask import current_app
from flask.views import MethodView
from flask_smorest import Blueprint, abort
import requests
from xml.etree.ElementTree import ParseError

from app.extensions import db
from app.models import Tag
from app.providers import get_provider
from app.schemas import PaperQuerySchema, PaperSchema

blp = Blueprint("papers", __name__, url_prefix="/api", description="Live research paper search")


@blp.route("/papers")
class PaperCollection(MethodView):
    """Fetch recent papers from the configured provider."""

    @blp.arguments(PaperQuerySchema, location="query", error_status_code=400)
    @blp.response(200, PaperSchema(many=True))
    def get(self, query: dict[str, Any]) -> list[dict[str, Any]]:
        """Fetch the latest papers matching a known topic tag.

        Args:
            query: Validated tag name and result limit.

        Returns:
            Paper records normalized to the provider-independent API format.
        """
        tag_name = query["tag"]
        if db.session.query(Tag.id).filter_by(name=tag_name).first() is None:
            abort(404, message="Tag not found.")

        provider = get_provider(current_app.config["PAPER_PROVIDER"])
        try:
            return provider.fetch_latest(tag=tag_name, limit=query["limit"])
        except (requests.RequestException, ParseError) as error:
            abort(502, message=f"Paper provider request failed: {error}")
