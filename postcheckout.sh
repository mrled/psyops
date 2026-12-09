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

# Create a sandbox kubeconfig using the claudebox service account.
SERVER=$(kubectl config view --minify -o 'jsonpath={.clusters[0].cluster.server}')
CA_DATA=$(kubectl --namespace kube-access get secret claudebox-token -o 'jsonpath={.data.ca\.crt}')
TOKEN=$(kubectl --namespace kube-access get secret claudebox-token -o 'go-template={{index .data "token" | base64decode}}')
cat > .claudebox/kubeconfig <<EOF
apiVersion: v1
kind: Config
current-context: claudebox@seedboxk8s
clusters:
- name: seedboxk8s
  cluster:
    server: "$SERVER"
    certificate-authority-data: "$CA_DATA"
contexts:
- name: claudebox@seedboxk8s
  context:
    cluster: seedboxk8s
    user: claudebox
    namespace: default
users:
- name: claudebox
  user:
    token: "$TOKEN"
EOF
chmod 600 .claudebox/kubeconfig
unset TOKEN

# Allow reading from GHCR OCI repositories
kubectl --namespace flux-system get secret ghcr-all-dockerconfig -o 'go-template={{index .data ".dockerconfigjson" | base64decode}}' > .claudebox/ghcr.dockerconfig.json
