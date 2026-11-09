# Root-Level Files Specification

## Python package and startup

- `pyproject.toml`: distribution name/version, Python floor, runtime
  dependencies, optional `production` and `dev` extras, CLI entry point, and
  package data for templates and static assets.
- `requirements.txt`: legacy/simple requirements-file install path retained
  for development and compatibility; keep dependencies aligned with package
  metadata.
- `run.py`: source-checkout development entry point. Supports optional
  `FLASK_SSL_CERT` and `FLASK_SSL_KEY`; production VM deployments use Gunicorn.
- `Dockerfile`: builds the package into an application image and runs
  `init-db` plus Gunicorn.
- `.dockerignore`: limits what enters a local image build.

Build and inspect package artifacts with:

```sh
python -m pip install build twine
python -m build
python -m twine check --strict dist/*
```

## Local development

- `docker-compose.yml`: local PostgreSQL and Flask web services, database
  readiness check, persistent Postgres volume, and host HTTP port
  configuration.
- `.env.example`: names the environment variables expected for local setup;
  copy to `.env` and replace demo values before use.
- `.gitignore`: excludes virtual environments, `.env`, Python caches, build
  outputs, and Terraform state/provider downloads.

For local Docker development, use `docker compose up --build -d`. This is
separate from the native OrbStack/GCP VM deployment stack.

## Taskfile

`Taskfile.yml` contains:

- `orb:*`: create, deploy, inspect, and guarded-delete the three named
  OrbStack VMs. The backend deployment builds and transfers a Python wheel,
  then pip-installs it with the `production` extra.
- `gcp:*`: initialize, validate, plan, apply, and destroy the Terraform
  deployment.

OrbStack machines are local resources and do not use Terraform state.
`task orb:down` is destructive to the selected machines and their data; it
requires explicit confirmation through `CONFIRM_DESTROY=yes`.

## User-facing documentation

`README.md` is the public setup, architecture, API examples, packaging,
provider extension, and deployment guide. Keep it suitable for a new
contributor and consistent with the details in `.memory/`.

## Public-repository hygiene

Before sharing on GitHub, verify that `.env`, credentials, generated database
files, Terraform state, local deployment IPs, and user data are not staged.
Review demo credentials embedded in local-development examples and replace
them with safe placeholders or clearly mark them as local-only.
