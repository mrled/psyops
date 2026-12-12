#!/bin/sh

set -eu

script_dir=$(CDPATH= cd -P "$(dirname "$0")" && pwd)

arrchitect_export_exec() (
  set -eu
  port=80
  unset ARRCHITECT_API_KEY ARRCHITECT_TOKEN
  case "$1" in
      bazarr)
        ARRCHITECT_API_KEY=$(kubectl exec -n tortuga bazarr-0 -c bazarr -- cat /config/config/config.yaml | yq -r '.auth.apikey')
        ;;
      lidarr|sonarr|radarr)
        ARRCHITECT_API_KEY=$(kubectl exec -n tortuga "$1-0" -c "$1" -- cat /config/config.xml | yq -p=xml -r '.Config.ApiKey')
        ;;
      sabnzbd)
        ARRCHITECT_API_KEY=$(kubectl exec -n tortuga sabnzbd-0 -c sabnzbd -- awk -F ' *= *' '$1 == "api_key" { gsub(/[\r\"]/, "", $2); print $2; exit }' /config/sabnzbd.ini)
        ;;
      plex)
        port=32400
        ARRCHITECT_TOKEN=$(kubectl exec -n tortuga plex-0 -c pms -- cat '/config/Library/Application Support/Plex Media Server/Preferences.xml' | yq -p=xml -r '.Preferences["+@PlexOnlineToken"]')
        ;;
      *) echo "Unknown argument: $1" >&2; return 2;;
  esac
  app="$1"
  printf '%s\n%s\n' "${ARRCHITECT_API_KEY-}" "${ARRCHITECT_TOKEN-}" | kubectl -n tortuga exec -i arrchitect-export-exec -c arrchitect -- /tools/busybox sh -ec '
    IFS= read -r ARRCHITECT_API_KEY
    IFS= read -r ARRCHITECT_TOKEN
    export ARRCHITECT_API_KEY ARRCHITECT_TOKEN
    for i in 1 2 3 4 5 6 7 8 9 10; do
      if /tools/busybox nc -z -w 2 "$1.tortuga.svc.cluster.local" "$2"; then
        exec /manager export "$1" --url "http://$1.tortuga.svc.cluster.local:$2" --namespace tortuga --name "$1"
        continue
      fi
      /tools/busybox sleep 1
    done
    echo "Connection check failed" >&2
    exit 1
  ' sh "$app" "$port"
  echo "Export of $1 complete" >&2
)

image="${1:?Missing image}"
output_dir="${2:?Missing output directory}"
umask 077
mkdir -p "$output_dir"
image="$image" yq '(select(.kind == "Pod").spec.containers[] | select(.name == "arrchitect").image) = strenv(image)' "$script_dir/arrchitect-export.yaml" > "$output_dir/arrchitect-export.yaml"
kubectl -n tortuga delete pod arrchitect-export-exec --ignore-not-found
echo "Pod deletion complete (or not required)" >&2
kubectl apply -f "$output_dir/arrchitect-export.yaml"
echo "Applied export manifest" >&2
kubectl -n tortuga wait --for=condition=Ready pod/arrchitect-export-exec --timeout=120s
echo "Export pod is ready" >&2
# YAML goes to stdout; CLI warnings and kubectl diagnostics go to stderr.
for app in bazarr lidarr sonarr radarr sabnzbd plex; do
  echo "Exporting app $app..." >&2
  arrchitect_export_exec "$app" > "$output_dir/$app.yaml"
  echo "Exporting app $app complete" >&2
done
kubectl delete -f "$output_dir/arrchitect-export.yaml"
echo "Deleted export manifest" >&2
