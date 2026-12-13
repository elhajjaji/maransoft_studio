"""Server mode: public addresses of the Studio, of Forgejo and of the applications, set in Settings > Publication.

- The deployment's environment (UTILSPARC_STUDIO_HOSTS, UTILSPARC_APPS_DOMAIN…) gives the starting values; a value
  set in the Studio replaces it (`effective`).
- The Studio writes Caddy's site file (`caddy_sites`) into a folder shared with Caddy, then asks Caddy to reload.
- HTTPS: Caddy obtains one certificate per address at its first visit ("on-demand TLS"), after asking the Studio
  whether the address is one of its own (`tls_allowed`): an invented address never gets a certificate.
- Direct access by port (optional): each application receives a fixed port of the range, published by Docker on the
  chosen address (`PortBook`). It bypasses Caddy: plain HTTP, to keep for an internal network.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import threading
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import forge

# First labels an application cannot take: they would hide another service of the same domain.
RESERVED = frozenset({"www", "studio", "git", "forgejo", "caddy", "api", "admin", "mail", "smtp", "registry", "auth"})
SITES_ENV = "UTILSPARC_CADDY_SITES"  # folder shared with Caddy (deploy/docker-compose.yml)
DEFAULT_SITES = "/srv/caddy-sites"
CADDY_ENV = "UTILSPARC_CADDY_CONTAINER"
LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")


def effective(base: forge.ServerConfig, pub: dict[str, Any]) -> forge.ServerConfig:
    """The deployment's configuration with the addresses chosen in the Studio."""
    hosts = list(base.studio_hosts)
    if pub.get("studio_host"):
        hosts = [pub["studio_host"], *[h for h in hosts if h != pub["studio_host"]]]
    https = bool(pub.get("https"))
    forgejo = pub.get("forgejo_host") or ""
    return replace(
        base,
        studio_hosts=tuple(hosts),
        apps_domain=pub.get("apps_domain") or base.apps_domain,
        scheme="https" if https else base.scheme,
        port=443 if https else base.port,
        forgejo_public_url=f"{'https' if https else 'http'}://{forgejo}" if forgejo else base.forgejo_public_url,
        registry=forgejo if forgejo and https else base.registry,  # Docker only pushes to a remote registry over HTTPS
    )


def reserved_labels(config: forge.ServerConfig) -> set[str]:
    """Names an application cannot take: the fixed list, plus the Studio's and Forgejo's own labels in the domain."""
    out = set(RESERVED)
    forgejo = (config.forgejo_public_url.split("://", 1)[-1].split("/")[0]).split(":")[0]
    for host in (*config.studio_hosts, forgejo):
        if host.endswith("." + config.apps_domain):
            out.add(host[: -len(config.apps_domain) - 1].split(".")[-1])
    return out


def caddy_sites(config: forge.ServerConfig, pub: dict[str, Any]) -> str:
    """Site blocks for Caddy (imported by deploy/Caddyfile, which holds the global options)."""
    https = bool(pub.get("https"))
    prefix = "" if https else "http://"
    tls = f"\n\ttls {pub['acme_email']} {{\n\t\ton_demand\n\t}}" if https and pub.get("acme_email") else (
        "\n\ttls {\n\t\ton_demand\n\t}" if https else ""
    )
    forgejo = pub.get("forgejo_host") or ""
    public = [h for h in config.studio_hosts if not (https and _local(h))]
    local = [h for h in config.studio_hosts if https and _local(h)]  # no certificate for *.localhost: kept in HTTP
    blocks = ["# Written by UtilsParc Studio (Settings > Publication): do not edit, your changes would be replaced."]
    if public:
        blocks.append(f"{', '.join(prefix + h for h in public)} {{{tls}\n\treverse_proxy studio:8765\n}}")
    if local:
        blocks.append(f"{', '.join('http://' + h for h in local)} {{\n\treverse_proxy studio:8765\n}}")
    if forgejo:
        blocks.append(f"{prefix}{forgejo} {{{tls}\n\trequest_body {{\n\t\tmax_size 4GB\n\t}}\n\treverse_proxy forgejo:3000\n}}")
    blocks.append(
        f"{prefix}*.{config.apps_domain} {{{tls}\n"
        "\t@app header_regexp app Host ^([a-z0-9][a-z0-9-]{0,61}[a-z0-9])\\.\n"
        "\thandle @app {\n\t\treverse_proxy {re.app.1}:8000\n\t}\n"
        '\thandle {\n\t\trespond "Unknown address." 404\n\t}\n'
        '\thandle_errors {\n\t\trespond "Application stopped or not found: start it again from UtilsParc Studio." 502\n\t}\n}'
    )
    if not https:
        blocks.append('http:// {\n\trespond "Unknown address." 404\n}')
    return "\n\n".join(blocks) + "\n"


def _local(host: str) -> bool:
    return host == "localhost" or host.endswith(".localhost")


