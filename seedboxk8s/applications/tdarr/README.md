# Tdarr

Single pod with an internal Intel GPU worker, configured by Arrchitect's
[`Tdarr` resource](Tdarr.yaml). Open `https://tdarr.${productionClusterFqdn}`
using Authelia; Tdarr's own authentication is disabled.

The flow graph lives in [`flows/ios-web/flow.yaml`](flows/ios-web/flow.yaml),
with custom functions in the adjacent `.js` scripts.
Kustomize assembles the graph and scripts into the rendered `Tdarr` resource.

## Processing policy

- `/media/Movies`: compatibility conversions; library processing starts disabled.
- `/media/ArchivalCopies/Movies/`: excluded. Move selected movies there through
  Radarr; both roots are declared in the Plex/Jellyfin movie libraries.
  This does not automatically retain originals of converted movies.
- SDR H.264 8-bit, at most 1080p without upscaling, MP4 faststart.
  Copy compliant video; otherwise use Intel QSV at ICQ 23.
  Retain all audio tracks, copying AAC-LC stereo or converting to it at 192 kbps.
- Skip HDR/Dolby Vision. Unsupported subtitles (anything except MP4 `mov_text`),
  attachments, interlacing, anamorphic video and other unsupported inputs fail
  for manual handling rather than silently losing streams.
- Validate output streams/duration and decode all video/audio before staging.
  **Automatic acceptance is disabled; review each output before replacement.**
  Do not enable auto-accept: it bypasses Tdarr's Require Review step.

## First run

1. Put independent test copies, not hardlinks, in `/media/TdarrTestMovies/`.
   Temporarily set the managed library's `folder` to that path and
   `processLibrary: true` in `Tdarr.yaml`.
2. Set `startPaused=false` in `StatefulSet.yaml`, reconcile, and manually scan
   the library in Tdarr. Verify QSV encoding, playback and the review gate.
3. Review outputs in staging. Replacement stages a new inode on the media
   filesystem, verifies the captured original, and refuses destination collisions.
   Pause concurrent moves/upgrades; inspect job logs for recovery directories
   after interrupted or failed replacements. Check torrent hardlinks remain intact.
4. Restore `folder: /media/Movies` only after testing. Enable watching or scheduled
   scans in the resource if wanted; they start disabled. Cancel queued jobs before
   moving a movie into the archive. Verify media recovery before bulk processing.

Arrchitect owns libraries, flows, worker counts and server settings;
edit the resource rather than making conflicting UI changes.
Pause-on-start remains an environment setting. The worker shares the GPU with
Plex/Jellyfin. Config backups do not protect media.

## Storage and access

- `/media`: shared read-write media PVC.
- `/app/server`, `/app/configs`: backed-up 15Gi config PVC.
- `/temp`: disposable 100Gi SSD PVC; logs are ephemeral.
- UI Service port **80** forwards to **8265**, allowed only from Tailscale Traefik.
- API port **8266** is allowed only from the Arrchitect controller.
  Its required Secret reference contains an empty value, not a real credential.
  Tdarr is excluded from the broad namespace Traefik allowance; egress is unchanged.

Verify proxy redirects, direct-access denial, worker connection and encoding
on deployment. TCP probes check the UI only. NetworkPolicy does not constrain
node/Kubernetes administrators. Nonroot startup needs group `0` and executable `/run`.
