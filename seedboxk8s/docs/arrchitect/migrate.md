# Arrchitect

<https://github.com/kyleseneker/arrchitect>

## Migrating

- Exports include secrets
- Skipped Jellyfin (which used Arrchitect from the start)

```bash
kubectl apply -f seedboxk8s/docs/arrchitect/NetworkPolicy.arrchitect-export.yaml

arrcontainer_upstream=ghcr.io/kyleseneker/arrchitect-cli:0.11.1
export_dir="seedboxk8s/docs/arrchitect/exports-fixcreds"
mkdir -p "$export_dir"

# Read credentials
arrchitect_bazarr_key=$(kubectl exec -n tortuga bazarr-0 -c bazarr -- cat /config/config/config.yaml | yq -r '.auth.apikey')
arrchitect_lidarr_key=$(kubectl exec -n tortuga lidarr-0 -c lidarr -- cat /config/config.xml | yq -p=xml -r '.Config.ApiKey')
arrchitect_sonarr_key=$(kubectl exec -n tortuga sonarr-0 -c sonarr -- cat /config/config.xml | yq -p=xml -r '.Config.ApiKey')
arrchitect_radarr_key=$(kubectl exec -n tortuga radarr-0 -c radarr -- cat /config/config.xml | yq -p=xml -r '.Config.ApiKey')
arrchitect_sabnzbd_key=$(kubectl exec -n tortuga sabnzbd-0 -c sabnzbd -- awk -F ' *= *' '$1 == "api_key" { gsub(/[\r\"]/, "", $2); print $2; exit }' /config/sabnzbd.ini)
arrchitect_plex_token=$(kubectl exec -n tortuga plex-0 -c pms -- cat '/config/Library/Application Support/Plex Media Server/Preferences.xml' | yq -p=xml -r '.Preferences["+@PlexOnlineToken"]')
# Verify them with:
set | grep arrchitect_

arrchitect_export_kubectl() {
  local app="$1"
  local key="$2"
  local credflag port
  case "$app" in
    plex) credflag="--token"; port=32400;;
    *) credflag="--api-key"; port=80;;
  esac
  local url="http://$app.tortuga.svc.cluster.local:$port"
  # Wait on the same Pod IP for connectivity before starting the CLI.
  # This works around a delay in network-policy programming which prevents the policy from correctly allowing the export.
  local overrides=$(cat <<EOF
    { "spec": { "initContainers": [{
      "name": "wait-for-connectivity",
      "image": "busybox:1.38.0",
      "command": ["sh", "-c", "for i in 1 2 3 4 5 6 7 8 9 10; do nc -z -w 2 $app.tortuga.svc.cluster.local $port && exit 0; sleep 1; done; echo Connection check failed >&2; exit 1"]
    } ] } }
EOF
  )
  local pod="arrchitect-export-$app-$(date +%s)-$RANDOM"
  kubectl -n tortuga run "$pod" --labels=arrchitect-export=true --quiet --restart=Never --image="$arrcontainer_upstream" --overrides="$overrides" -- \
    export "$app" --url "$url" --namespace tortuga --name "$app" "$credflag" "$key" >&2 || return

  while :; do
    phase=$(kubectl -n tortuga get pod "$pod" -o jsonpath='{.status.phase}') || return
    case "$phase" in
      Succeeded|Failed) break;;
    esac
    sleep 1
  done
  kubectl -n tortuga logs "$pod" -c "$pod" || return
  # kubectl -n tortuga delete pod "$pod" --wait=false >&2
  [ "$phase" = Succeeded ]
}

# Credentials are briefly visible in Pod arguments. Exports default to observe mode.
arrchitect_export_kubectl bazarr "$arrchitect_bazarr_key" > $export_dir/bazarr.yaml
arrchitect_export_kubectl lidarr "$arrchitect_lidarr_key" > $export_dir/lidarr.yaml
arrchitect_export_kubectl sonarr "$arrchitect_sonarr_key" > $export_dir/sonarr.yaml
arrchitect_export_kubectl radarr "$arrchitect_radarr_key" > $export_dir/radarr.yaml
arrchitect_export_kubectl sabnzbd "$arrchitect_sabnzbd_key" > $export_dir/sabnzbd.yaml
arrchitect_export_kubectl plex "$arrchitect_plex_token" > $export_dir/plex.yaml

# Review stderr for masked credentials and check exports before applying.
kubectl delete -f seedboxk8s/docs/arrchitect/NetworkPolicy.arrchitect-export.yaml
unset arrchitect_bazarr_key arrchitect_lidarr_key arrchitect_sonarr_key arrchitect_radarr_key arrchitect_sabnzbd_key arrchitect_plex_token
```

Post-processing:

- The export commands can't get inter-app credentials, so you have to set them afterwards.
  - lidarr doesn't reveal these credentials; add them to Secret lidarr-credentials before applying: download-client-sabnzbd-api-key, download-client-transmission-password, indexer-hydra2-apikey
  - sonarr doesn't reveal these credentials; add them to Secret sonarr-credentials before applying: download-client-sabnzbd-api-key, download-client-transmission-password, indexer-hydra2-apikey, indexer-the-site-apikey
  - radarr doesn't reveal these credentials; add them to Secret radarr-credentials before applying: download-client-sabnzbd-api-key, download-client-transmission-password, indexer-hydra2-apikey, indexer-the-site-apikey
