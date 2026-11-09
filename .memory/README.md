# Project Specifications

This folder documents the Research Paper Aggregator by source folder and
deployment responsibility. It is intended to help contributors understand
the project before changing or sharing it.

Current runtime changes: [search.md](search.md) supersedes legacy runtime/default deployment descriptions below.

## Specification map

| Area | Specification |
|---|---|
| Project purpose, structure, and shared conventions | [project.md](project.md) |
| Flask application factory, models, schemas, configuration, and web UI | [app/README.md](app/README.md) |
| REST resources and authentication behavior | [app/routes.md](app/routes.md) |
| External paper provider plugin contract | [app/providers.md](app/providers.md) |
| OrbStack and native VM service deployment | [deploy/README.md](deploy/README.md) |
| GCP infrastructure | [terraform/README.md](terraform/README.md) |
| Automated checks and test conventions | [tests/README.md](tests/README.md) |
| Root-level build, packaging, and local development files | [root-files.md](root-files.md) |

These documents describe the implementation and intended interfaces, not a
promise that every deployment is production-hardened. Keep secrets in local
environment configuration or an approved secret store. Do not commit `.env`,
Terraform state, credentials, private VM addresses, or generated local data.
