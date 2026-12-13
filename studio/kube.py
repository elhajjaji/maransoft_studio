"""UtilsParc Studio's Kubernetes connection (server mode, optional, disabled by default).

Once enabled (Administration > Connections), the "Deploy to Kubernetes" option of step 3 applies three
objects in the configured namespace, then waits until the application is ready:
- Deployment `<name>`: the image published in JFrog (the cluster cannot see the Studio's internal registry),
  port 8000, /health probes, limited resources;
- Service `<name>`: port 80 to 8000;
- Ingress `<name>`: https://<name>.<domain> (TLS if a secret is given).

The Studio talks directly to the cluster's REST API (server-side apply, field manager "utilsparc_studio"):
no kubectl to install, and a new creation simply updates the objects.

The service account token (rights: deployments, services, ingresses of the namespace) and, if needed, the
cluster's certificate authority are checked when saved, then kept separately in
`<APP_HARNESS_HOME>/secrets/` (mode 600). They are never sent back to the browser.
Standard library only.
"""

from __future__ import annotations

import json
import os
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

TOKEN_FILE = Path("secrets") / "kube-token"
CA_FILE = Path("secrets") / "kube-ca.pem"
MANAGER = "utilsparc_studio"
URL = re.compile(r"^https?://[A-Za-z0-9.-]+(?::\d{2,5})?(?:/[A-Za-z0-9._~%-]+)*$")
DNS_LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
DOMAIN = re.compile(r"^(?=.{1,200}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$")
NAME = re.compile(r"^[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?$")
PEM = re.compile(r"^-----BEGIN CERTIFICATE-----[\s\S]+-----END CERTIFICATE-----\s*$")


class KubeError(RuntimeError):
    """Cluster refused or unavailable: the message is shown as is."""


# --------------------------------------------------------------------------- secrets (protected files)


