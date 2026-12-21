# Updates and runtime

Shows Renovate CronJob health, container/pod ages, restarts, and image inventory
using kube-state-metrics.

- Runtime age is not patch freshness; backups can recreate containers.
- Failure counts describe retained Jobs, not complete run history.
- Update backlog, image release age, and deployed-versus-Git drift need external
  metadata; Renovate's GitHub Dependency Dashboard already tracks pending updates.
