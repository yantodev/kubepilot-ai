"""Exercise the server installer with isolated command and download fixtures."""

import io
import json
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "install-k3s-monitoring.sh"
MATRIX = """| Helm Version | Supported Kubernetes Versions |
| 3.22.x | 1.37.x - 1.34.x |
| 3.21.x | 1.36.x - 1.33.x |
| 3.20.x | 1.35.x - 1.32.x |
| 3.19.x | 1.34.x - 1.31.x |
| 3.13.x | 1.28.x - 1.25.x |
"""


def executable(path: Path, text: str) -> None:
    path.write_text(text)
    path.chmod(0o755)


@pytest.fixture
def server(tmp_path: Path) -> tuple[dict[str, str], Path]:
    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    commands = tmp_path / "bin"
    commands.mkdir()
    for name in ("bash", "cat", "tar", "gzip", "sha256sum", "install", "mktemp", "chmod", "tr", "rm", "touch"):
        target = shutil.which(name)
        assert target is not None
        (commands / name).symlink_to(target)
    (commands / "python3").symlink_to(sys.executable)
    kubeconfig = tmp_path / "k3s.yaml"
    kubeconfig.write_text("fixture only; never read as credentials\n")
    (fixtures / "version.json").write_text(json.dumps({"gitVersion": "v1.31.9+k3s1"}))
    (fixtures / "matrix.md").write_text(MATRIX)
    (fixtures / "go.mod").write_text("module helm.sh/helm/v3\n\tk8s.io/client-go v0.34.1\n")
    (fixtures / "tags.json").write_text(json.dumps([
        {"ref": "refs/tags/v3.19.4"}, {"ref": "refs/tags/v3.19.5"},
        {"ref": "refs/tags/v3.19.6-rc.1"},
    ]))
    (fixtures / "releases.json").write_text("[]")
    (fixtures / "platform").write_text("Linux\nx86_64\n")
    (fixtures / "download.log").touch()
    (fixtures / "commands.log").touch()
    executable(commands / "uname", r"""#!/usr/bin/env python3
import os, pathlib, sys
rows = (pathlib.Path(os.environ['FIXTURES']) / 'platform').read_text().splitlines()
print(rows[0 if sys.argv[1] == '-s' else 1])
""")
    executable(commands / "k3s", r"""#!/usr/bin/env python3
import os, pathlib, sys
root = pathlib.Path(os.environ['FIXTURES'])
args = sys.argv[1:]
with (root / 'commands.log').open('a') as stream:
    stream.write('k3s ' + ' '.join(args) + '\n')
if 'get' not in args:
    raise SystemExit('Unexpected cluster operation')
if '--raw=/version' in args:
    print((root / 'version.json').read_text())
elif 'storageclass' in args:
    if (root / 'missing-storage').exists():
        raise SystemExit(1)
    print('storageclass.storage.k8s.io/local-path')
else:
    raise SystemExit('Unexpected read operation')
""")
    helm = r"""#!/usr/bin/env python3
import os, pathlib, sys
root = pathlib.Path(os.environ['FIXTURES'])
args = sys.argv[1:]
with (root / 'commands.log').open('a') as stream:
    stream.write('helm ' + ' '.join(args) + '\n')
if args[0] == 'version':
    print((root / 'helm-version').read_text() if (root / 'helm-version').exists() else 'v3.19.5')
elif args[0] == 'list':
    print((root / 'releases.json').read_text())
elif args[0] == 'pull':
    dest = pathlib.Path(args[args.index('--destination') + 1])
    version = args[args.index('--version') + 1]
    (dest / ('kube-prometheus-stack-' + version + '.tgz')).write_bytes(b'fixture chart')
elif args[0] == 'template':
    values = pathlib.Path(args[args.index('--values') + 1]).read_text()
    (root / 'rendered-values.yaml').write_text(values)
    if (root / 'incompatible-chart').exists():
        raise SystemExit('chart requires a newer Kubernetes version')
    print('kind: Service\nmetadata:\n  name: monitoring-prometheus')
else:
    raise SystemExit('Unexpected Helm mutation')
"""
    executable(commands / "helm", helm)
    for arch in ("amd64", "arm64", "arm"):
        archive = fixtures / f"helm-{arch}.tar.gz"
        content = helm.encode()
        with tarfile.open(archive, "w:gz") as tar:
            member = tarfile.TarInfo(f"linux-{arch}/helm")
            member.size = len(content)
            member.mode = 0o755
            tar.addfile(member, io.BytesIO(content))
    executable(commands / "curl", r"""#!/usr/bin/env python3
import hashlib, os, pathlib, sys
root = pathlib.Path(os.environ['FIXTURES'])
args = sys.argv[1:]
url = next(arg for arg in args if arg.startswith('https://'))
with (root / 'download.log').open('a') as stream:
    stream.write(url + '\n')
if (root / 'offline').exists():
    raise SystemExit(6)
if url.endswith('/version_skew.md'):
    data = (root / 'matrix.md').read_bytes()
elif '/git/matching-refs/tags/' in url:
    data = (root / 'tags.json').read_bytes()
elif url.endswith('/go.mod'):
    data = (root / 'go.mod').read_bytes()
elif url.startswith('https://get.helm.sh/helm-'):
    arch = 'arm64' if '-arm64.tar.gz' in url else 'arm' if '-arm.tar.gz' in url else 'amd64'
    data = (root / ('helm-' + arch + '.tar.gz')).read_bytes()
    if url.endswith('.sha256'):
        digest = '0' * 64 if (root / 'bad-checksum').exists() else hashlib.sha256(data).hexdigest()
        data = digest.encode()
else:
    raise SystemExit('Unexpected URL: ' + url)
pathlib.Path(args[args.index('--output') + 1]).write_bytes(data)
""")
    env = {"PATH": str(commands), "FIXTURES": str(fixtures),
           "KUBECONFIG": str(kubeconfig)}
    return env, fixtures


