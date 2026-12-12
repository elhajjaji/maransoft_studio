#!/usr/bin/env python3
"""Deploys the application with Docker Compose, then checks that it answers (smoke test).

Usage :
    python deploy.py [--root PROJECT] [--port 8000] [--json]   # builds, starts, waits for /health, tests
    python deploy.py --smoke-only --url http://127.0.0.1:8000  # tests an already deployed instance
    python deploy.py --down                                     # stops and removes the containers

Smoke test: /health, home page, /openapi.json, then every GET route of the API without path
parameters (read from OpenAPI) must answer 2xx. Result in `.harness/last_deploy.json`.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness_lib import HARNESS_DIR, docker_name, load_config, utf8_stdio  # noqa: E402

LAST_DEPLOY = "last_deploy.json"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@dataclass
class Check:
    name: str
    ok: bool
    status: int | None
    ms: int
    detail: str = ""


@dataclass
class DeployReport:
    ok: bool
    url: str
    project: str
    seconds: float
    checks: list[Check] = field(default_factory=list)
    error: str = ""


# Ports chosen by a deployment not started yet: two simultaneous deployments (Studio) do not take the same one.
_RESERVED: set[int] = set()
_RESERVED_LOCK = threading.Lock()


def free_port(preferred: int) -> int:
    with _RESERVED_LOCK:
        port = _free_port(preferred, _RESERVED)
        _RESERVED.add(port)
        return port


def _port_is_free(port: int) -> bool:
    """Nothing answers on the port and it can be bound on every interface.

    On Windows, binding 127.0.0.1 succeeds even when Docker already publishes the port on 0.0.0.0:
    the connection test and the 0.0.0.0 bind catch that case.
    """
    with socket.socket() as probe:
        probe.settimeout(0.3)
        if probe.connect_ex(("127.0.0.1", port)) == 0:
            return False
    for host in ("127.0.0.1", "0.0.0.0"):  # noqa: S104 - probe only, closed at once
        with socket.socket() as sock:
            try:
                sock.bind((host, port))
            except OSError:
                return False
    return True


def _free_port(preferred: int, reserved: set[int]) -> int:
    for port in range(preferred, preferred + 50):
        if port in reserved:
            continue
        if _port_is_free(port):
            return port
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def previous_port(root: Path) -> int | None:
    """Port of THIS project's last deployment if it is still running: a redeployment reuses it."""
    try:
        data = json.loads((root / ".harness" / LAST_DEPLOY).read_text(encoding="utf-8"))
        port = int(str(data.get("url", "")).rstrip("/").rsplit(":", 1)[1])
    except (OSError, ValueError, IndexError, AttributeError):
        return None
    docker = shutil.which("docker")
    if not docker or data.get("project") != project_name(root):
        return None
    try:
        running = subprocess.run(  # noqa: S603 - resolved executable, fixed arguments
            [docker, "compose", "-p", project_name(root), "ps", "-q"],
            cwd=root, capture_output=True, text=True, timeout=30, check=False, creationflags=NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return port if running.returncode == 0 and running.stdout.strip() else None


def project_name(root: Path) -> str:
    """Compose project name: "<docker_prefix>-<folder>" if .harness/config.json defines a prefix."""
    # "ael_gestion_frais" → "ael-gestion-frais": same identifier as the Studio (app_slug).
    slug = "".join(c if c.isalnum() or c == "-" else "-" for c in root.name.lower()).strip("-") or "app"
    return docker_name(slug, load_config(root).get("docker_prefix"))


def compose(
    root: Path, args: list[str], log: Callable[[str], None], env: dict[str, str] | None = None, timeout: int = 1200
) -> int:
    docker = shutil.which("docker")
    if not docker:
        raise RuntimeError("Docker is not installed.")
    cmd = [docker, "compose", "-p", project_name(root), *args]
    log("$ docker " + " ".join(cmd[1:]))
    proc = subprocess.Popen(  # noqa: S603 - resolved executable, fixed arguments
        cmd,
        cwd=root,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, **(env or {})},
        creationflags=NO_WINDOW,
    )
    timer = threading.Timer(timeout, proc.kill)
    timer.start()
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            log(line.rstrip())
        return proc.wait()
    finally:
        timer.cancel()


def fetch(url: str, timeout: float = 5, host: str | None = None) -> tuple[int, bytes, int]:
    """GET; `host` forces the Host header (testing an application through the server-mode proxy)."""
    start = time.perf_counter()
    request = urllib.request.Request(url, headers={"Host": host} if host else {})  # noqa: S310 - URL built here
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:  # noqa: S310 - local URL built here
            return resp.status, resp.read(), int((time.perf_counter() - start) * 1000)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), int((time.perf_counter() - start) * 1000)


def wait_healthy(url: str, timeout: int = 120, host: str | None = None) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if fetch(url.rstrip("/") + "/health", 2, host)[0] == 200:
                return True
        except OSError:
            pass
        time.sleep(1)
    return False


