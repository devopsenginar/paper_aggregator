# `tests/` Specification

## Test framework

Tests use pytest and Flask's test client. Most HTTP/API tests construct the
app factory with an in-memory SQLite database, create schema, seed default
tags, then drop the database after each fixture.

## Coverage

`test_smoke.py` covers health, app factory/database compatibility, UI and
static assets, registration/email validation, login-gated access, user
isolation, account updates, tags, and paper retrieval with external HTTP
requests mocked.

## Running tests

From the project root:

```sh
python -m pip install '.[dev]'
python -m pytest -q
```

The project virtual environment can run the same suite with
`.venv/bin/python -m pytest -q`.

## Change expectations

Add focused tests for new routes, validation rules, schema changes, provider
normalization, and auth behavior. Provider tests must mock external HTTP calls;
the automated test suite should not depend on live arXiv availability.
