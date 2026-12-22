"""Safe kubeconfig handling and read-only Kubernetes API access."""

import base64
import binascii
import math
import re
import ssl
import tempfile
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import yaml
from cryptography.fernet import Fernet, InvalidToken

from kubepilot.core.config import get_settings

MAX_KUBECONFIG_BYTES = 128 * 1024
_QUANTITY = re.compile(r"^([+-]?(?:\d+(?:\.\d*)?|\.\d+))(n|u|m|k|M|G|T|P|E|Ki|Mi|Gi|Ti|Pi|Ei)?$")


class KubeconfigError(ValueError):
    """The supplied kubeconfig cannot be used safely."""


class KubernetesAPIError(RuntimeError):
    """A Kubernetes API request failed."""


class ConfigurationUnavailable(RuntimeError):
    """KubePilot cannot decrypt a saved kubeconfig."""


@dataclass(frozen=True, repr=False)
class KubernetesConnection:
    server: str
    context_name: str
    bearer_token: str = field(default="", repr=False)
    certificate_authority: bytes | None = field(default=None, repr=False)
    client_certificate: bytes | None = field(default=None, repr=False)
    client_key: bytes | None = field(default=None, repr=False)

    def __repr__(self) -> str:
        return f"KubernetesConnection(server={self.server!r}, context_name={self.context_name!r})"


def _decode_base64(value: object, field_name: str) -> bytes:
    if not isinstance(value, str) or not value:
        raise KubeconfigError(f"{field_name} must be base64 encoded data")
    try:
        return base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error):
        raise KubeconfigError(f"{field_name} is not valid base64 data") from None


def _map_entries(document: dict, key: str) -> dict[str, dict]:
    entries = document.get(key)
    if not isinstance(entries, list) or not entries:
        raise KubeconfigError(f"kubeconfig must contain a non-empty {key} list")
    result: dict[str, dict] = {}
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("name"), str) or not isinstance(entry.get(key[:-1]), dict):
            raise KubeconfigError(f"kubeconfig contains an invalid {key} entry")
        name = entry["name"]
        if name in result:
            raise KubeconfigError(f"kubeconfig contains duplicate {key} name: {name}")
        result[name] = entry[key[:-1]]
    return result


def _server_url(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise KubeconfigError("kubeconfig cluster.server is required")
    server = value.strip().rstrip("/") + "/"
    try:
        parsed = urlsplit(server)
        parsed.port
    except ValueError:
        raise KubeconfigError("kubeconfig cluster.server has an invalid port") from None
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in server)
        or "\\" in server
    ):
        raise KubeconfigError("kubeconfig cluster.server must be a plain HTTP(S) URL")
    return server


def parse_kubeconfig(raw: str | bytes) -> KubernetesConnection:
    """Parse one selected context without ever executing a kubeconfig plugin."""
    if isinstance(raw, bytes):
        try:
            raw = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise KubeconfigError("kubeconfig must be valid UTF-8 YAML") from None
    if not isinstance(raw, str) or len(raw.encode("utf-8")) > MAX_KUBECONFIG_BYTES:
        raise KubeconfigError(f"kubeconfig exceeds the {MAX_KUBECONFIG_BYTES}-byte size limit")
    try:
        document = yaml.safe_load(raw)
    except yaml.YAMLError:
        raise KubeconfigError("kubeconfig is not valid YAML") from None
    if not isinstance(document, dict):
        raise KubeconfigError("kubeconfig must be a YAML object")

    clusters = _map_entries(document, "clusters")
    contexts = _map_entries(document, "contexts")
    users = _map_entries(document, "users")
    context_name = document.get("current-context")
    if not context_name:
        if len(contexts) != 1:
            raise KubeconfigError("kubeconfig must define current-context when multiple contexts exist")
        context_name = next(iter(contexts))
    if not isinstance(context_name, str) or context_name not in contexts:
        raise KubeconfigError("kubeconfig current-context does not reference a known context")

    context = contexts[context_name]
    cluster_name = context.get("cluster")
    user_name = context.get("user")
    if not isinstance(cluster_name, str) or cluster_name not in clusters:
        raise KubeconfigError("kubeconfig context does not reference a known cluster")
    if not isinstance(user_name, str) or user_name not in users:
        raise KubeconfigError("kubeconfig context does not reference a known user")

    cluster = clusters[cluster_name]
    user = users[user_name]
    if cluster.get("insecure-skip-tls-verify"):
        raise KubeconfigError("insecure-skip-tls-verify kubeconfigs are not supported")
    if "exec" in user:
        raise KubeconfigError("exec credential plugins are not supported; use a static token or client certificate kubeconfig")
    if "auth-provider" in user or "tokenFile" in user:
        raise KubeconfigError("external kubeconfig credential providers are not supported")

    token = user.get("token", "")
    if not isinstance(token, str) or len(token) > 64 * 1024:
        raise KubeconfigError("kubeconfig user.token is invalid")
    client_certificate = _decode_base64(user["client-certificate-data"], "client-certificate-data") if "client-certificate-data" in user else None
    client_key = _decode_base64(user["client-key-data"], "client-key-data") if "client-key-data" in user else None
    if (client_certificate is None) != (client_key is None):
        raise KubeconfigError("client-certificate-data and client-key-data must be supplied together")
    certificate_authority = (
        _decode_base64(cluster["certificate-authority-data"], "certificate-authority-data")
        if "certificate-authority-data" in cluster else None
    )
    return KubernetesConnection(
        server=_server_url(cluster.get("server")),
        context_name=context_name,
        bearer_token=token,
        certificate_authority=certificate_authority,
        client_certificate=client_certificate,
        client_key=client_key,
    )