- Go through all the results and make sure there are no other secret references. Third party API keys DO come out in plain text, so you have to replace those with secret references.

## Running arrchitect-cli from my private fork

- Uses the `ghcr-all-dockerconfig` secret I added to the tortuga namespace
- Retrieves the arrchitect-cli image from my fork's container image registry using that secret
- Runs that forked image to do the exports

```bash
kubectl apply -f seedboxk8s/docs/arrchitect/NetworkPolicy.arrchitect-export.yaml

arrcontainer_fork=ghcr.io/mrledlabs/arrchitect-cli:sha-e27c4c4b685dd3faa48362fe3761284531d2f8b5
export_dir="seedboxk8s/docs/arrchitect/exports-fixcreds"
mkdir -p "$export_dir"

# Read credentials
arrchitect_bazarr_key=$(kubectl exec -n tortuga bazarr-0 -c bazarr -- cat /config/config/config.yaml | yq -r '.auth.apikey')
arrchitect_lidarr_key=$(kubectl exec -n tortuga lidarr-0 -c lidarr -- cat /config/config.xml | yq -p=xml -r '.Config.ApiKey')
arrchitect_sonarr_key=$(kubectl exec -n tortuga sonarr-0 -c sonarr -- cat /config/config.xml | yq -p=xml -r '.Config.ApiKey')
arrchitect_radarr_key=$(kubectl exec -n tortuga radarr-0 -c radarr -- cat /config/config.xml | yq -p=xml -r '.Config.ApiKey')
arrchitect_sabnzbd_key=$(kubectl exec -n tortuga sabnzbd-0 -c sabnzbd -- awk -F ' *= *' '$1 == "api_key" { gsub(/[\r\"]/, "", $2); print $2; exit }' /config/sabnzbd.ini)
arrchitect_plex_token=$(kubectl exec -n tortuga plex-0 -c pms -- cat '/config/Library/Application Support/Plex Media Server/Preferences.xml' | yq -p=xml -r '.Preferences["+@PlexOnlineToken"]')
# Verify them with:
set | grep arrchitect_

arrchitect_export_kubectl_fork() {
  local app="$1"
  local key="$2"
  local credflag port
  case "$app" in
    plex) credflag="--token"; port=32400;;
    *) credflag="--api-key"; port=80;;
  esac
  local url="http://$app.tortuga.svc.cluster.local:$port"
  # Wait on the same Pod IP for connectivity before starting the CLI.
  # This works around a delay in network-policy programming which prevents the policy from correctly allowing the export.
  local overrides=$(cat <<EOF
    { "spec": {
      "initContainers": [{
        "name": "wait-for-connectivity",
        "image": "busybox:1.38.0",
        "command": ["sh", "-c", "for i in 1 2 3 4 5 6 7 8 9 10; do nc -z -w 2 $app.tortuga.svc.cluster.local $port && exit 0; sleep 1; done; echo Connection check failed >&2; exit 1"]
      }],
       "imagePullSecrets": [{"name": "ghcr-all-dockerconfig"}]
    } }
EOF
  )
  local pod="arrchitect-export-$app-$(date +%s)-$RANDOM"
  kubectl -n tortuga run "$pod" --labels=arrchitect-export=true --quiet --restart=Never --image="$arrcontainer_fork" --overrides="$overrides" -- \
    export "$app" --url "$url" --namespace tortuga --name "$app" "$credflag" "$key" >&2 || return

  while :; do
    phase=$(kubectl -n tortuga get pod "$pod" -o jsonpath='{.status.phase}') || return
    case "$phase" in
      Succeeded|Failed) break;;
    esac
    sleep 1
  done
  kubectl -n tortuga logs "$pod" -c "$pod" || return
  # kubectl -n tortuga delete pod "$pod" --wait=false >&2
  [ "$phase" = Succeeded ]
}

# Credentials are briefly visible in Pod arguments. Exports default to observe mode.
arrchitect_export_kubectl_fork bazarr "$arrchitect_bazarr_key" > $export_dir/bazarr.yaml
arrchitect_export_kubectl_fork lidarr "$arrchitect_lidarr_key" > $export_dir/lidarr.yaml
arrchitect_export_kubectl_fork sonarr "$arrchitect_sonarr_key" > $export_dir/sonarr.yaml
arrchitect_export_kubectl_fork radarr "$arrchitect_radarr_key" > $export_dir/radarr.yaml
arrchitect_export_kubectl_fork sabnzbd "$arrchitect_sabnzbd_key" > $export_dir/sabnzbd.yaml
arrchitect_export_kubectl_fork plex "$arrchitect_plex_token" > $export_dir/plex.yaml

# Review stderr for masked credentials and check exports before applying.
kubectl delete -f seedboxk8s/docs/arrchitect/NetworkPolicy.arrchitect-export.yaml
unset arrchitect_bazarr_key arrchitect_lidarr_key arrchitect_sonarr_key arrchitect_radarr_key arrchitect_sabnzbd_key arrchitect_plex_token
```
