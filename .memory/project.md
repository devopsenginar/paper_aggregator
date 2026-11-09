# Project Overview

## Purpose

Research Paper Aggregator is a Python 3.11+ Flask web application and REST API.
Users register and log in, follow research-topic tags, and fetch current
papers from an external provider. User, tag, and association data is stored in
PostgreSQL; paper results are fetched live and are not persisted.

The initial provider is arXiv. The provider interface and registry are
intended to allow additional sources without changing paper route behavior.

## Repository map

```text
app/          Flask application, API, templates, static assets, providers
deploy/       Native VM service and Nginx configuration
terraform/    Three-VM Google Cloud deployment
tests/        Pytest API and UI tests
.memory/      Folder-by-folder project specifications
```

Root files define the Python distribution, local Docker Compose development
stack, Task workflows, and user-facing setup documentation. See
[root-files.md](root-files.md).

## Runtime shape

```text
Browser
  -> Nginx frontend VM
  -> Flask/Gunicorn backend VM
  -> PostgreSQL database VM
  -> external paper-provider API (currently arXiv)
```

The browser UI is rendered by Flask and served behind Nginx. Nginx proxies all
paths, preserving same-origin browser requests and the signed session cookie.

## Technology and boundaries

- Python package: setuptools / `pyproject.toml`.
- Web/API: Flask application factory, Flask-SQLAlchemy, flask-smorest, and
  Marshmallow schemas.
- Database: PostgreSQL for VM/Compose deployments. Tests use in-memory SQLite.
- External HTTP/XML: `requests` and Python's Atom/XML parser.
- Passwords: Werkzeug password hashing helpers.
- VM deployment: Taskfile plus OrbStack CLI; GCP uses Terraform.
- Papers: fetched at request time; no paper table or persistent paper cache.

## Configuration and security expectations

Configuration is supplied through environment variables and optionally a
local `.env`. Set a unique, long `SECRET_KEY` and a strong database password
for every non-demo deployment. Keep credentials and Terraform state private.
Use HTTPS and enable secure session cookies when serving outside a local demo.

Account creation and login establish a signed, HTTP-only session cookie.
Protected API endpoints require the session, and account-scoped routes enforce
that the requested user ID matches the logged-in user. The demo has no roles
or separate administrator authorization.

## Contributing and specification maintenance

Keep API contracts, provider output, and deployment behavior consistent when
changing the implementation. Update the matching specification under
`.memory/` and user-facing setup guidance in `README.md` when relevant.
Run focused tests and validate Task/Terraform changes before claiming a
deployment change is ready.