def smoke(url: str, host: str | None = None) -> list[Check]:
    base = url.rstrip("/")
    checks: list[Check] = []

    def check(name: str, path: str, expect: Callable[[int, bytes], str | None]) -> bytes:
        try:
            status, body, ms = fetch(base + path, host=host)
        except OSError as exc:
            checks.append(Check(name, False, None, 0, str(exc)))
            return b""
        problem = expect(status, body)
        checks.append(Check(name, problem is None, status, ms, problem or ""))
        return body

    def ok_2xx(status: int, _body: bytes) -> str | None:
        return None if 200 <= status < 300 else f"HTTP {status}"

    check("Health GET /health", "/health", lambda s, b: None if s == 200 and b"ok" in b else f"HTTP {s} {b[:80]!r}")
    check("Interface GET /", "/", lambda s, b: None if s == 200 and b"<title>" in b else f"HTTP {s}, page without <title>")
    raw = check("Contract GET /openapi.json", "/openapi.json", ok_2xx)
    try:
        spec = json.loads(raw or b"{}")
    except ValueError:
        spec = {}
    def answered(status: int, _body: bytes) -> str | None:  # protected route: refusing without identity is the right answer
        return None if 200 <= status < 300 or status in (401, 403) else f"HTTP {status}"

    for path, methods in sorted(spec.get("paths", {}).items()):
        get = methods.get("get") if isinstance(methods, dict) else None
        if get is None or "{" in path or path == "/health":
            continue
        params = [*(methods.get("parameters") or []), *(get.get("parameters") or [])]
        if any(isinstance(p, dict) and p.get("required") for p in params):
            continue  # required parameters: a bare call says nothing about the route's health
        check(f"API GET {path}", path, answered)
    return checks


def save(root: Path, report: DeployReport) -> None:
    target = root / HARNESS_DIR / LAST_DEPLOY
    if target.parent.is_dir():
        target.write_text(json.dumps(asdict(report), ensure_ascii=False, indent=2), encoding="utf-8")


def deploy(root: Path, port: int = 8000, log: Callable[[str], None] = print) -> DeployReport:
    start = time.monotonic()
    report = DeployReport(False, "", "", 0)
    try:
        report.project = project_name(root)
    except ValueError as exc:
        report.error = f"{exc}: fix the docker_prefix key in .harness/config.json."
        return report
    if not any((root / name).exists() for name in ("docker-compose.yml", "compose.yaml", "compose.yml")):
        report.error = "No docker-compose.yml file in the project."
        return report
    chosen = previous_port(root) or free_port(port)
    report.url = f"http://127.0.0.1:{chosen}/"
    try:
        up = compose(root, ["up", "-d", "--build", "--wait", "--wait-timeout", "180"], log, {"APP_PORT": str(chosen)})
        with _RESERVED_LOCK:  # now held by Docker (or free if the failure released it)
            _RESERVED.discard(chosen)
        if up != 0:
            report.error = "docker compose up failed: see the log."
        elif not wait_healthy(report.url):
            report.error = "The application does not answer on /health."
        else:
            report.checks = smoke(report.url)
            report.ok = all(c.ok for c in report.checks)
            if not report.ok:
                report.error = "Smoke test failing: " + ", ".join(c.name for c in report.checks if not c.ok)
    except (RuntimeError, OSError) as exc:
        report.error = str(exc)
    report.seconds = round(time.monotonic() - start, 1)
    save(root, report)
    return report


def format_deploy(report: DeployReport) -> str:
    head = f"Deployment {'OK' if report.ok else 'FAILED'}: {report.url or '-'} (project {report.project}, {report.seconds} s)"
    lines = [head]
    for c in report.checks:
        lines.append(f"  {'OK  ' if c.ok else 'FAIL'} {c.name:<36} {c.status or '-':>4} {c.ms:>5} ms {c.detail}")
    if report.error:
        lines.append(f"  {report.error}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    utf8_stdio()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--port", type=int, default=8000, help="desired port (otherwise the next free one)")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--down", action="store_true", help="stops and removes the containers")
    parser.add_argument("--smoke-only", action="store_true", help="teste seulement --url")
    parser.add_argument("--url", default="http://127.0.0.1:8000/")
    args = parser.parse_args(argv)
    root = args.root.resolve()

    if args.down:
        try:
            return compose(root, ["down", "--remove-orphans"], print)
        except (RuntimeError, ValueError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
    if args.smoke_only:
        report = DeployReport(False, args.url, project_name(root), 0, checks=smoke(args.url))
        report.ok = bool(report.checks) and all(c.ok for c in report.checks)
    else:
        report = deploy(root, args.port, log=(lambda _line: None) if args.json else print)
    print(json.dumps(asdict(report), ensure_ascii=False, indent=2) if args.json else format_deploy(report))
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
