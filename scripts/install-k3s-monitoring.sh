#!/usr/bin/env bash
# Manual server provisioning only. KubePilot never invokes this installer.
# Sources: https://helm.sh/docs/v3/topics/version_skew/
# https://github.com/kubernetes-sigs/metrics-server/tree/master/charts/metrics-server
set -Eeuo pipefail
umask 077

log() { printf '[KubePilot monitoring] %s\n' "$*"; }
die() { printf '[KubePilot monitoring] ERROR: %s\n' "$*" >&2; exit 1; }

usage() {
  cat <<'USAGE'
Install metrics-server on a Linux k3s server for KubePilot's read-only telemetry.

  sudo bash scripts/install-k3s-monitoring.sh --dry-run
  sudo bash scripts/install-k3s-monitoring.sh

--dry-run downloads and renders the chart without installing Helm on the host
or changing Kubernetes. Internet access and cluster read access are required.

Optional environment variables (pass with sudo env NAME=value ...):
  KUBECONFIG                 /etc/rancher/k3s/k3s.yaml (one file)
  METRICS_SERVER_CHART_VERSION  3.12.2

Requires bash 4+, curl, CA certificates, tar, gzip, sha256sum, python3 3.11+,
coreutils, and k3s or kubectl. Installs Helm 3 only if Helm is absent.
An existing incompatible Helm or metrics-server release is never overwritten.
The Helm release is "metrics-server" in the existing "kube-system" namespace.
USAGE
}

download() {
  curl --fail --location --silent --show-error --proto '=https' --proto-redir '=https' \
    --connect-timeout 10 --max-time 90 --retry 2 --output "$2" "$1" \
    || die "Gagal mengunduh $1; periksa koneksi, CA certificates, atau batas API GitHub."
}

select_helm_version() {
  local minor
  # Use the official support matrix rather than guessing from the OS version.
  download https://raw.githubusercontent.com/helm/helm-www/main/versioned_docs/version-3/topics/version_skew.md \
    "$WORK_DIR/helm-policy.md"
  minor=$(python3 - "$WORK_DIR/helm-policy.md" "$KUBE_MINOR" <<'PY'
import re
import sys
from pathlib import Path

rows = re.findall(r"\|\s*3\.(\d+)\.x\s*\|\s*1\.(\d+)\.x\s*-\s*1\.(\d+)\.x\s*\|",
                  Path(sys.argv[1]).read_text())
supported = [int(helm) for helm, maximum, minimum in rows
             if int(maximum) - int(minimum) == 3
             and int(minimum) <= int(sys.argv[2]) <= int(maximum)]
if not supported:
    sys.exit("Tidak ada Helm 3 kompatibel dalam kebijakan resmi; instalasi dihentikan.")
print(max(supported))
PY
  )
  download "https://api.github.com/repos/helm/helm/git/matching-refs/tags/v3.$minor." \
    "$WORK_DIR/helm-tags.json"
  HELM_VERSION=$(python3 - "$WORK_DIR/helm-tags.json" "$minor" <<'PY'
import json
import re
import sys
from pathlib import Path

rows = json.loads(Path(sys.argv[1]).read_text())
if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
    sys.exit("Metadata tag Helm tidak valid.")
pattern = re.compile(r"refs/tags/(v3\." + re.escape(sys.argv[2]) + r"\.(\d+))")
versions = [match.groups() for row in rows
            if isinstance(row.get("ref"), str) and (match := pattern.fullmatch(row["ref"]))]
if not versions:
    sys.exit("Tidak ada tag Helm stabil yang kompatibel.")
print(max(versions, key=lambda item: int(item[1]))[0])
PY
  )
}

verify_helm_compatibility() {
  [[ "$HELM_VERSION" =~ ^v3\.[0-9]+\.[0-9]+$ ]] \
    || die "Installer memerlukan Helm 3 stabil; Helm yang ada tidak ditimpa."
  # Verify the actual Kubernetes client of this exact Helm tag (supported n..n-3).
  download "https://raw.githubusercontent.com/helm/helm/$HELM_VERSION/go.mod" "$WORK_DIR/go.mod"
  python3 - "$WORK_DIR/go.mod" "$KUBE_MINOR" <<'PY'
import re
import sys
from pathlib import Path

clients = re.findall(r"^\s*k8s\.io/client-go\s+v0\.(\d+)\.\d+\s*$",
                     Path(sys.argv[1]).read_text(), re.MULTILINE)
if len(clients) != 1 or not int(clients[0]) - 3 <= int(sys.argv[2]) <= int(clients[0]):
    sys.exit("Helm tidak kompatibel dengan Kubernetes server; Helm yang ada tidak ditimpa.")
PY
}

