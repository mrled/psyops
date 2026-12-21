# 🔮 Storage

Shows `seedbox/media` and Topo PVCs on `seedbox` (slow mirror)
and `cl_tagasaw` (fast single); boot VG `tagasaw-vg` is excluded.

- LV I/O needs node-exporter diskstats and populated host udev data for
  `node_disk_device_mapper_info`; root LV layers avoid counting mirror legs twice.
  Topo LVs are matched to PV CSI handles, not guessed from `dm-N` names.
- PVC usage requires CSI/kubelet volume stats. Missing telemetry is unknown,
  not zero; live Prometheus series remain unverified.
- VG capacity/free/health still need verified TopoLVM metrics or an LVM collector.
  Filesystem usage, PVC requests, and raw mirrored allocation are different views;
  media and slow PVCs share a VG, so do not add their capacity totals.
