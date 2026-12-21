# 🔮 Backup orchestration

Tracks KVRB and its prerequisites, including BookOrbit's database dump.
A successful backup can contain a stale dump; neither Job success proves recoverability.

- Failure counts are retained Job inventory, not new failures per interval.
- Log links require the correct OpenSearch tenant's default data view to cover
  `k8s-logs-*`. They use run timestamps; absent completion falls back to query time.
  Routes/fields are source-checked, but live navigation is unverified.
  Headlamp can only open objects that still exist.
- KVRB deletes per-PVC Jobs. Durable reporting needs idempotent run/PVC records
  outside those Jobs, separate snapshot/prune/restoration outcomes, an expected-PVC
  inventory, and a persistent metrics endpoint. Exact history needs durable events,
  not just Prometheus scrapes.
- Wasabi access, restic locks/repository health, dump-file freshness,
  volume release, and workload/Flux restoration need additional instrumentation.
