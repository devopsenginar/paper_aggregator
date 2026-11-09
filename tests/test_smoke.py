"""Smoke tests for the application's main REST API flows."""

from collections.abc import Iterator

import pytest
import requests
from sqlalchemy import inspect

from app import create_app
from app.extensions import db
from app.models import ensure_user_email_schema, seed_tags


@pytest.fixture()
def client() -> Iterator[object]:
    """Create an isolated in-memory application and its seeded database.

    Returns:
        A Flask test client.
    """
    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "PAPER_PROVIDER": "arxiv",
        }
    )
    with app.app_context():
        db.create_all()
        seed_tags()
        with app.test_client() as test_client:
            yield test_client
        db.session.remove()
        db.drop_all()


def test_health(client: object) -> None:
    """Confirm the health endpoint returns an OK response.

    Args:
        client: Flask test client fixture.

    Returns:
        None.
    """
    response = client.get("/api/health")  # type: ignore[attr-defined]
    assert response.status_code == 200
    assert response.json == {"status": "ok"}


def test_email_schema_upgrades_existing_users_table() -> None:
    """Confirm existing databases receive the email column and unique index.

    Returns:
        None.
    """
    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
        }
    )
    with app.app_context():
        with db.engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE users ("
                "id INTEGER PRIMARY KEY, username VARCHAR(80) NOT NULL, "
                "password_hash VARCHAR(255) NOT NULL, created_at DATETIME NOT NULL)"
            )
        ensure_user_email_schema()
        inspector = inspect(db.engine)
        assert "email" in {column["name"] for column in inspector.get_columns("users")}
        assert "uq_users_email" in {
            index["name"] for index in inspector.get_indexes("users")
        }


def test_frontend_page_and_assets(client: object) -> None:
    """Confirm the login gate hides the workspace until a session is established.

    Args:
        client: Flask test client fixture.

    Returns:
        None.
    """
    page = client.get("/")  # type: ignore[attr-defined]
    assert page.status_code == 200
    assert b"Create account" in page.data
    assert b"Explore papers" not in page.data
    assert client.get("/profile").status_code == 302  # type: ignore[attr-defined]
    registered = client.post(  # type: ignore[attr-defined]
        "/api/users",
        json={
            "username": "frontend-demo",
            "email": "frontend@example.com",
            "password": "secure-password",
        },
    )
    assert registered.status_code == 201
    authenticated_page = client.get("/")  # type: ignore[attr-defined]
    assert b"Explore papers" in authenticated_page.data
    assert b"SEARCHING YOUR TOPICS" in authenticated_page.data
    assert b'id="paper-tag"' not in authenticated_page.data
    profile_page = client.get("/profile")  # type: ignore[attr-defined]
    assert profile_page.status_code == 200
    assert b"Followed topics" in profile_page.data
    assert b"Change password" in profile_page.data
    assert b"Save email" in profile_page.data
    assert b"frontend@example.com" in profile_page.data
    assert client.get("/static/app.js").status_code == 200  # type: ignore[attr-defined]
    assert client.get("/static/profile.js").status_code == 200  # type: ignore[attr-defined]
    assert client.get("/static/style.css").status_code == 200  # type: ignore[attr-defined]


def test_registration_requires_unique_valid_email(client: object) -> None:
    """Confirm registration validates and uniquely stores email addresses.

    Args:
        client: Flask test client fixture.

    Returns:
        None.
    """
    invalid_email = client.post(  # type: ignore[attr-defined]
        "/api/users",
        json={
            "username": "invalid-email",
            "email": "not-an-email",
            "password": "secure-password",
        },
    )
    assert invalid_email.status_code == 400

    created = client.post(  # type: ignore[attr-defined]
        "/api/users",
        json={
            "username": "email-owner",
            "email": "User@Example.com",
            "password": "secure-password",
        },
    )
    assert created.status_code == 201
    profile = client.get(f"/api/users/{created.json['id']}")  # type: ignore[attr-defined]
    assert profile.json["email"] == "user@example.com"

    duplicate_email = client.post(  # type: ignore[attr-defined]
        "/api/users",
        json={
            "username": "email-duplicate",
            "email": "user@example.com",
            "password": "secure-password",
        },
    )
    assert duplicate_email.status_code == 409
    assert duplicate_email.json["message"] == "Email address is already registered."


