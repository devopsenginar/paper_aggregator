# `terraform/` Specification

## Purpose and target

Terraform provisions the three-VM GCP deployment. OrbStack is a separate
local workflow managed by `orbctl` through the root Taskfile and is not
represented by Terraform resources or Terraform state.

## Resources

- Three Debian 12 Compute Engine VMs named `paper-db`, `paper-backend`, and
  `paper-frontend`, defaulting to `e2-micro`.
- Only the frontend VM receives a public external IP.
- Cloud Router/NAT provides outbound setup access to VMs without public IPs.
- Firewall rules allow public HTTP to the frontend, frontend-to-backend TCP
  port 5000, and backend-to-database TCP port 5432.
- Startup templates install PostgreSQL, the pip package from the configured
  repository checkout, and Nginx directly on their respective VMs.

## Inputs and outputs

Inputs include required `project_id`, HTTPS `repo_url`, sensitive
`db_password`, and sensitive `secret_key`; `region`, `zone`, `machine_type`,
and `paper_provider` have defaults. Secret inputs are marked sensitive but
still may appear in Terraform state and instance startup metadata. Protect
both state and access to the GCP project.

Outputs include the frontend URL/external IP and private IPs for backend and
database VMs.

## Safe workflow

Use the root Taskfile's `gcp:init`, `gcp:validate`, and `gcp:plan` tasks before
`gcp:apply`. Applying provisions billable infrastructure; inspect current
pricing and permissions first. `gcp:destroy` removes resources tracked in
that Terraform state. Do not share state files or secrets on GitHub.

The startup scripts are demo infrastructure, not a production baseline. A
production design should add managed secrets, hardened ingress/TLS,
monitoring, backups, least-privilege service identities, patch policy, and
remote state protection.