def run(server: tuple[dict[str, str], Path], *args: str) -> subprocess.CompletedProcess[str]:
    assert SCRIPT.is_file(), "monitoring installer has not been implemented"
    return subprocess.run(["bash", str(SCRIPT), *args], env=server[0], text=True,
                          capture_output=True, timeout=20, check=False)


def test_dry_run_renders_metrics_without_cluster_or_host_install(server):
    result = run(server, "--dry-run")
    assert result.returncode == 0, result.stderr
    values = (server[1] / "rendered-values.yaml").read_text()
    assert 'storageClassName: "local-path"' in values
    assert 'retention: "3d"' in values
    assert "type: ClusterIP" in values
    commands = (server[1] / "commands.log").read_text()
    assert "helm template " in commands
    assert "helm install " not in commands
    assert "helm upgrade " not in commands
    assert "DRY RUN" in result.stdout


@pytest.mark.parametrize("version", ["v1.30.1+k3s1", "v1.35.1+k3s1"])
def test_incompatible_existing_helm_is_preserved(server, version):
    (server[1] / "version.json").write_text(json.dumps({"gitVersion": version}))
    result = run(server, "--dry-run")
    assert result.returncode != 0
    assert "kompatibel" in result.stderr
    assert not (server[1] / "rendered-values.yaml").exists()


@pytest.mark.parametrize("version", ["v1.31.0+k3s1", "v1.34.9+k3s1"])
def test_existing_helm_accepts_both_supported_boundaries(server, version):
    (server[1] / "version.json").write_text(json.dumps({"gitVersion": version}))
    assert run(server, "--dry-run").returncode == 0


def test_existing_helm_build_suffix_is_normalized_for_compatibility(server):
    (server[1] / "helm-version").write_text("v3.19.5+g4a19a5b")
    result = run(server, "--dry-run")
    assert result.returncode == 0, result.stderr
    assert "Helm v3.19.5 kompatibel" in result.stdout


@pytest.mark.parametrize("version", ["", "v1.34.0-rc.1+k3s1", "v2.1.0", "not-a-version"])
def test_missing_or_prerelease_cluster_version_fails_before_download(server, version):
    (server[1] / "version.json").write_text(json.dumps({"gitVersion": version}))
    assert run(server, "--dry-run").returncode != 0
    assert not (server[1] / "download.log").read_text()


@pytest.mark.parametrize("marker", ["missing-storage", "incompatible-chart", "offline"])
def test_preflight_failure_never_installs(server, marker):
    (server[1] / marker).touch()
    assert run(server, "--dry-run").returncode != 0
    assert "helm install " not in (server[1] / "commands.log").read_text()


