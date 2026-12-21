# Backups

Tracks backup health, including kvrb and its dependency jobs.

Dependency jobs:

- BookOrbit dump

Notes:

- Failure counts describe retained Jobs, not complete run history.
- KVRB deletes per-PVC Jobs; durable per-PVC reporting needs instrumentation.
- Dump-job success is a proxy for freshness, not a file check or restore test.
