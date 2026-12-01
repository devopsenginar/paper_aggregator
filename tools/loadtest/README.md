# Locust and HPA demonstration

From the repository root, run:

```powershell
kubectl apply -k ./tools/loadtest
kubectl -n paper-aggregator-loadtest rollout status deployment/locust
kubectl -n paper-aggregator-loadtest port-forward deployment/locust 8089:8089
```

Open http://localhost:8089. Use the current Ingress IP as the host
(`kubectl -n paper-aggregator get ingress paper-aggregator`), initially
`http://8.232.193.135`. Start with 100 users and a spawn rate of 10 users/second.
Increase to 300, then 500 users if CPU stays below the HPA target. Hold each
level for 2–3 minutes. The script repeatedly renders the homepage; it does not
create data or call external paper providers. This is an aggressive CPU scaling
demonstration, not a realistic user journey.

In a second terminal, watch the HPA's current CPU, target, and replica count:

```powershell
kubectl -n paper-aggregator get hpa paper-aggregator --watch
```

In a third terminal, watch pods start:

```powershell
kubectl -n paper-aggregator get pods -l app.kubernetes.io/name=paper-aggregator --watch
```

For a CPU snapshot, run `kubectl -n paper-aggregator top pods`.
The HPA targets 70% of the 100m CPU request, approximately 70m per app pod.
Sustained average CPU above the target can increase replicas from 3 up to 5.
More users do not guarantee scaling: latency, the generator's capacity, and
other bottlenecks can limit CPU demand. Watch Locust's failures and latency too.

Click **Stop** in Locust to end the load. Scale-down generally waits about five
minutes, and the HPA will keep at least 3 app pods. Delete the load generator
after the experiment (this leaves the app and its HPA in place):

```powershell
kubectl delete -k ./tools/loadtest
```
