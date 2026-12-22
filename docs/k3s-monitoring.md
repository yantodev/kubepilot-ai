# Install metrics-server on a k3s server

KubePilot reads cluster state from the Kubernetes API and current resource usage
from `metrics.k8s.io`, normally served by metrics-server. The installer is a
standalone manual provisioning helper; KubePilot, HolmesGPT, and Hermes never
invoke it.

## Requirements

- Linux amd64, arm64, or armv7; Bash 4+ and Python 3.11+.
- `curl`, CA certificates, `tar`, `gzip`, `sha256sum`, and standard coreutils.
- k3s/Kubernetes 1.25+ with a readable kubeconfig and administrator access.
- HTTPS access to the Helm compatibility metadata, `get.helm.sh`, and
  `kubernetes-sigs.github.io`.

The default kubeconfig is `/etc/rancher/k3s/k3s.yaml`. Set `KUBECONFIG` when a
different file should be used. The installer does not print or copy credentials.

## Install

```bash
sudo bash scripts/install-k3s-monitoring.sh --dry-run
sudo bash scripts/install-k3s-monitoring.sh
```

The default metrics-server chart is `3.12.2`. Select another pinned version
with `METRICS_SERVER_CHART_VERSION=...`. An existing `metrics-server` Helm
release in `kube-system` is never overwritten. `--dry-run` verifies Kubernetes
access, Helm compatibility, and chart rendering without changing the host or
cluster.

If Helm is absent, the installer selects a compatible Helm 3 release from the
official version-skew policy, verifies its SHA-256, and installs it only after
all preflight checks pass. Existing incompatible Helm binaries are refused.

After installation, verify the API service and metrics:

```bash
sudo k3s kubectl -n kube-system get deployment,apiservice,pods \
  -l k8s-app=metrics-server
sudo k3s kubectl get --raw=/apis/metrics.k8s.io/v1beta1/nodes
sudo k3s kubectl top nodes
sudo k3s kubectl top pods --all-namespaces
```

## Connect KubePilot

KubePilot does not need a Prometheus URL, port-forward, SSH tunnel, or a
Prometheus token. In the web application's **Clusters** menu, import or paste
the kubeconfig that can reach the k3s API. The API encrypts it at rest and uses
it server-side for read-only requests. The selected kubeconfig must authorize
`/version`, core node/Pod reads, and the `metrics.k8s.io` node/Pod resources.

If KubePilot runs on a laptop, use a kubeconfig whose `server` address is
reachable from that laptop (for example, the server's private IP or a protected
HTTPS endpoint). Do not put the kubeconfig or bearer token in `NEXT_PUBLIC_*`
variables.

metrics-server exposes current usage samples, not historical Prometheus series.
KubePilot therefore omits P95, historical OOM counts, CPU throttling history,
alerts, and SLO trends. Resource recommendations are based on the current
snapshot and must be reviewed against peak traffic and capacity.

## Official references

- [Helm 3 version support policy](https://helm.sh/docs/v3/topics/version_skew/)
- [k3s cluster access](https://docs.k3s.io/cluster-access)
- [metrics-server](https://github.com/kubernetes-sigs/metrics-server)
- [metrics-server Helm chart](https://github.com/kubernetes-sigs/metrics-server/tree/master/charts/metrics-server)