def test_user_can_update_email(client: object) -> None:
    """Confirm a logged-in user can update their email and cannot claim another's.

    Args:
        client: Flask test client fixture.

    Returns:
        None.
    """
    first = client.post(  # type: ignore[attr-defined]
        "/api/users",
        json={"username": "email-first", "email": "first@example.com", "password": "secure-password"},
    )
    assert first.status_code == 201
    first_id = first.json["id"]

    second = client.post(  # type: ignore[attr-defined]
        "/api/users",
        json={"username": "email-second", "email": "second@example.com", "password": "secure-password"},
    )
    assert second.status_code == 201

    changed = client.patch(  # type: ignore[attr-defined]
        f"/api/users/{second.json['id']}", json={"email": "First@Example.com"}
    )
    assert changed.status_code == 409

    changed = client.patch(  # type: ignore[attr-defined]
        f"/api/users/{second.json['id']}", json={"email": "updated@example.com"}
    )
    assert changed.status_code == 200
    assert changed.json["email"] == "updated@example.com"
    assert client.get(f"/api/users/{first_id}").status_code == 403  # type: ignore[attr-defined]


def test_application_api_requires_login(client: object) -> None:
    """Confirm protected API endpoints reject requests without a session.

    Args:
        client: Flask test client fixture.

    Returns:
        None.
    """
    for path in ("/api/tags", "/api/papers?tag=cs.AI", "/api/users/1/tags"):
        response = client.get(path)  # type: ignore[attr-defined]
        assert response.status_code == 401
        assert response.json["message"] == "Login required."


def test_user_routes_enforce_session_ownership(client: object) -> None:
    """Confirm a logged-in user cannot access another user's profile or tags.

    Args:
        client: Flask test client fixture.

    Returns:
        None.
    """
    first = client.post(  # type: ignore[attr-defined]
        "/api/users", json={"username": "first-user", "email": "first@example.com", "password": "secure-password"}
    )
    assert first.status_code == 201
    first_user_id = first.json["id"]

    second = client.post(  # type: ignore[attr-defined]
        "/api/users", json={"username": "second-user", "email": "second@example.com", "password": "secure-password"}
    )
    assert second.status_code == 201

    profile = client.get(f"/api/users/{first_user_id}")  # type: ignore[attr-defined]
    assert profile.status_code == 403
    assert profile.json["code"] == 403


def test_change_password(client: object) -> None:
    """Confirm account password changes verify the existing password.

    Args:
        client: Flask test client fixture.

    Returns:
        None.
    """
    created = client.post(  # type: ignore[attr-defined]
        "/api/users", json={"username": "password-user", "email": "password@example.com", "password": "old-password"}
    )
    assert created.status_code == 201
    user_id = created.json["id"]

    wrong_current_password = client.put(  # type: ignore[attr-defined]
        f"/api/users/{user_id}",
        json={"current_password": "incorrect", "new_password": "new-password"},
    )
    assert wrong_current_password.status_code == 400

    changed = client.put(  # type: ignore[attr-defined]
        f"/api/users/{user_id}",
        json={"current_password": "old-password", "new_password": "new-password"},
    )
    assert changed.status_code == 200
    assert "password_hash" not in changed.json

    assert client.post(  # type: ignore[attr-defined]
        "/api/logout"
    ).status_code == 204
    old_login = client.post(  # type: ignore[attr-defined]
        "/api/login", json={"username": "password-user", "password": "old-password"}
    )
    assert old_login.status_code == 401
    new_login = client.post(  # type: ignore[attr-defined]
        "/api/login", json={"username": "password-user", "password": "new-password"}
    )
    assert new_login.status_code == 200


