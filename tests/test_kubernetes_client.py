import base64
import json

import pytest
from cryptography.fernet import Fernet

from kubepilot.core import kubernetes


def kubeconfig(**overrides: object) -> str:
    document = {
        "apiVersion": "v1",
        "kind": "Config",
        "current-context": "production",
        "clusters": [{"name": "production", "cluster": {
            "server": "https://kubernetes.example.test:6443",
            "certificate-authority-data": base64.b64encode(b"test-ca").decode(),
        }}],
        "contexts": [{"name": "production", "context": {
            "cluster": "production", "user": "operator",
        }}],
        "users": [{"name": "operator", "user": {"token": "secret-token"}}],
    }
    document.update(overrides)
    import yaml

    return yaml.safe_dump(document, sort_keys=False)


def test_parse_kubeconfig_uses_current_context_and_never_exposes_token():
    connection = kubernetes.parse_kubeconfig(kubeconfig())

    assert connection.server == "https://kubernetes.example.test:6443/"
    assert connection.context_name == "production"
    assert connection.bearer_token == "secret-token"
    assert "secret-token" not in repr(connection)


def test_exec_credential_plugins_are_rejected():
    document = {
        "apiVersion": "v1",
        "kind": "Config",
        "current-context": "production",
        "clusters": [{"name": "production", "cluster": {"server": "https://cluster.test"}}],
        "contexts": [{"name": "production", "context": {"cluster": "production", "user": "operator"}}],
        "users": [{"name": "operator", "user": {"exec": {"command": "rancher"}}}],
    }
    import yaml

    with pytest.raises(kubernetes.KubeconfigError, match="exec credential plugins"):
        kubernetes.parse_kubeconfig(yaml.safe_dump(document))


@pytest.mark.parametrize(("value", "expected"), [
    ("250m", 250.0),
    ("2", 2000.0),
    ("100000000n", 100.0),
    ("128Mi", 128.0),
    ("1Gi", 1024.0),
    ("1048576", 1.0),
])
def test_parse_quantity(value: str, expected: float):
    assert kubernetes.parse_quantity(value, resource="cpu" if value.endswith(("m", "n")) or value == "2" else "memory") == pytest.approx(expected)


def test_encryption_round_trip_requires_configured_key(monkeypatch):
    key = Fernet.generate_key().decode()
    monkeypatch.setattr(kubernetes, "get_settings", lambda: type("Settings", (), {
        "kubeconfig_encryption_key": type("Secret", (), {"get_secret_value": lambda self: key})(),
    })())

    encrypted = kubernetes.encrypt_kubeconfig(kubeconfig())
    assert "secret-token" not in encrypted
    assert json.loads(json.dumps({"ciphertext": encrypted}))
    assert kubernetes.decrypt_kubeconfig(encrypted).find("secret-token") >= 0


def test_kubeconfig_size_limit_is_enforced():
    with pytest.raises(kubernetes.KubeconfigError, match="size limit"):
        kubernetes.parse_kubeconfig("x" * (kubernetes.MAX_KUBECONFIG_BYTES + 1))
