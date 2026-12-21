# Storage

Shows filesystem capacity/runway, disk I/O, and Kubernetes volume allocation/usage
using node-exporter, kube-state-metrics, and kubelet volume statistics.

- CSI volume-usage reporting must be supported; missing data is not zero usage.
- Full per-node LVM physical-volume/VG/LV inventory needs additional telemetry;
  verify TopoLVM coverage first. Mirrored logical capacity differs from raw usage.
- Exporter instances are not Kubernetes node names; PVC consumers do not establish
  storage ownership. Do not sum shared NFS capacity across nodes.
