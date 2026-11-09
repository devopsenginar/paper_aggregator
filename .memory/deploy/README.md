# `deploy/` Specification

## Purpose

`deploy/` contains the service configuration used for direct-on-VM deployment.
The deployment uses no container runtime on the three application VMs.

## Files

- `orbstack-cloud-init.yaml`: performs basic Ubuntu package refresh and installs
  certificate/transfer utilities when named OrbStack VMs are created.
- `paper-aggregator.service`: systemd unit for the Flask package on the backend
  VM. It runs the package's `init-db` command before starting Gunicorn.
- `nginx.conf.template`: Nginx reverse proxy configuration. Taskfile replaces
  `BACKEND_HOST` with the backend VM's private IPv4 address.

## VM roles and paths

- `paper-db`: native PostgreSQL service and database files on the VM.
- `paper-backend`: Python virtual environment under
  `/opt/paper-aggregator/.venv`, installed package, and systemd service.
- `paper-frontend`: native Nginx service listening on port 80 and proxying
  requests to backend port 5000.

The backend reads `DATABASE_URL`, `SECRET_KEY`, `PAPER_PROVIDER`,
`SESSION_COOKIE_SECURE`, and `PORT` from `/etc/paper-aggregator.env`. Do not
copy this environment file or its values into public documentation.

## Operational behavior

Taskfile creates or reuses only the explicitly named OrbStack machines,
waits for cloud-init, installs and starts services, and checks health.
`task orb:status` reports VM and systemd state. `task orb:deploy` redeploys
without deleting the VMs. `task orb:down` requires
`CONFIRM_DESTROY=yes` and deletes only the three named VMs, including their
local database data.

The Taskfile currently builds a version-specific wheel filename. When the
project version changes in `pyproject.toml`, update the wheel filename used by
the deployment task or make artifact selection version-independent.