def test_create_user_and_profile(client: object) -> None:
    """Confirm registration works and profile output never contains a password hash.

    Args:
        client: Flask test client fixture.

    Returns:
        None.
    """
    created = client.post(  # type: ignore[attr-defined]
        "/api/users", json={"username": "demo", "email": "demo@example.com", "password": "secure-password"}
    )
    assert created.status_code == 201
    user_id = created.json["id"]

    profile = client.get(f"/api/users/{user_id}")  # type: ignore[attr-defined]
    assert profile.status_code == 200
    assert profile.json["username"] == "demo"
    assert profile.json["email"] == "demo@example.com"
    assert "password_hash" not in profile.json

    login = client.post(  # type: ignore[attr-defined]
        "/api/login", json={"username": "demo", "password": "secure-password"}
    )
    assert login.status_code == 200
    assert login.json == {"user_id": user_id}
    assert client.get("/api/tags").status_code == 200  # type: ignore[attr-defined]
    assert client.post("/api/logout").status_code == 204  # type: ignore[attr-defined]
    assert client.get("/api/tags").status_code == 401  # type: ignore[attr-defined]


def test_list_tags(client: object) -> None:
    """Confirm the built-in category list is available.

    Args:
        client: Flask test client fixture.

    Returns:
        None.
    """
    login = client.post(  # type: ignore[attr-defined]
        "/api/users", json={"username": "tag-reader", "email": "tag-reader@example.com", "password": "secure-password"}
    )
    assert login.status_code == 201
    response = client.get("/api/tags")  # type: ignore[attr-defined]
    assert response.status_code == 200
    assert {tag["name"] for tag in response.json} >= {"cs.AI", "cs.LG", "stat.ML"}

    invalid_limit = client.get("/api/papers?tag=cs.AI&limit=0")  # type: ignore[attr-defined]
    assert invalid_limit.status_code == 400
    assert invalid_limit.json["code"] == 400

    missing_tag = client.get("/api/papers?tag=not.a.tag")  # type: ignore[attr-defined]
    assert missing_tag.status_code == 404
    assert missing_tag.json["message"] == "Tag not found."


def test_fetch_papers(client: object, monkeypatch: pytest.MonkeyPatch) -> None:
    """Confirm paper retrieval parses provider XML into the public JSON shape.

    Args:
        client: Flask test client fixture.
        monkeypatch: Pytest helper used to replace the external HTTP request.

    Returns:
        None.
    """
    login = client.post(  # type: ignore[attr-defined]
        "/api/users", json={"username": "paper-reader", "email": "paper-reader@example.com", "password": "secure-password"}
    )
    assert login.status_code == 201

    atom_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <id>https://arxiv.org/abs/1234.56789</id>
        <title> Example Paper </title>
        <summary> A short abstract. </summary>
        <published>2026-01-02T00:00:00Z</published>
        <author><name> Ada Lovelace </name></author>
        <link href="https://arxiv.org/abs/1234.56789" rel="alternate"/>
      </entry>
    </feed>"""

    class FakeResponse:
        """Minimal requests response replacement for this provider test."""

        content = atom_xml

        def raise_for_status(self) -> None:
            """Match requests.Response.raise_for_status for a successful response.

            Returns:
                None.
            """
            return None

    def fake_get(*args: object, **kwargs: object) -> FakeResponse:
        """Return deterministic Atom XML without making an external request.

        Args:
            args: Positional request arguments.
            kwargs: Keyword request arguments.

        Returns:
            A successful fake HTTP response.
        """
        assert kwargs["params"]["search_query"] == "cat:cs.AI"  # type: ignore[index]
        assert kwargs["params"]["max_results"] == 2  # type: ignore[index]
        return FakeResponse()

    monkeypatch.setattr(requests, "get", fake_get)
    response = client.get("/api/papers?tag=cs.AI&limit=2")  # type: ignore[attr-defined]
    assert response.status_code == 200
    assert response.json == [
        {
            "title": "Example Paper",
            "authors": ["Ada Lovelace"],
            "abstract": "A short abstract.",
            "url": "https://arxiv.org/abs/1234.56789",
            "published": "2026-01-02T00:00:00Z",
            "source_id": "https://arxiv.org/abs/1234.56789",
            "source": "arxiv",
        }
    ]
