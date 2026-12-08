# Install monitoring on a k3s server

Run `scripts/install-k3s-monitoring.sh` manually on the Linux server running k3s.
The script is standalone: copying this one file to the server is sufficient.
It is not called by KubePilot, an LLM, or the Hermes connector.

## Requirements

- Linux amd64, arm64, or armv7; Bash 4+ and Python 3.11+.
- `curl`, CA certificates, `tar`, `gzip`, `sha256sum`, and standard coreutils.
- Running k3s with Kubernetes 1.25+, a usable StorageClass, and available node/disk capacity.
- Administrator access to install Helm and the monitoring chart's CRDs, RBAC, and collectors.
- HTTPS access to `raw.githubusercontent.com`, `api.github.com`, `get.helm.sh`,
  `prometheus-community.github.io`, GitHub chart release downloads, and container registries.

The script uses `/etc/rancher/k3s/k3s.yaml` without copying or printing credentials.
Set `KUBECONFIG` explicitly for another single kubeconfig file.

## Run

From the repository on the server:

```bash
sudo bash scripts/install-k3s-monitoring.sh --dry-run
sudo bash scripts/install-k3s-monitoring.sh
```

Or copy the standalone file from the laptop:

```bash
scp scripts/install-k3s-monitoring.sh USER@IP_SERVER:/tmp/install-k3s-monitoring.sh
ssh -t USER@IP_SERVER 'sudo bash /tmp/install-k3s-monitoring.sh --dry-run'
ssh -t USER@IP_SERVER 'sudo bash /tmp/install-k3s-monitoring.sh'
```

`--dry-run` checks cluster access, Kubernetes version, StorageClass existence,
Helm compatibility, and chart rendering. If Helm is missing, it downloads a
verified binary into a private temporary directory and removes it on exit.
It does not install a host binary or mutate Kubernetes. Rendering does not prove
Pod scheduling, storage provisioning, metric availability, or RBAC authorization
for the eventual installation.

If Helm is missing, the installer selects a Helm 3 minor from the official
compatibility table, chooses its highest stable patch tag, checks that tag's
Kubernetes client dependency against the documented `n..n-3` range, and verifies
the binary's SHA-256 before execution. It installs Helm in `/usr/local/bin/helm`
only after preflight succeeds. Existing compatible Helm 3 is reused. Incompatible
or unsupported existing Helm (including Helm 4) is refused without replacement.
An empty, changed, or unreachable compatibility source stops installation.
Compatibility does not imply that historical Helm/Kubernetes releases still
receive security fixes; upgrade old k3s installations when possible.

The chart is pinned to `kube-prometheus-stack` **94.5.0**. An existing Helm release
named `monitoring` in namespace `monitoring` is refused, so rerunning this script
cannot silently upgrade or overwrite its configuration. If another monitoring
stack already exists, use its Prometheus rather than provisioning a duplicate.

Defaults are `local-path`, a `10Gi` Prometheus PVC, `3d` retention, and a `30s`
scrape interval. Adjust storage and retention to the server's actual capacity:

```bash
sudo env MONITORING_STORAGE_CLASS=local-path \
  MONITORING_STORAGE_SIZE=20Gi MONITORING_RETENTION=7d \
  bash scripts/install-k3s-monitoring.sh --dry-run
```

Use the same environment overrides when running without `--dry-run`.
`MONITORING_CHART_VERSION` may select another stable chart version; its declared
Kubernetes compatibility is checked by Helm rendering. No claim is made that an
arbitrary historical chart remains compatible with all KubePilot queries.

The script installs Prometheus, kube-state-metrics, node-exporter, and kubelet/cAdvisor
scraping. Prometheus uses a ClusterIP Service. Grafana, Alertmanager, and the default
etcd/controller-manager/scheduler/proxy scrape targets are disabled. This is workload
and node monitoring, without alert notifications or complete k3s control-plane monitoring.
Collectors receive Kubernetes read permissions; KubePilot receives no Kubernetes credentials.

Helm installs with `--wait --atomic --timeout 10m`. Installation failure is reported
as failure, and Helm attempts to remove the failed release. Helm's atomic cleanup
does not roll back CRDs and must not be treated as a complete cluster rollback.
The script does not delete existing releases, namespaces, or PVCs.

## Connect the laptop

Keep a terminal open on the server:

```bash
sudo k3s kubectl -n monitoring port-forward \
  svc/monitoring-prometheus 9090:9090 --address 127.0.0.1
```

In another terminal on the laptop:

```bash
ssh -N -o ExitOnForwardFailure=yes \
  -L 127.0.0.1:9090:127.0.0.1:9090 USER@IP_SERVER
```

Set `PROMETHEUS_URL=http://127.0.0.1:9090` in the laptop's KubePilot `.env`, then
run `bash scripts/dev.sh restart`. The server port-forward and SSH tunnel both
need to remain active. Prometheus is available at `http://127.0.0.1:9090`.

Verify these queries return series in Prometheus:

```promql
count(kube_node_info)
count(kube_pod_status_phase)
count(container_cpu_usage_seconds_total{container!="",image!=""})
count(container_memory_working_set_bytes{container!="",image!=""})
```

Verify `/v1/monitoring/overview` and `/v1/monitoring/workloads` on the local KubePilot
API, then open the dashboard's **Live cluster telemetry** panel. Overview and
Workloads show only the current Prometheus snapshot; historical cards are omitted
until their API series exist. Installation readiness alone does not prove successful
metric scraping, and P95 recommendations initially have less than 24 hours of history.

## Official references

- [Helm 3 version support policy](https://helm.sh/docs/v3/topics/version_skew/)
- [Official Helm installer and checksum handling](https://github.com/helm/helm/blob/main/scripts/get-helm-3)
- [k3s cluster access](https://docs.k3s.io/cluster-access)
- [Pinned monitoring chart](https://github.com/prometheus-community/helm-charts/tree/kube-prometheus-stack-94.5.0/charts/kube-prometheus-stack)