def _save(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(value)
    try:
        path.chmod(0o600)
    except OSError:
        pass


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def save_token(home: Path, token: str) -> None:
    _save(home / TOKEN_FILE, token)


def save_ca(home: Path, pem: str) -> None:
    _save(home / CA_FILE, pem.strip() + "\n")


def read_token(home: Path) -> str:
    return _read(home / TOKEN_FILE)


def read_ca(home: Path) -> str:
    return _read(home / CA_FILE)


# --------------------------------------------------------------------------- objets Kubernetes


@dataclass(frozen=True)
class Target:
    """Where and how to publish the applications (non-sensitive settings)."""

    namespace: str
    domain: str
    ingress_class: str = ""
    image_auth: str = ""
    tls_certificate: str = ""

    def host(self, name: str) -> str:
        return f"{name}.{self.domain}"

    def url(self, name: str) -> str:
        return f"{'https' if self.tls_certificate else 'http'}://{self.host(name)}/"


def manifests(name: str, image: str, target: Target) -> list[tuple[str, dict[str, Any]]]:
    """(API path, object) for the application's Deployment, Service and Ingress."""
    ns = target.namespace
    labels = {"app.kubernetes.io/name": name, "app.kubernetes.io/managed-by": MANAGER}
    probe = {"httpGet": {"path": "/health", "port": 8000}, "periodSeconds": 10}
    pod: dict[str, Any] = {
        "containers": [
            {
                "name": name,
                "image": image,
                "ports": [{"containerPort": 8000, "name": "http"}],
                "readinessProbe": {**probe, "initialDelaySeconds": 3},
                "livenessProbe": {**probe, "initialDelaySeconds": 20},
                "resources": {"requests": {"cpu": "50m", "memory": "128Mi"}, "limits": {"memory": "512Mi"}},
                "securityContext": {"allowPrivilegeEscalation": False},
            }
        ]
    }
    if target.image_auth:
        pod["imagePullSecrets"] = [{"name": target.image_auth}]
    ingress_spec: dict[str, Any] = {
        "rules": [
            {
                "host": target.host(name),
                "http": {
                    "paths": [
                        {"path": "/", "pathType": "Prefix", "backend": {"service": {"name": name, "port": {"number": 80}}}}
                    ]
                },
            }
        ]
    }
    if target.ingress_class:
        ingress_spec["ingressClassName"] = target.ingress_class
    if target.tls_certificate:
        ingress_spec["tls"] = [{"hosts": [target.host(name)], "secretName": target.tls_certificate}]
    meta = {"name": name, "namespace": ns, "labels": labels}
    return [
        (
            f"/apis/apps/v1/namespaces/{ns}/deployments/{name}",
            {
                "apiVersion": "apps/v1",
                "kind": "Deployment",
                "metadata": meta,
                "spec": {
                    "replicas": 1,
                    "selector": {"matchLabels": {"app.kubernetes.io/name": name}},
                    "template": {"metadata": {"labels": labels}, "spec": pod},
                },
            },
        ),
        (
            f"/api/v1/namespaces/{ns}/services/{name}",
            {
                "apiVersion": "v1",
                "kind": "Service",
                "metadata": meta,
                "spec": {"selector": {"app.kubernetes.io/name": name}, "ports": [{"port": 80, "targetPort": 8000, "name": "http"}]},
            },
        ),
        (
            f"/apis/networking.k8s.io/v1/namespaces/{ns}/ingresses/{name}",
            {"apiVersion": "networking.k8s.io/v1", "kind": "Ingress", "metadata": meta, "spec": ingress_spec},
        ),
    ]


# --------------------------------------------------------------------------- client REST


class Kubernetes:
    def __init__(self, url: str, namespace: str, token: str, ca: str = "") -> None:
        self.url = url.rstrip("/")
        self.namespace = namespace
        self.token = token
        self.ca = ca

    def _context(self) -> ssl.SSLContext | None:
        if not self.url.startswith("https://"):
            return None
        return ssl.create_default_context(cadata=self.ca) if self.ca else ssl.create_default_context()

    def api(self, method: str, path: str, body: dict[str, Any] | None = None, ctype: str = "application/json") -> tuple[int, Any]:
        req = urllib.request.Request(  # noqa: S310 - address set by the administrator
            f"{self.url}{path}",
            data=None if body is None else json.dumps(body).encode("utf-8"),
            method=method,
            headers={"Authorization": f"Bearer {self.token}", "Content-Type": ctype, "Accept": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=30, context=self._context()) as resp:  # noqa: S310
                raw, status = resp.read(), resp.status
        except urllib.error.HTTPError as exc:
            raw, status = exc.read(), exc.code
        except (OSError, ssl.SSLError, ValueError) as exc:
            raise KubeError(f"Kubernetes cluster unreachable ({self.url}): {exc}") from exc
        try:
            return status, json.loads(raw) if raw else None
        except ValueError:
            return status, None

    @staticmethod
    def _detail(data: Any) -> str:
        return str(data.get("message", "")) if isinstance(data, dict) else ""

    def check(self) -> tuple[bool, str]:
        """Checks the address, the token and the right to list the namespace's Deployments."""
        try:
            status, data = self.api("GET", f"/apis/apps/v1/namespaces/{self.namespace}/deployments?limit=1")
        except KubeError as exc:
            return False, str(exc)
        if status == 200:
            return True, f"Connected to the Kubernetes cluster: namespace “{self.namespace}”."
        if status == 401:
            return False, "The cluster refused the token (invalid or expired)."
        if status == 403:
            return False, f"Token accepted, but without rights on the namespace “{self.namespace}”."
        if status == 404:
            return False, f"Namespace “{self.namespace}” not found."
        return False, f"Unexpected response from the cluster ({status}) {self._detail(data)}".rstrip()

    def apply(self, path: str, obj: dict[str, Any]) -> None:
        query = urllib.parse.urlencode({"fieldManager": MANAGER, "force": "true"})
        status, data = self.api("PATCH", f"{path}?{query}", obj, ctype="application/apply-patch+yaml")
        if status not in (200, 201):
            raise KubeError(f"{obj['kind']} {obj['metadata']['name']} refused by the cluster ({status}) {self._detail(data)}".rstrip())

    def deploy(self, name: str, image: str, target: Target, log: Callable[[str], None]) -> str:
        if not NAME.match(name):
            raise KubeError(f"Invalid application name for Kubernetes: {name}")
        for path, obj in manifests(name, image, target):
            self.apply(path, obj)
            log(f"Applied: {obj['kind']} {self.namespace}/{name}")
        return target.url(name)

    def wait_ready(
        self, name: str, timeout: float = 180, sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic
    ) -> bool:
        """Waits until the latest version of the Deployment has at least one available pod."""
        deadline = clock() + timeout
        path = f"/apis/apps/v1/namespaces/{self.namespace}/deployments/{name}"
        while True:
            status, data = self.api("GET", path)
            if status == 200 and isinstance(data, dict):
                meta, state = data.get("metadata", {}), data.get("status", {})
                current = state.get("observedGeneration", 0) >= meta.get("generation", 1)
                if current and state.get("updatedReplicas", 0) >= 1 and state.get("availableReplicas", 0) >= 1:
                    return True
            if clock() >= deadline:
                return False
            sleep(3)