read_helm_version() {
  local raw
  raw=$("$HELM_BIN" version --template '{{.Version}}')
  [[ "$raw" =~ ^(v3\.[0-9]+\.[0-9]+)(\+[^[:space:]]+)?$ ]] \
    || die "Helm yang ada bukan Helm 3 stabil; binary tidak ditimpa."
  HELM_VERSION="${BASH_REMATCH[1]}"
}

prepare_helm() {
  local archive checksum expected actual expected_version
  if command -v helm >/dev/null 2>&1; then
    HELM_BIN=$(command -v helm)
    read_helm_version
    verify_helm_compatibility
    return
  fi
  select_helm_version
  verify_helm_compatibility
  archive="helm-$HELM_VERSION-linux-$ARCH.tar.gz"
  download "https://get.helm.sh/$archive" "$WORK_DIR/$archive"
  checksum="$WORK_DIR/$archive.sha256"
  download "https://get.helm.sh/$archive.sha256" "$checksum"
  expected=$(tr -d '\r\n' < "$checksum")
  [[ "$expected" =~ ^[a-fA-F0-9]{64}$ ]] || die "Metadata SHA-256 Helm tidak valid."
  actual=$(sha256sum "$WORK_DIR/$archive")
  actual=${actual%% *}
  [[ "${actual,,}" == "${expected,,}" ]] || die "SHA-256 Helm tidak cocok; binary tidak dijalankan."
  # Extract only the executable; archive paths cannot overwrite host files.
  tar -xOzf "$WORK_DIR/$archive" "linux-$ARCH/helm" > "$WORK_DIR/helm"
  chmod 0700 "$WORK_DIR/helm"
  HELM_BIN="$WORK_DIR/helm"
  expected_version="$HELM_VERSION"
  read_helm_version
  [[ "$HELM_VERSION" == "$expected_version" ]] \
    || die "Versi binary Helm tidak sesuai metadata."
  INSTALL_HELM=true
}

write_values() {
  cat > "$WORK_DIR/values.yaml" <<YAML
fullnameOverride: metrics-server
args:
  - --kubelet-preferred-address-types=InternalIP,Hostname,ExternalIP
YAML
}

cleanup() {
  if [[ -n "${WORK_DIR:-}" && "$WORK_DIR" == /tmp/kubepilot-monitoring.* \
        && -d "$WORK_DIR" && ! -L "$WORK_DIR" && -f "$WORK_DIR/.installer-owned" ]]; then
    rm -rf -- "$WORK_DIR"
  fi
}

