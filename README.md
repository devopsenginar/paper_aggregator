# Research Paper Aggregator

A small Flask REST API that lets users select research-topic tags and fetches the latest papers live from arXiv. User and tag metadata is stored in PostgreSQL; paper records are never persisted. The provider registry keeps external paper sources replaceable without coupling the API routes to arXiv.

## Architecture

```text
 Browser
   |
   v
+-------------------+       +------------------------+
| Frontend VM       | ----> | Backend VM             |
| Nginx public edge |       | Flask UI + REST API    |
+-------------------+       +-----------+------------+
                                        |          |
                             +----------v--+   +---v----------------+
                             | DB VM       |   | Provider registry |
                             | PostgreSQL  |   | arXiv Atom API    |
                             +-------------+   +------------------+
```

The UI is currently rendered by Flask, so the separate frontend VM is an Nginx
entrypoint that proxies browser traffic to the backend. This keeps the public
web tier, application tier, and database tier on separate VMs without changing
the existing same-origin cookie/session behavior.

## Scoring-point mapping

| Scoring point | Implementation |
|---|---|
| REST API | Flask MethodView resources for registration, login, profiles, tags, and papers |
| External REST service | `ArxivProvider` calls the arXiv Atom API and normalizes its response |
| Cloud DB | Flask-SQLAlchemy supports local PostgreSQL and any PostgreSQL connection string, including Neon or Cloud SQL |
| Docs | flask-smorest publishes OpenAPI 3.0.2, Swagger UI, and ReDoc |
| Plugin design | Provider interface and registry permit additional providers without changing route logic |

## Run the full app with Docker Compose

Prerequisites: Python 3.11+ and Docker Compose (Docker Desktop or OrbStack).

The `web` service runs the Flask backend and serves the frontend from the same origin. On startup it waits for PostgreSQL, creates the tables, and seeds the built-in tags. The database and app run together through Compose.

1. Create and configure the environment file:

   ```sh
   cp .env.example .env
   ```

2. Build and start the frontend, API, and PostgreSQL:

   ```sh
   docker compose up --build -d
   ```

