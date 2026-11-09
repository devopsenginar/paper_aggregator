# `app/routes/` API Specification

All API routes use Flask-Smorest Blueprints and MethodView resources. Requests
are validated with Marshmallow schemas, and documented responses are
serialized through those schemas. API HTTP errors use a JSON body containing
`message` and `code`.

## Public endpoints

| Method and path | Behavior |
|---|---|
| `GET /api/health` | Returns `{"status":"ok"}`. |
| `POST /api/users` | Registers username, email, password; returns `201` and an ID, hashes the password, and starts a session. |
| `POST /api/login` | Checks username/password and starts a session; returns user ID. |

## Authenticated account endpoints

| Method and path | Behavior |
|---|---|
| `GET /api/users/{user_id}` | Returns public account data; password hash is excluded. |
| `PUT /api/users/{user_id}` | Changes password after validating the current password. |
| `PATCH /api/users/{user_id}` | Updates normalized email address. |
| `POST /api/logout` | Clears the session; returns `204`. |

Account-specific requests must match the logged-in session's user ID. Username
and email uniqueness conflicts use `409`; missing users use `404`.

## Authenticated tag endpoints

| Method and path | Behavior |
|---|---|
| `GET /api/tags` | Lists available tags in name order. |
| `POST /api/tags` | Creates a global tag; duplicate name returns `409`. |
| `GET /api/users/{user_id}/tags` | Lists the user's selected tags. |
| `POST /api/users/{user_id}/tags` | Attaches an existing tag; returns `201`; missing user/tag returns `404`, duplicate association returns `409`. |
| `DELETE /api/users/{user_id}/tags/{tag_name}` | Removes a tag; missing user or association returns `404`; success returns `204`. |

Although global tag creation is described as admin-style in the demo brief,
the implementation has no role system: all API routes other than health,
registration, and login require a logged-in session.

## Authenticated paper endpoint

`GET /api/papers?tag=cs.AI&limit=10` validates the tag against the database,
requires `limit` in the range 1–50 (default 10), and fetches live data from
the configured provider. Unknown tags return `404`; malformed parameters
return `400`; provider/network/XML failures return `502`.

Each result contains `title`, `authors`, `abstract`, `url`, `published`,
`source_id`, and `source`. Paper records are not persisted.

## Authentication enforcement

The app factory's request hook protects `/api/` endpoints with the signed
session cookie. It also checks `user_id` route arguments to prevent one user
from operating on another user's account or tags. The current model is a
university/demo implementation, not a substitute for production security
review, CSRF defenses, or role-based administration.

## Implementation note

The current `app/routes/tags.py` also defines a second collection handler at
`/api/users/{user_id}/tags2`. It is not part of the intended API above and
should be reviewed and removed if it is accidental before publishing a stable
API contract.
