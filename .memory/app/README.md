# `app/` Specification

## Responsibilities

`app/` is the installable Flask application package. It owns HTTP routes,
validation and response schemas, persistence models, the provider registry,
and server-rendered browser pages and assets.

## Module map

- `__init__.py`: `create_app()` factory, extension setup, Blueprint
  registration, API login enforcement, UI routes, JSON HTTP error formatting,
  and the `init-db` Flask CLI command.
- `config.py`: environment-backed Flask, database, session, and OpenAPI
  configuration.
- `extensions.py`: shared Flask-SQLAlchemy extension instance.
- `models.py`: users, tags, user/tag associations, tag seeding, and the
  existing-user email-schema upgrade helper.
- `schemas.py`: Marshmallow and SQLAlchemyAutoSchema request/response
  validation.
- `cli.py`: installed `paper-aggregator` entry point to Flask's CLI.
- `routes/`: API health, account/login, tags, and paper resources. See
  [routes.md](routes.md).
- `providers/`: provider abstraction, registry, and arXiv adapter. See
  [providers.md](providers.md).
- `templates/`: Jinja pages for login/research workspace and profile.
- `static/`: browser JavaScript and CSS.

## Data model

- `User`: integer ID, unique username, nullable-but-unique email for legacy
  compatibility, password hash, UTC creation timestamp, and selected tags.
- `Tag`: integer ID, unique name, optional description, and users selecting it.
- `UserTag`: join table with foreign keys and a uniqueness constraint on the
  user/tag pair.

Passwords are stored as Werkzeug hashes and are excluded from public user
serialization. On `init-db`, tables are created, the email column/index is
added to old user schemas if missing, and five default arXiv tags are seeded
when the tags table is empty.

## Session and access behavior

The API uses Flask's signed session cookie. Registration and login are public
and establish the session; health is public. Other `/api/` endpoints require a
logged-in session. Routes containing a user ID reject access to another
account. The UI shows the workspace only after login and redirects logged-out
profile visits to the root page.

The demo has no administrator role. Therefore tag creation is subject to the
same login requirement as other API routes.

## OpenAPI

The Flask-Smorest API exposes OpenAPI 3.0.2, Swagger UI at `/swagger-ui`, and
ReDoc at `/redoc`. Request and response shapes are defined by schemas and
route decorators.

## Configuration

- `DATABASE_URL`: SQLAlchemy database connection string. PostgreSQL URL
  variants are normalized for psycopg2.
- `SECRET_KEY`: Flask session-signing key; replace the development default.
- `SESSION_COOKIE_SECURE`: enable when HTTPS is used.
- `PAPER_PROVIDER`: registered provider name; defaults to `arxiv`.
- OpenAPI title/version and CDN paths are set in Flask configuration.

## Packaging constraints

The package distribution must include `templates/*.html` and `static/*`.
`pyproject.toml` declares `app*` packages and these package-data patterns.
After changing resource placement, build and inspect a wheel to ensure the
installed package still renders both pages and assets.