3. Open the frontend at [http://localhost:5100/](http://localhost:5100/), Swagger UI at [http://localhost:5100/swagger-ui](http://localhost:5100/swagger-ui), or ReDoc at [http://localhost:5100/redoc](http://localhost:5100/redoc). Port 5100 is used by default because macOS may reserve port 5000. To change it, set `APP_PORT`, for example `APP_PORT=5102 docker compose up --build -d`.

4. Follow startup and check service health:

   ```sh
   docker compose ps
   docker compose logs -f web
   ```

5. Stop the services with `docker compose down`. The named PostgreSQL volume remains so your users and tags persist.

Compose uses its internal `db` hostname for the app database connection; the host `.env` `DATABASE_URL` is not used by the containerized app. To connect the app to a cloud Postgres instead, update `DATABASE_URL` under the `web` service in `docker-compose.yml` and remove or disable the local `db` service dependency.

For development without Docker, create a Python virtual environment, install `requirements.txt`, run `flask --app run.py init-db`, then run `python run.py`. Set `DATABASE_URL` to a reachable PostgreSQL connection string first. The test suite can be run with `.venv/bin/python -m pytest`.

## Install as a Python package

The project can be installed from a source checkout or built as a wheel. Python
3.11+ and a reachable PostgreSQL database are required. The package includes
the Flask templates and static assets; it does not bundle PostgreSQL.

Install the package and its production WSGI server into a virtual environment:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install '.[production]'
```

Configure `DATABASE_URL` and a strong `SECRET_KEY` in the environment or a
local `.env`, initialize the database, and start the app:

```sh
paper-aggregator init-db
gunicorn --bind 0.0.0.0:5000 --workers 2 'app:create_app()'
```

For local development, install the test extra and start the Flask development
server:

```sh
python -m pip install '.[dev]'
paper-aggregator run --host 0.0.0.0 --port 5000
```

To build a distributable wheel from the project root:

```sh
python -m pip install build
python -m build
python -m pip install dist/research_paper_aggregator-0.1.0-py3-none-any.whl
```

The installed `paper-aggregator` command exposes Flask CLI commands, including
`init-db`. For a public release, publish the reviewed wheel to a package index;
deployment still needs a PostgreSQL connection, environment configuration,
and a production WSGI server.

## Browser frontend

The Flask app serves a lightweight, responsive frontend at `/`. Registration collects a valid, unique email address along with username and password. After signing in, use the profile link in the header or visit `/profile` to update the email address, change the password, and add or remove followed topics. Paper search stays on the home page and automatically fetches and combines results from all followed topics, so topics are selected only in the profile.

The research workspace is rendered only after registration or login. Registration and login issue a signed, HTTP-only session cookie; protected API routes require that cookie, and user profile/tag routes enforce ownership against the logged-in user. Logging out clears the session. For deployment, set `SECRET_KEY` to a long, random value in `.env`; enable `SESSION_COOKIE_SECURE=true` when serving the application over HTTPS.

Visit `/profile` to manage the account and followed topics. The profile page shows the account ID and membership date, provides password changes that verify the current password, and lets the user add or remove topic tags.

## API examples

The examples assume Docker Compose is running on its default port, `http://localhost:5100`. For the non-Docker development server, replace port 5100 with 5000.

### Health

```sh
curl http://localhost:5100/api/health
```

### Register and read a user

```sh
curl -X POST http://localhost:5100/api/users \
  -H 'Content-Type: application/json' \
  -c cookies.txt \
  -d '{"username":"demo","email":"demo@example.com","password":"secure-password"}'

curl -b cookies.txt http://localhost:5100/api/users/1
```

### Login

```sh
curl -X POST http://localhost:5100/api/login \
  -H 'Content-Type: application/json' \
  -c cookies.txt \
  -d '{"username":"demo","password":"secure-password"}'
```

Login verifies the password hash, returns the user ID, and sets a signed session cookie. Registration also starts a session automatically. The browser sends the cookie with same-origin API requests. Use `POST /api/logout` to end the session.

Change a password while logged in:

```sh
curl -X PUT http://localhost:5100/api/users/1 \
  -H 'Content-Type: application/json' \
  -b cookies.txt \
  -d '{"current_password":"secure-password","new_password":"new-secure-password"}'
```

Update the current user's email while logged in:

```sh
curl -X PATCH http://localhost:5100/api/users/1 \
  -H 'Content-Type: application/json' \
  -b cookies.txt \
  -d '{"email":"new-address@example.com"}'
```

The database initialization command adds the nullable email column and unique index to an existing `users` table. Existing accounts remain intact and can add their email from `/profile`.

### List and create tags

```sh
curl -b cookies.txt http://localhost:5100/api/tags

curl -X POST http://localhost:5100/api/tags \
  -H 'Content-Type: application/json' \
  -b cookies.txt \
  -d '{"name":"math.ST","description":"Statistics Theory"}'
```

### Attach, list, and detach a user's tags

```sh
curl -X POST http://localhost:5100/api/users/1/tags \
  -H 'Content-Type: application/json' \
  -b cookies.txt \
  -d '{"tag":"cs.AI"}'

curl -b cookies.txt http://localhost:5100/api/users/1/tags

curl -X DELETE -b cookies.txt http://localhost:5100/api/users/1/tags/cs.AI
```

These endpoints scope tag operations by user ID. In a real deployment, user ownership would additionally be enforced using an authenticated token.

### Fetch papers

```sh
curl -b cookies.txt 'http://localhost:5100/api/papers?tag=cs.AI&limit=10'
```

`limit` defaults to 10 and must be between 1 and 50. The requested tag must already exist in the tags table. Paper results are fetched live and are not saved to the database.

## HTTPS-ready development server

To run the local server with a self-signed certificate, create key and certificate files:

```sh
openssl req -x509 -newkey rsa:4096 -nodes -keyout key.pem -out cert.pem -days 365
```

Set `FLASK_SSL_CERT=cert.pem` and `FLASK_SSL_KEY=key.pem` in `.env`, then run `python run.py`. HTTPS support here is for the demo; deploy production TLS behind a trusted reverse proxy or managed load balancer.

## Three-VM deployment with Task

The root `Taskfile.yml` offers two separate deployment targets. OrbStack is
managed with its `orbctl` CLI and GCP is managed with Terraform. OrbStack
machines are not Terraform resources, so these workflows do not share or mix
Terraform state.

### OrbStack

Install Task and OrbStack, then export demo-only credentials in your shell:

```sh
export DB_PASSWORD="$(openssl rand -hex 24)"
export SECRET_KEY="$(openssl rand -hex 32)"
task orb:up
```

`orb:up` creates/reuses `paper-db`, `paper-backend`, and `paper-frontend`
Ubuntu 24.04 VMs, then installs PostgreSQL, the Flask application, and Nginx
directly on their respective VMs. The backend runs as a `systemd` service.
Taskfile builds a wheel from the current checkout and installs it with pip on
the backend VM, so no container runtime or public Git repository is required
for OrbStack. Open
`http://paper-frontend.orb.local/`. The public web entrypoint is routed to the
backend at `paper-backend.orb.local`; PostgreSQL is at
`paper-db.orb.local`.

```sh
task orb:status
task orb:deploy  # sync source and reinstall/restart services on existing VMs
CONFIRM_DESTROY=yes task orb:down
```

The down task deletes only those three named VMs, including their local VM
data. PostgreSQL data is stored in the database VM's native PostgreSQL data
directory; it does not provision any GCP resources.

### GCP with Terraform

The Terraform configuration creates three Debian 12 Compute Engine VMs in the
default VPC. Only the Nginx frontend has a public IP; Cloud NAT gives the
private backend and database VMs outbound access for package downloads.
Firewall rules allow public HTTP to the frontend, frontend-to-backend traffic
on port 5000, and backend-to-PostgreSQL traffic on port 5432. Cloud NAT may
incur charges, so review current GCP pricing. Set credentials and a publicly
cloneable HTTPS repository URL before planning:

```sh
task gcp:init
task gcp:validate
export TF_VAR_project_id=YOUR_GCP_PROJECT
export TF_VAR_repo_url=https://your-host/your-user/paper-aggregator.git
export TF_VAR_db_password="$(openssl rand -hex 24)"
export TF_VAR_secret_key="$(openssl rand -hex 32)"
task gcp:plan
task gcp:apply
terraform -chdir=terraform output
task gcp:destroy
```

`terraform plan` is a preview and does not create resources. `gcp:apply` incurs
cloud charges; check current GCP pricing and free-tier eligibility first.
Credentials are passed as sensitive Terraform variables, but startup metadata
and Terraform state can contain deployment secrets. Protect the local state
and use Secret Manager plus remote state with access controls for real
deployments. The startup scripts install PostgreSQL, Python/Flask, and Nginx
directly on their VMs and register the backend with systemd. The startup
scripts are demo infrastructure, not a production hardening baseline. The
repo must be publicly cloneable over HTTPS unless repository authentication
is added.

The header in `terraform/main.tf` includes the requested local guidance:
validate/plan before deployment, use an eligible GCP e2-micro or a compatible
Vera-GCP emulator, and destroy the demo resources immediately afterward.

## How to add a new provider in 3 steps

1. Create a module such as `app/providers/semantic_scholar.py` with a class that implements `PaperProvider.fetch_latest(tag, limit)` and returns the unified paper fields.
2. Register one instance in `app/providers/__init__.py`, alongside `register(ArxivProvider())`.
3. Select it with `PAPER_PROVIDER=semantic_scholar` and add a focused provider test; the API route does not need to change.

## Video demo outline

1. Register a user with `POST /api/users`.
2. Log in using `POST /api/login`.
3. List the seeded categories with `GET /api/tags`.
4. Attach `cs.AI` to the new user with `POST /api/users/<id>/tags`.
5. Fetch papers through Swagger UI at `/api/papers`, using `tag=cs.AI` and a small limit.
6. Show `terraform plan` output from the `terraform/` directory without applying it.