def _fernet() -> Fernet:
    key = get_settings().kubeconfig_encryption_key.get_secret_value()
    if not key:
        raise ConfigurationUnavailable("KUBECONFIG_ENCRYPTION_KEY is not configured")
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, UnicodeEncodeError):
        raise ConfigurationUnavailable("KUBECONFIG_ENCRYPTION_KEY must be a valid Fernet key") from None


def encrypt_kubeconfig(raw: str) -> str:
    parse_kubeconfig(raw)
    return _fernet().encrypt(raw.encode("utf-8")).decode("ascii")


def decrypt_kubeconfig(ciphertext: str) -> str:
    try:
        raw = _fernet().decrypt(ciphertext.encode("ascii"), ttl=None).decode("utf-8")
    except (InvalidToken, UnicodeError, ValueError):
        raise ConfigurationUnavailable("Saved kubeconfig cannot be decrypted") from None
    parse_kubeconfig(raw)
    return raw


def parse_quantity(value: object, *, resource: str) -> float:
    """Convert a Kubernetes quantity to millicores or MiB."""
    if not isinstance(value, str):
        raise KubeconfigError("Kubernetes resource quantity must be a string")
    match = _QUANTITY.fullmatch(value.strip())
    if not match:
        raise KubeconfigError(f"Invalid Kubernetes {resource} quantity")
    try:
        number = Decimal(match.group(1))
    except InvalidOperation:
        raise KubeconfigError(f"Invalid Kubernetes {resource} quantity") from None
    suffix = match.group(2) or ""
    decimal_multiplier = {"": Decimal(1), "n": Decimal("1e-9"), "u": Decimal("1e-6"), "m": Decimal("1e-3"),
                          "k": Decimal(1_000), "M": Decimal(1_000_000), "G": Decimal(1_000_000_000),
                          "T": Decimal(1_000_000_000_000), "P": Decimal(1_000_000_000_000_000),
                          "E": Decimal(1_000_000_000_000_000_000)}
    binary_multiplier = {"Ki": 2**10, "Mi": 2**20, "Gi": 2**30, "Ti": 2**40, "Pi": 2**50, "Ei": 2**60}
    multiplier = decimal_multiplier.get(suffix, Decimal(binary_multiplier.get(suffix, 0)))
    if not multiplier:
        raise KubeconfigError(f"Invalid Kubernetes {resource} quantity suffix")
    result = number * multiplier
    if resource == "cpu":
        result *= 1000
    else:
        result /= Decimal(2**20)
    result_float = float(result)
    if not math.isfinite(result_float) or result_float < 0:
        raise KubeconfigError(f"Invalid Kubernetes {resource} quantity")
    return result_float


class KubernetesClient:
    """Small read-only adapter for core Kubernetes and metrics-server APIs."""

    def __init__(self, connection: KubernetesConnection, timeout_seconds: float = 10.0):
        self.connection = connection
        self.timeout_seconds = timeout_seconds

    def _url(self, path: str) -> str:
        return self.connection.server + path.lstrip("/")

    async def get(self, path: str) -> dict:
        headers = {"Accept": "application/json", "User-Agent": "kubepilot-ai"}
        if self.connection.bearer_token:
            headers["Authorization"] = f"Bearer {self.connection.bearer_token}"
        with tempfile.TemporaryDirectory(prefix="kubepilot-kube-") as temporary:
            directory = Path(temporary)
            verify: bool | str | ssl.SSLContext = True
            if self.connection.certificate_authority:
                ca_path = directory / "ca.crt"
                ca_path.write_bytes(self.connection.certificate_authority)
                ca_path.chmod(0o600)
                verify = str(ca_path)
            cert: tuple[str, str] | None = None
            if self.connection.client_certificate and self.connection.client_key:
                certificate_path = directory / "client.crt"
                key_path = directory / "client.key"
                certificate_path.write_bytes(self.connection.client_certificate)
                key_path.write_bytes(self.connection.client_key)
                certificate_path.chmod(0o600)
                key_path.chmod(0o600)
                cert = (str(certificate_path), str(key_path))
            async with httpx.AsyncClient(
                timeout=self.timeout_seconds,
                trust_env=False,
                follow_redirects=False,
                verify=verify,
                cert=cert,
            ) as client:
                try:
                    response = await client.get(self._url(path), headers=headers)
                    response.raise_for_status()
                    payload = response.json()
                except (httpx.HTTPError, ValueError) as exc:
                    raise KubernetesAPIError("Kubernetes API request failed") from exc
        if not isinstance(payload, dict):
            raise KubernetesAPIError("Kubernetes API returned a non-object response")
        return payload

    async def version(self) -> dict:
        return await self.get("version")

    async def nodes(self) -> dict:
        return await self.get("api/v1/nodes")

    async def pods(self) -> dict:
        return await self.get("api/v1/pods")

    async def node_metrics(self) -> dict:
        return await self.get("apis/metrics.k8s.io/v1beta1/nodes")

    async def pod_metrics(self) -> dict:
        return await self.get("apis/metrics.k8s.io/v1beta1/pods")


def cluster_kubernetes_client(cluster, timeout_seconds: float) -> KubernetesClient:
    if not cluster.kubeconfig_ciphertext:
        raise ConfigurationUnavailable("Cluster has no kubeconfig configured")
    return KubernetesClient(parse_kubeconfig(decrypt_kubeconfig(cluster.kubeconfig_ciphertext)), timeout_seconds)
