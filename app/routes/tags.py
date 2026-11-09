"""Tag management and per-user tag selection endpoints."""

from flask.views import MethodView
from flask_smorest import Blueprint, abort
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import Tag, User, UserTag
from app.schemas import TagAttachSchema, TagCreateSchema, TagSchema

blp = Blueprint("tags", __name__, url_prefix="/api", description="Research topic tags")


@blp.route("/tags")
class TagCollection(MethodView):
    """List and create globally available topic tags."""

    @blp.response(200, TagSchema(many=True))
    def get(self) -> list[Tag]:
        """List every available topic tag.

        Returns:
            The available tags ordered by name.
        """
        return list(db.session.query(Tag).order_by(Tag.name).all())

    @blp.arguments(TagCreateSchema, error_status_code=400)
    @blp.response(201, TagSchema)
    def post(self, payload: dict[str, str | None]) -> Tag:
        """Create a new topic tag.

        Args:
            payload: Validated tag name and optional description.

        Returns:
            The newly created tag.
        """
        tag = Tag(name=payload["name"], description=payload.get("description"))
        db.session.add(tag)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            if db.session.query(Tag.id).filter_by(name=payload["name"]).first():
                abort(409, message="Tag already exists.")
            raise
        return tag

@blp.route("/users/<int:user_id>/tags2")
class UserTagCollection(MethodView):
    """List or attach tags for a specific user."""

    @blp.response(200, TagSchema(many=True))
    def get(self, user_id: int) -> list[Tag]:
        """List tags selected by one user.

        Args:
            user_id: The database identifier of the user.

        Returns:
            The user's selected tags ordered by name.
        """
        user = db.session.get(User, user_id)
        if user is None:
            abort(404, message="User not found.")
        return list(db.session.query(Tag).join(UserTag).filter(UserTag.user_id == user_id).order_by(Tag.name).all())


@blp.route("/users/<int:user_id>/tags")
class UserTagCollection(MethodView):
    """List or attach tags for a specific user."""

    @blp.response(200, TagSchema(many=True))
    def get(self, user_id: int) -> list[Tag]:
        """List tags selected by one user.

        Args:
            user_id: The database identifier of the user.

        Returns:
            The user's selected tags ordered by name.
        """
        user = db.session.get(User, user_id)
        if user is None:
            abort(404, message="User not found.")
        return list(db.session.query(Tag).join(UserTag).filter(UserTag.user_id == user_id).order_by(Tag.name).all())

    @blp.arguments(TagAttachSchema, error_status_code=400)
    @blp.response(201, TagSchema)
    def post(self, payload: dict[str, str], user_id: int) -> Tag:
        """Attach an existing tag to one user.

        Args:
            payload: Validated tag name.
            user_id: The database identifier of the user.

        Returns:
            The attached tag.
        """
        user = db.session.get(User, user_id)
        if user is None:
            abort(404, message="User not found.")
        tag = db.session.query(Tag).filter_by(name=payload["tag"]).first()
        if tag is None:
            abort(404, message="Tag not found.")
        if tag in user.tags:
            abort(409, message="Tag is already attached to this user.")

        user.tags.append(tag)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            abort(409, message="Tag is already attached to this user.")
        return tag


@blp.route("/users/<int:user_id>/tags/<string:tag_name>")
class UserTagResource(MethodView):
    """Detach a topic tag from a specific user."""

    @blp.response(204)
    def delete(self, user_id: int, tag_name: str) -> None:
        """Detach a tag from one user.

        Args:
            user_id: The database identifier of the user.
            tag_name: The name of the tag to detach.

        Returns:
            None; successful deletion has an empty response body.
        """
        user = db.session.get(User, user_id)
        if user is None:
            abort(404, message="User not found.")
        tag = db.session.query(Tag).filter_by(name=tag_name).first()
        if tag is None or tag not in user.tags:
            abort(404, message="Tag is not attached to this user.")
        user.tags.remove(tag)
        db.session.commit()