main() {
  local option command platform server_json releases chart
  DRY_RUN=false
  for option in "$@"; do
    case "$option" in
      --dry-run) DRY_RUN=true ;;
      --help|-h) usage; return ;;
      *) die "Opsi tidak dikenal: $option. Gunakan --help." ;;
    esac
  done
  (( BASH_VERSINFO[0] >= 4 )) || die "Bash 4 atau lebih baru diperlukan."
  KUBE_CONFIG="${KUBECONFIG:-/etc/rancher/k3s/k3s.yaml}"
  CHART_VERSION="${METRICS_SERVER_CHART_VERSION:-3.12.2}"
  [[ "$CHART_VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "METRICS_SERVER_CHART_VERSION harus versi stabil."
  platform=$(uname -s)
  [[ "$platform" == Linux ]] || die "Installer khusus server Linux k3s."
  case "$(uname -m)" in
    x86_64|amd64) ARCH=amd64 ;;
    aarch64|arm64) ARCH=arm64 ;;
    armv7*) ARCH=arm ;;
    *) die "Arsitektur server belum didukung (amd64, arm64, armv7)." ;;
  esac
  for command in curl tar gzip sha256sum python3 install mktemp chmod tr rm touch; do
    command -v "$command" >/dev/null 2>&1 || die "Dependensi belum tersedia: $command. Lihat --help."
  done
  python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else "Python 3.11+ diperlukan.")'
  [[ "$DRY_RUN" == true || "$EUID" -eq 0 ]] || die "Jalankan installer dengan sudo bash; gunakan --help."
  [[ -f "$KUBE_CONFIG" && -r "$KUBE_CONFIG" ]] || die "Kubeconfig tidak terbaca; gunakan sudo atau KUBECONFIG eksplisit."
  if command -v k3s >/dev/null 2>&1; then
    KUBECTL=(k3s kubectl --kubeconfig "$KUBE_CONFIG")
  elif command -v kubectl >/dev/null 2>&1; then
    KUBECTL=(kubectl --kubeconfig "$KUBE_CONFIG")
  else
    die "k3s atau kubectl tidak ditemukan."
  fi
  server_json=$("${KUBECTL[@]}" get --raw=/version --request-timeout=15s)
  KUBE_VERSION=$(printf '%s' "$server_json" | python3 -c \
    'import json,sys; value=json.load(sys.stdin); print(value.get("gitVersion", "") if isinstance(value, dict) else "")')
  [[ "$KUBE_VERSION" =~ ^v1\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(\+[A-Za-z0-9.-]+)?$ ]] \
    || die "Versi Kubernetes hilang, tidak valid, atau prerelease."
  KUBE_MINOR=$((10#${BASH_REMATCH[1]}))
  (( KUBE_MINOR >= 25 )) || die "Konfigurasi ini membutuhkan Kubernetes >=1.25. Upgrade k3s terlebih dahulu."
  log "Server: $platform/$ARCH; Kubernetes $KUBE_VERSION; metrics-server chart $CHART_VERSION."
  WORK_DIR=$(mktemp -d /tmp/kubepilot-monitoring.XXXXXXXX)
  touch "$WORK_DIR/.installer-owned"
  trap cleanup EXIT
  # Isolate Helm cache/config/data; --dry-run leaves no persistent Helm state.
  export HELM_CACHE_HOME="$WORK_DIR/cache" HELM_CONFIG_HOME="$WORK_DIR/config" HELM_DATA_HOME="$WORK_DIR/data"
  INSTALL_HELM=false
  prepare_helm
  log "Helm $HELM_VERSION kompatibel; metrics-server chart $CHART_VERSION."
  releases=$("$HELM_BIN" list --kubeconfig "$KUBE_CONFIG" --namespace kube-system --all \
    --filter '^metrics-server$' --output json)
  printf '%s' "$releases" | python3 -c '
import json, sys
rows = json.load(sys.stdin)
if not isinstance(rows, list):
    sys.exit("Respons daftar rilis Helm tidak valid.")
if rows:
    sys.exit("Rilis metrics-server sudah ada; konfigurasi dan data tidak ditimpa.")
'
  write_values
  "$HELM_BIN" pull metrics-server --repo https://kubernetes-sigs.github.io/metrics-server/ \
    --version "$CHART_VERSION" --destination "$WORK_DIR"
  chart="$WORK_DIR/metrics-server-$CHART_VERSION.tgz"
  "$HELM_BIN" template metrics-server "$chart" --namespace kube-system \
    --kube-version "${KUBE_VERSION%%+*}" --values "$WORK_DIR/values.yaml" \
    --include-crds > "$WORK_DIR/rendered.yaml"
  if [[ "$DRY_RUN" == true ]]; then
    log "DRY RUN berhasil: chart dapat dirender untuk versi server; Helm host dan Kubernetes tidak diubah."
    log "Pemeriksaan ini belum membuktikan penjadwalan Pod atau penyajian metrics.k8s.io."
    return
  fi
  if [[ "$INSTALL_HELM" == true ]]; then
    [[ ! -e /usr/local/bin/helm && ! -L /usr/local/bin/helm ]] || die "/usr/local/bin/helm sudah ada; tidak ditimpa."
    install -d -m 0755 /usr/local/bin
    install -m 0755 "$HELM_BIN" /usr/local/bin/helm
    HELM_BIN=/usr/local/bin/helm
    log "Helm $HELM_VERSION dipasang ke $HELM_BIN."
  fi
  # Deliberately manual: neither the API, LLM nor agent connector calls this.
  "$HELM_BIN" install metrics-server "$chart" --kubeconfig "$KUBE_CONFIG" \
    --namespace kube-system --values "$WORK_DIR/values.yaml" \
    --wait --atomic --timeout 10m
  "${KUBECTL[@]}" get deployment,apiservice,pods --namespace kube-system \
    --selector 'k8s-app=metrics-server' --request-timeout=15s
  log "metrics-server terpasang. KubePilot dapat mengakses metrics.k8s.io melalui kubeconfig."
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  main "$@"
fi
