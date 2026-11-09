"""Marshmallow schemas used for request validation and API responses."""

from marshmallow import Schema, fields, validate
from marshmallow_sqlalchemy import SQLAlchemyAutoSchema

from app.models import Tag, User, UserTag


class UserSchema(SQLAlchemyAutoSchema):
    """Public user representation, deliberately excluding password hashes."""

    class Meta:
        model = User
        exclude = ("password_hash",)
        load_instance = False


class TagSchema(SQLAlchemyAutoSchema):
    """Serialized representation of an available topic tag."""

    class Meta:
        model = Tag
        load_instance = False


class UserTagSchema(SQLAlchemyAutoSchema):
    """Serialized representation of a user/tag association."""

    class Meta:
        model = UserTag
        load_instance = False


class RegisterUserSchema(Schema):
    """Validated request body for user registration."""

    username = fields.String(required=True, validate=validate.Length(min=1, max=80))
    email = fields.Email(required=True, validate=validate.Length(max=254))
    password = fields.String(required=True, load_only=True, validate=validate.Length(min=8))


class LoginSchema(Schema):
    """Validated request body for password login."""

    username = fields.String(required=True)
    password = fields.String(required=True, load_only=True)


class ChangePasswordSchema(Schema):
    """Validated request body for changing the current user's password."""

    current_password = fields.String(required=True)
    new_password = fields.String(required=True, validate=validate.Length(min=8))


class UpdateEmailSchema(Schema):
    """Validated request body for updating the current user's email address."""

    email = fields.Email(required=True, validate=validate.Length(max=254))


class UserCreatedSchema(Schema):
    """Response body for successful registration."""

    id = fields.Integer(required=True)


class LoginResponseSchema(Schema):
    """Response body for successful login."""

    user_id = fields.Integer(required=True)


class TagCreateSchema(Schema):
    """Validated request body for creating a tag."""

    name = fields.String(required=True, validate=validate.Length(min=1, max=80))
    description = fields.String(allow_none=True, load_default=None)


class TagAttachSchema(Schema):
    """Validated request body for attaching a tag by name."""

    tag = fields.String(required=True, validate=validate.Length(min=1, max=80))


class PaperQuerySchema(Schema):
    """Validated query parameters for paper retrieval."""

    tag = fields.String(required=True)
    limit = fields.Integer(load_default=10, validate=validate.Range(min=1, max=50))


class PaperSchema(Schema):
    """Unified representation of a paper returned by any provider."""

    title = fields.String(required=True)
    authors = fields.List(fields.String(), required=True)
    abstract = fields.String(required=True)
    url = fields.String(required=True)
    published = fields.String(required=True)
    source_id = fields.String(required=True)
    source = fields.String(required=True)


class HealthSchema(Schema):
    """Health check response."""

    status = fields.String(required=True)
