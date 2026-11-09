"""SQLAlchemy models for users, tags, and their many-to-many association."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import inspect, text

from app.extensions import db


class User(db.Model):
    """A registered API user."""

    __tablename__ = "users"
    __table_args__ = (db.Index("uq_users_email", "email", unique=True),)

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    email = db.Column(db.String(254), nullable=True)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    tags = db.relationship("Tag", secondary="user_tags", back_populates="users")


def ensure_user_email_schema() -> None:
    """Add the email column and unique index to databases created before email support.

    Returns:
        None.
    """
    inspector = inspect(db.engine)
    if "email" not in {column["name"] for column in inspector.get_columns("users")}:
        with db.engine.begin() as connection:
            connection.execute(text("ALTER TABLE users ADD COLUMN email VARCHAR(254)"))

    inspector = inspect(db.engine)
    if "uq_users_email" not in {index["name"] for index in inspector.get_indexes("users")}:
        with db.engine.begin() as connection:
            connection.execute(
                text("CREATE UNIQUE INDEX uq_users_email ON users (email)")
            )


class Tag(db.Model):
    """An available research topic tag."""

    __tablename__ = "tags"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), unique=True, nullable=False, index=True)
    description = db.Column(db.String(255), nullable=True)
    users = db.relationship("User", secondary="user_tags", back_populates="tags")


class UserTag(db.Model):
    """Association row linking a user to a selected tag."""

    __tablename__ = "user_tags"
    __table_args__ = (
        db.UniqueConstraint("user_id", "tag_id", name="uq_user_tag"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    tag_id = db.Column(db.Integer, db.ForeignKey("tags.id"), nullable=False)


def seed_tags() -> None:
    """Insert the built-in arXiv categories when the tags table is empty.

    Returns:
        None.
    """
    if db.session.query(Tag.id).first() is not None:
        return

    defaults = (
        ("cs.AI", "Artificial Intelligence"),
        ("cs.LG", "Machine Learning"),
        ("cs.CL", "Computation and Language"),
        ("cs.CV", "Computer Vision and Pattern Recognition"),
        ("stat.ML", "Machine Learning (Statistics)"),
    )
    db.session.add_all(Tag(name=name, description=description) for name, description in defaults)
    db.session.commit()