def tls_allowed(domain: str, config: forge.ServerConfig, app_names: set[str]) -> bool:
    """Caddy's question before a certificate: is this address one of the Studio's?"""
    domain = domain.strip().lower().rstrip(".")
    forgejo = config.forgejo_public_url.split("://", 1)[-1].split("/")[0].split(":")[0]
    if domain in config.studio_hosts or domain == forgejo:
        return True
    suffix = "." + config.apps_domain
    label = domain[: -len(suffix)] if domain.endswith(suffix) else ""
    return bool(label) and "." not in label and label in app_names


def write_sites(text: str, folder: Path | None = None) -> Path | None:
    """Writes the site file; None when the folder shared with Caddy does not exist (local test, old deployment)."""
    folder = folder or Path(os.environ.get(SITES_ENV, DEFAULT_SITES))
    if not folder.is_dir():
        return None
    target = folder / "studio.caddy"
    tmp = folder / ".studio.caddy.tmp"
    tmp.write_text(text, encoding="utf-8", newline="\n")
    tmp.replace(target)
    return target


def caddy_container() -> str | None:
    """Caddy's container: given by the environment, otherwise found by its Compose labels."""
    if name := os.environ.get(CADDY_ENV):
        return name
    docker = shutil.which("docker")
    if not docker:
        return None
    out = subprocess.run(  # noqa: S603 - resolved executable, fixed arguments
        [docker, "ps", "-q", "--filter", "label=com.docker.compose.service=caddy", "--filter", "label=com.docker.compose.project=utilsparc-studio"],
        capture_output=True, text=True, timeout=20, check=False,
    )  # fmt: skip
    ids = out.stdout.split()
    return ids[0] if out.returncode == 0 and ids else None


def reload_caddy() -> tuple[bool, str]:
    container, docker = caddy_container(), shutil.which("docker")
    if not (container and docker):
        return False, "Caddy cannot be found: the new addresses apply at the next start of the platform."
    result = subprocess.run(  # noqa: S603 - resolved executable, fixed arguments
        [docker, "exec", container, "caddy", "reload", "--config", "/etc/caddy/Caddyfile", "--adapter", "caddyfile"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, check=False,
    )  # fmt: skip
    if result.returncode != 0:
        lines = (result.stderr or result.stdout).strip().splitlines() or ["unknown error"]
        return False, f"Caddy refused the new configuration: {lines[-1][:300]}"
    return True, "Caddy reloaded: the new addresses are in service."


Resolver = Callable[[str], list[str]]


def _resolve(host: str) -> list[str]:
    try:
        return sorted({info[4][0] for info in socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)})
    except OSError:
        return []


def dns_check(studio_host: str, apps_domain: str, pub: dict[str, Any], resolve: Resolver = _resolve) -> list[dict[str, Any]]:
    """Each public name, the addresses it resolves to, and whether they all lead to the same server."""
    forgejo = pub.get("forgejo_host") or ""
    names = [(studio_host, "Studio"), *([(forgejo, "Forgejo")] if forgejo else [])]
    names.append((f"check-{os.urandom(3).hex()}.{apps_domain}", "Applications (wildcard *.%s)" % apps_domain))
    rows = [{"host": host, "role": role, "addresses": resolve(host)} for host, role in names]
    reference = rows[0]["addresses"]
    for row in rows:
        if not row["addresses"]:
            row["ok"], row["note"] = False, "No DNS record: create it at the domain's DNS host."
        elif reference and not set(row["addresses"]) & set(reference):
            row["ok"], row["note"] = False, "Points to another server than the Studio."
        else:
            row["ok"], row["note"] = True, ""
    return rows


class PortBook:
    """Fixed port of each application for direct access (kept across restarts, in the Studio's data)."""

    def __init__(self, home: Path) -> None:
        self.file = home / "direct-ports.json"
        self.lock = threading.Lock()

    def _read(self) -> dict[str, int]:
        try:
            data = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return {k: int(v) for k, v in data.items() if isinstance(v, int)} if isinstance(data, dict) else {}

    def get(self, name: str) -> int | None:
        return self._read().get(name)

    def assign(self, name: str, low: int, high: int) -> int:
        with self.lock:
            book = self._read()
            if low <= book.get(name, 0) <= high:
                return book[name]
            used = set(book.values())
            port = next((p for p in range(low, high + 1) if p not in used), None)
            if port is None:
                raise RuntimeError(f"No free port left in {low}-{high}: widen the range in Settings > Publication.")
            book[name] = port
            self.file.parent.mkdir(parents=True, exist_ok=True)
            self.file.write_text(json.dumps(book, indent=2) + "\n", encoding="utf-8")
            return port

    def release(self, name: str) -> None:
        with self.lock:
            book = self._read()
            if book.pop(name, None) is not None:
                self.file.write_text(json.dumps(book, indent=2) + "\n", encoding="utf-8")
