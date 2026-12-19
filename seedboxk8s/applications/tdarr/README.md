# Tdarr

Single pod with an internal Intel GPU worker, deployed through Flux.
Open `https://tdarr.${productionClusterFqdn}` using the existing Authelia login.
Tdarr authentication is disabled; authenticated proxy users have full access.

## Setup

Workers start paused, with no libraries or conversion flows installed.
Configure and test a flow on independent copies before processing real media,
then set `startPaused=false` in `StatefulSet.yaml`.
Environment settings override saved UI settings on restart.
Start with one GPU transcode worker; it shares the GPU with Plex/Jellyfin.

- Convert: `/media/Movies` only.
- Preserve unchanged: `/media/ArchivalCopies/Movies/`.
  Move selected movies there through Radarr's movie editor.
  Both roots are declared in Radarr and the Plex/Jellyfin movie libraries;
  this does not automatically retain a second copy of converted movies.
- Suggested compatibility profile: H.264 8-bit, at most 1080p without upscaling,
  AAC stereo, MP4 with faststart. Skip compliant files.
  Exclude HDR until tone mapping is tested; verify subtitle handling.

Never rewrite hardlinked media in place: replacement must leave seeded originals
unchanged. Cancel queued jobs before moving a movie into the archive.
Config backups do not protect media; verify media recovery before bulk processing.

## Storage and access

- `/media`: shared read-write media PVC.
- `/app/server`, `/app/configs`: backed-up 15Gi config PVC.
- `/temp`: disposable 100Gi SSD PVC; logs are ephemeral.
- Service port **80** forwards to container port **8265**.
  NetworkPolicy allows only Tailscale Traefik pods on that container port.
  Tdarr is excluded from the broader namespace Traefik allowance.
  Port 8266 is not exposed; egress remains unrestricted.

After deployment, check Authelia redirects, direct Service/pod access denial,
internal-worker connection, and GPU encoding. TCP probes check the UI only.
NetworkPolicy is not a boundary against node or Kubernetes administrators.
Nonroot image startup requires supplemental group `0` and writable executable `/run`.

[Upstream documentation](https://docs.tdarr.io/)
