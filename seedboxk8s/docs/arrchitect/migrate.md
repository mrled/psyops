# Arrchitect

<https://github.com/kyleseneker/arrchitect>

## Migrating

- Exports include secrets
- Skipped Jellyfin (which used Arrchitect from the start)
- upstream: runs against upstream
- fork:
  - Authenticating to the private docker registry on ghcr uses the `ghcr-all-dockerconfig` secret I added to the tortuga namespace
  - Retrieves the arrchitect-cli image from my fork's container image registry using that secret
  - Runs that forked image to do the exports
- Secrets detection isn't perfect, so you need some post-processing
  - Redact cluster FQDN
  - Look for third party API keys and other sensitive info
- Encrypt secrets manifest with SOPS

```sh
# Run with the latest upstream
./arrchitect-export-k8s.sh ghcr.io/kyleseneker/arrchitect-cli:latest ./exports-upstream

# Run with a version from my fork
./arrchitect-export-k8s.sh ghcr.io/mrledlabs/arrchitect-cli:sha-e27c4c4b685dd3faa48362fe3761284531d2f8b5 ./exports-fork
```
