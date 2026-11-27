# Kubernetes deployment manifests

`deploy/kubernetes/` contains the Kubernetes counterpart of the existing
multi-service Compose stack. It is prepared for later deployment; creating the
files did not apply any cluster resources or modify Docker services.

Kustomize centralizes the application image repository and tag placeholders.
The base includes the namespace, ConfigMaps, Deployments, ClusterIP/headless
Services, PostgreSQL/Redis StatefulSets with PVCs, bootstrap Job, API disruption
budget and ingress NetworkPolicies. Local Secret copies are ignored; the Secret
template and optional Ingress/API HPA are deliberately excluded from the build.

API and worker replicas are independent. Notification sender and scheduler stay
at one replica with Recreate updates. PostgreSQL and Redis are also singletons;
their StatefulSets do not implement replication. All application/init containers
use the same existing runtime image. The gateway uses unprivileged Nginx and
Kubernetes Service discovery, with no Docker-specific resolver.

App init containers require the database bootstrap marker. The bootstrap Job
waits only for PostgreSQL/Redis. Fresh installs create an empty dataset; existing
Docker PostgreSQL data must be restored before applying the Job/app workloads.
See `deploy/kubernetes/README.md` for the exact sequence, cluster prerequisites,
image placeholders, secrets, exposure and upgrade behavior.
