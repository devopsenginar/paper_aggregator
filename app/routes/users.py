"""User registration, login, and profile endpoints."""

from flask.views import MethodView
from flask import session
from flask_smorest import Blueprint, abort
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from app.extensions import db
from app.models import User
from app.schemas import (
    ChangePasswordSchema,
    LoginResponseSchema,
    LoginSchema,
    RegisterUserSchema,
    UpdateEmailSchema,
    UserCreatedSchema,
    UserSchema,
)

blp = Blueprint("users", __name__, url_prefix="/api", description="User registration and login")


@blp.route("/users")
class UserCollection(MethodView):
    """Register a user account."""

    @blp.arguments(RegisterUserSchema, error_status_code=400)
    @blp.response(201, UserCreatedSchema)
    def post(self, payload: dict[str, str]) -> dict[str, int]:
        """Create an account with a securely hashed password.

        Args:
            payload: Validated username and plaintext password from the request.

        Returns:
            The newly created user's identifier.
        """
        user = User(
            username=payload["username"],
            email=payload["email"].strip().lower(),
            password_hash=generate_password_hash(payload["password"]),
        )
        db.session.add(user)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            if db.session.query(User.id).filter_by(username=payload["username"]).first():
                abort(409, message="Username already exists.")
            if db.session.query(User.id).filter_by(email=user.email).first():
                abort(409, message="Email address is already registered.")
            raise
        session.clear()
        session["user_id"] = user.id
        return {"id": user.id}


@blp.route("/users/<int:user_id>")
class UserResource(MethodView):
    """Retrieve a user's public profile."""

    @blp.response(200, UserSchema)
    def get(self, user_id: int) -> User:
        """Return a user's public profile without credential data.

        Args:
            user_id: The database identifier of the user.

        Returns:
            The requested user's public profile.
        """
        user = db.session.get(User, user_id)
        if user is None:
            abort(404, message="User not found.")
        return user

    @blp.arguments(ChangePasswordSchema, error_status_code=400)
    @blp.response(200, UserSchema)
    def put(self, payload: dict[str, str], user_id: int) -> User:
        """Change the authenticated user's password after verifying the current one.

        Args:
            payload: Validated current and new passwords.
            user_id: The authenticated user's database identifier.

        Returns:
            The updated public user profile.
        """
        user = db.session.get(User, user_id)
        if user is None:
            abort(404, message="User not found.")
        if not check_password_hash(user.password_hash, payload["current_password"]):
            abort(400, message="Current password is incorrect.")
        user.password_hash = generate_password_hash(payload["new_password"])
        db.session.commit()
        return user

    @blp.arguments(UpdateEmailSchema, error_status_code=400)
    @blp.response(200, UserSchema)
    def patch(self, payload: dict[str, str], user_id: int) -> User:
        """Set or update the authenticated user's email address.

        Args:
            payload: Validated email address.
            user_id: The authenticated user's database identifier.

        Returns:
            The updated public user profile.
        """
        user = db.session.get(User, user_id)
        if user is None:
            abort(404, message="User not found.")
        normalized_email = payload["email"].strip().lower()
        user.email = normalized_email
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            if db.session.query(User.id).filter_by(email=normalized_email).first():
                abort(409, message="Email address is already registered.")
            raise
        return user


@blp.route("/login")
class LoginResource(MethodView):
    """Authenticate credentials and establish a signed session cookie."""

    @blp.arguments(LoginSchema, error_status_code=400)
    @blp.response(200, LoginResponseSchema)
    def post(self, payload: dict[str, str]) -> dict[str, int]:
        """Validate a username and password.

        Args:
            payload: Validated username and plaintext password from the request.

        Returns:
            The authenticated user's identifier; the response also sets a session cookie.
        """
        user = db.session.query(User).filter_by(username=payload["username"]).first()
        if user is None or not check_password_hash(user.password_hash, payload["password"]):
            abort(401, message="Invalid username or password.")
        session.clear()
        session["user_id"] = user.id
        return {"user_id": user.id}


@blp.route("/logout")
class LogoutResource(MethodView):
    """End the current browser session."""

    @blp.response(204)
    def post(self) -> None:
        """Clear the authenticated user's session.

        Returns:
            None; successful logout has an empty response body.
        """
        session.clear()
