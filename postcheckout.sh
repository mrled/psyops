#!/bin/sh
set -eu

usage() {
  cat <<EOF
$0: Post-checkout script for psyops; retrieve secrets etc.
EOF
}

while test $# -gt 0; do
  case "$1" in
    -h | --help ) usage; exit 0;;
    *) printf "Invalid argument: $1\n\n"; usage; exit 1;;
  esac
done

cd "$(dirname "$0")"
umask 077
chmod 700 .claudebox

# Allow reading from GHCR OCI repositories
kubectl --namespace flux-system get secret ghcr-all-dockerconfig -o 'go-template={{index .data ".dockerconfigjson" | base64decode}}' > .claudebox/ghcr.dockerconfig.json
