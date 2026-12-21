#!/bin/sh
set -eu

# Apply the OpenSearch security configuration (internal_users, roles, roles_mapping, etc.)
# to a running cluster using securityadmin.sh.
#
# The security-config-reconciler sidecar normally applies changes automatically.
# This script is a manual recovery/debugging path; wait for the mounted Secret
# to update after Flux syncs before invoking it.

echo "Applying security config via securityadmin.sh..."
kubectl exec -n opensearch opensearch-cluster-master-0 -- \
  /usr/share/opensearch/plugins/opensearch-security/tools/securityadmin.sh \
  -cacert /usr/share/opensearch/config/admin-tls/ca.crt \
  -cert /usr/share/opensearch/config/admin-tls/tls.crt \
  -key /usr/share/opensearch/config/admin-tls/tls.key \
  -cd /usr/share/opensearch/config/opensearch-security/ \
  -nhnv -icl

echo "Restarting OpenSearch Dashboards to pick up new opensearch_dashboards.yml..."
kubectl rollout restart deployment/opensearch-dashboards -n opensearch
echo "Dashboards restarted (startup takes several minutes, check with: kubectl rollout status deployment/opensearch-dashboards -n opensearch)"
