# Kubernetes stack

These manifests use the existing application image and preserve the Compose
service boundaries. They do not change or deploy the running Docker stack.

| Component | Resource | Replicas |
| --- | --- | ---: |
| Gateway | Deployment + ClusterIP Service | 1 |
| API/UI/accounts | Deployment + ClusterIP Service | 2 |
| Search workers | Deployment | 2 |
| Notification sender | Deployment + ClusterIP Service | 1 |
| Scheduler | Deployment | 1 |
| PostgreSQL | StatefulSet + headless Service + 10 GiB PVC | 1 |
| Redis | StatefulSet + headless Service + 2 GiB PVC | 1 |
| Database bootstrap | Job | once |

The namespace is `paper-aggregator`. Each application pod waits for PostgreSQL,
Redis and the bootstrap marker before starting. The Job waits only for the
databases, then runs the existing `python -m app.manage` initializer. This avoids
a startup dependency cycle. The bootstrap Job creates a fresh database when no
data is restored; it does not mount the local `instance/` directory.

## Fill in these values

1. In [kustomization.yaml](kustomization.yaml), replace the application image's
   `newName` and `newTag` with your Docker Hub repository and immutable tag.
   Kustomize replaces the image in all application, Job and init containers.
   The image must be built from the Dockerfile's `runtime` target and include
   the existing production/distributed dependencies. All Python roles share
   this image; separate repositories for each role are unnecessary.
2. Copy [secret.example.yaml](secret.example.yaml) to `secret.local.yaml` and
   replace every `REPLACE_WITH_...` value. Use the **same password** in
   `POSTGRES_PASSWORD`, `DATABASE_URL`, and `SEARCH_DATABASE_URL`. A random hex
   password avoids URL escaping issues. Use separate random values for the
   session and scheduler secrets. Provider/email API keys can remain empty
   until configured. `secret.local.yaml` is ignored by Git; the example is
   excluded from the Kustomize build.
3. Edit [configmap.yaml](configmap.yaml) for your public URL, provider contact
   and optional email settings. The default URL is `http://localhost:5101`,
   matching the port-forward below. Email remains disabled by default.
4. In [postgres.yaml](postgres.yaml) and [redis.yaml](redis.yaml), set
   `volumeClaimTemplates[].spec.storageClassName` if your cluster has no
   suitable default StorageClass. Adjust storage sizes and resource requests
   to your cluster. PostgreSQL stores data in a `pgdata` subdirectory to avoid
   filesystem metadata on freshly provisioned volumes.

The gateway uses the public `nginxinc/nginx-unprivileged:1.28-alpine` image and
port 8080 inside its pod. Its config uses the Kubernetes `api` Service rather
than Docker's `127.0.0.11` resolver. PostgreSQL and Redis use the same major
versions as Compose. You can change their image references independently.

## Apply a fresh installation

Prerequisites: a Kubernetes cluster, `kubectl` with Kustomize support, a default
StorageClass or provisioned volumes, and permission to create the namespace.
The ingress policies require a CNI that implements NetworkPolicy; egress remains
available for DNS, paper providers and Resend.

Check the **kubectl context** before applying. Docker CLI contexts and kubectl
contexts are separate; enabling Docker Desktop does not itself select a
Kubernetes cluster.

From the repository root, after filling in the values above:

```sh
kubectl config current-context
kubectl apply -f deploy/kubernetes/namespace.yaml
kubectl apply -f deploy/kubernetes/secret.local.yaml

# Review the rendered resources before applying; this excludes secret files.
kubectl kustomize deploy/kubernetes
kubectl apply -k deploy/kubernetes

kubectl -n paper-aggregator wait --for=condition=complete job/migrate --timeout=1800s
kubectl -n paper-aggregator rollout status deployment/api --timeout=600s
kubectl -n paper-aggregator rollout status deployment/search-worker --timeout=600s
kubectl -n paper-aggregator rollout status deployment/notifications --timeout=600s
kubectl -n paper-aggregator rollout status deployment/scheduler --timeout=600s
kubectl -n paper-aggregator rollout status deployment/gateway --timeout=600s
kubectl -n paper-aggregator get pods,services,pvc

# Uses a different port from the existing Docker deployment.
kubectl -n paper-aggregator port-forward service/gateway 5101:80
```

Open http://localhost:5101. Do not use `kubectl apply -f deploy/kubernetes/`
recursively: the directory also contains the unfilled Secret example and
resources intended to be optional. Use `-k` for the complete base stack.

For a private Docker Hub repository, create an image-pull Secret in the same
namespace before applying the workloads. Configure `imagePullSecrets` on the
namespace's default ServiceAccount, or explicitly on **all** application pods,
including the migration Job. The manifests disable mounting Kubernetes API
tokens; image-pull credentials still work through the ServiceAccount.

## Bring the current Docker database instead

Kubernetes PVCs are separate from Docker volumes. Follow this path **instead of
the fresh-install apply** if existing accounts, subscriptions and delivery
history must carry over. Run it against an empty destination database.