def test_existing_monitoring_is_not_overwritten(server):
    (server[1] / "releases.json").write_text('[{"name":"monitoring","status":"deployed"}]')
    result = run(server, "--dry-run")
    assert result.returncode != 0
    assert "sudah ada" in result.stderr
    assert not (server[1] / "rendered-values.yaml").exists()


@pytest.mark.parametrize("arch,expected", [("x86_64", "amd64"), ("aarch64", "arm64"), ("armv7l", "arm")])
def test_missing_helm_selects_stable_compatible_patch_and_verifies_archive(server, arch, expected):
    Path(server[0]["PATH"].split(":")[0], "helm").unlink()
    (server[1] / "platform").write_text(f"Linux\n{arch}\n")
    result = run(server, "--dry-run")
    assert result.returncode == 0, result.stderr
    downloads = (server[1] / "download.log").read_text()
    assert f"helm-v3.19.5-linux-{expected}.tar.gz.sha256" in downloads
    assert "v3.19.6-rc.1-linux" not in downloads
    assert "DRY RUN" in result.stdout


def test_checksum_mismatch_prevents_executing_download(server):
    Path(server[0]["PATH"].split(":")[0], "helm").unlink()
    (server[1] / "bad-checksum").touch()
    result = run(server, "--dry-run")
    assert result.returncode != 0
    assert "SHA-256" in result.stderr
    assert "helm " not in (server[1] / "commands.log").read_text()


@pytest.mark.parametrize("kube,helm,client", [("v1.25.9+k3s1", "v3.13.3", 28),
                                           ("v1.37.1+k3s1", "v3.22.2", 37)])
def test_bootstrap_uses_compatible_family_at_old_and_new_cluster_boundaries(server, kube, helm, client):
    Path(server[0]["PATH"], "helm").unlink()
    (server[1] / "version.json").write_text(json.dumps({"gitVersion": kube}))
    (server[1] / "tags.json").write_text(json.dumps([{"ref": f"refs/tags/{helm}"}]))
    (server[1] / "go.mod").write_text(f"\tk8s.io/client-go v0.{client}.1\n")
    (server[1] / "helm-version").write_text(helm)
    result = run(server, "--dry-run")
    assert result.returncode == 0, result.stderr
    assert f"helm-{helm}-linux-amd64.tar.gz" in (server[1] / "download.log").read_text()


@pytest.mark.parametrize("kube", ["v1.24.9+k3s1", "v1.38.1+k3s1"])
def test_unknown_or_too_old_compatibility_never_falls_back_to_latest(server, kube):
    Path(server[0]["PATH"], "helm").unlink()
    (server[1] / "version.json").write_text(json.dumps({"gitVersion": kube}))
    assert run(server, "--dry-run").returncode != 0
    assert "https://get.helm.sh/helm-" not in (server[1] / "download.log").read_text()


@pytest.mark.parametrize("metadata", ["matrix.md", "tags.json", "go.mod"])
def test_missing_compatibility_evidence_refuses_bootstrap(server, metadata):
    Path(server[0]["PATH"], "helm").unlink()
    (server[1] / metadata).write_text("[]" if metadata.endswith("json") else "")
    assert run(server, "--dry-run").returncode != 0
    assert "https://get.helm.sh/helm-" not in (server[1] / "download.log").read_text()


@pytest.mark.parametrize("platform", ["Darwin\narm64\n", "Linux\nunknown\n"])
def test_unsupported_platform_stops_before_network(server, platform):
    (server[1] / "platform").write_text(platform)
    assert run(server, "--dry-run").returncode != 0
    assert not (server[1] / "download.log").read_text()


@pytest.mark.parametrize("name,value", [
    ("MONITORING_STORAGE_CLASS", "local-path\nevil: true"),
    ("MONITORING_STORAGE_SIZE", "0Gi"),
    ("MONITORING_RETENTION", "0d"),
    ("MONITORING_CHART_VERSION", "../../evil"),
])
def test_unsafe_configuration_is_rejected_before_commands(server, name, value):
    server[0][name] = value
    assert run(server, "--dry-run").returncode != 0
    assert not (server[1] / "commands.log").read_text()
    assert not (server[1] / "download.log").read_text()


def test_yaml_boolean_like_storage_class_remains_a_string(server):
    server[0]["MONITORING_STORAGE_CLASS"] = "true"
    result = run(server, "--dry-run")
    assert result.returncode == 0, result.stderr
    assert 'storageClassName: "true"' in (server[1] / "rendered-values.yaml").read_text()