1. Create the namespace and configured Secret as above.
2. Start only the data services; do not start the bootstrap Job or app pods yet:

   ```sh
   kubectl apply -f deploy/kubernetes/configmap.yaml \
     -f deploy/kubernetes/postgres.yaml -f deploy/kubernetes/redis.yaml
   kubectl -n paper-aggregator rollout status statefulset/postgres --timeout=600s
   kubectl -n paper-aggregator rollout status statefulset/redis --timeout=600s
   ```

3. For the final cutover, pause writes to the Docker deployment and allow search
   workers to finish. Confirm its search queue is empty. Select the actual
   source engine explicitly; the deployment in Docker Desktop uses
   `--context desktop-linux`. Take a PostgreSQL dump into ignored `backups/`:

   ```sh
   mkdir -p backups
   umask 077
   docker --context desktop-linux compose --env-file .env.docker exec -T postgres \
     pg_dump -U aggregator paper_aggregator > backups/kubernetes-cutover.sql
   kubectl -n paper-aggregator exec -i postgres-0 -- \
     psql -U aggregator -d paper_aggregator -v ON_ERROR_STOP=1 \
     < backups/kubernetes-cutover.sql
   ```

4. Apply the complete stack with `kubectl apply -k deploy/kubernetes`, then wait
   and verify as above. The restored bootstrap marker makes the initializer
   preserve the current data. If retaining browser sessions is important, use
   the existing session `SECRET_KEY` in the Kubernetes Secret. Keep email
   disabled while verifying the cutover, and keep only one deployment sending
   scheduled email once enabled.

This transfers PostgreSQL data, including quotas and the delivery ledger. It
does not transfer in-flight RQ jobs or Redis coordination keys; drain the source
queue first. No Docker service is stopped or migrated by applying these YAMLs.

## Scaling and optional exposure

```sh
kubectl -n paper-aggregator scale deployment/api --replicas=3
kubectl -n paper-aggregator scale deployment/search-worker --replicas=3
```

API replicas share cookies and PostgreSQL snapshots; workers coordinate queues,
provider pacing and cooldowns through Redis. Adding replicas does not increase
upstream API quotas. Resource requests/limits are starting values, not a capacity
benchmark. API pods have a disruption budget allowing at least one to remain
available during voluntary disruptions. Worker termination allows 150 seconds
for its 120-second job timeout and cleanup.

Keep `notifications`, `scheduler`, `postgres`, and `redis` at **one replica**.
The sender and scheduler use `Recreate` deployment updates to avoid overlapping
processes. PostgreSQL/Redis are persistent single instances, not database
clusters; raising their replica fields would not add replication. API and
worker spreading is a soft preference, so single-node development clusters
remain usable.

Optional API CPU autoscaling, after installing metrics-server:

```sh
kubectl apply -f deploy/kubernetes/optional/api-hpa.yaml
```

The HPA scales API pods from 2 to 6. Do not manually manage API replica counts
while it is enabled. Search workers stay manually scaled because CPU usage is
not a reliable measure of provider-bound queue demand. Neither optional file is
included in the base Kustomization.

For a public endpoint, edit [optional/ingress.yaml](optional/ingress.yaml) with
your installed ingress class, hostname and TLS Secret, then apply it separately.
The controller's upstream read timeout should be at least 300 seconds for
initial digest requests; configure this using your controller's supported
annotations or settings. Set `PUBLIC_BASE_URL` to the resulting HTTPS URL and
`SESSION_COOKIE_SECURE` to `"true"` in the ConfigMap, then restart the affected
application deployments. `/internal/` remains blocked at the gateway.

## Updates and troubleshooting

- Change the image tag in `kustomization.yaml` for updates. A Job's pod template
  is immutable, so delete the completed `migrate` Job before reapplying a changed
  image: `kubectl -n paper-aggregator delete job migrate --ignore-not-found`.
  The Job is an idempotent initializer, not a versioned schema migration tool.
- ConfigMap/Secret environment changes require pod restarts. The mounted Nginx
  config uses `subPath`, so restart `deployment/gateway` after editing it.
- `Pending` database pods usually require checking PVCs and the StorageClass.
  Pods in `Init` are waiting for dependencies or the bootstrap marker; inspect
  the `migrate` Job logs and the init-container logs.
- Keep the PostgreSQL PVC and backups when replacing workloads. The StatefulSet
  PVCs are retained by default when the StatefulSet is deleted. Deleting the
  namespace also deletes its PVCs; deleting storage is not a routine redeploy.

```sh
kubectl -n paper-aggregator logs job/migrate
kubectl -n paper-aggregator logs deployment/api -c wait-for-schema
kubectl -n paper-aggregator logs deployment/search-worker -c search-worker
kubectl -n paper-aggregator describe pod <pod-name>
```

References: [Kustomize image replacement](https://kubernetes.io/docs/tasks/manage-kubernetes-objects/kustomization/),
[init containers](https://kubernetes.io/docs/concepts/workloads/pods/init-containers/),
[Deployment strategies](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/),
[HPA requirements](https://kubernetes.io/docs/concepts/workloads/autoscaling/horizontal-pod-autoscale/),
[persistent volumes](https://kubernetes.io/docs/concepts/storage/persistent-volumes/),
[unprivileged Nginx image](https://github.com/nginx/docker-nginx-unprivileged).
