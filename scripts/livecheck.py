#!/usr/bin/env python3
"""Starts the application for real (uvicorn, temporary data) and checks that it works: the checks that ruff, mypy and
pytest cannot make.

Usage:
    python livecheck.py [--root PROJECT] [--json]

What it checks, in this order (the errors are meant to be sent back to the Developer agent):
  1. the process starts and /health answers (otherwise: the end of the server log);
  2. the deployment smoke test (home page with a title, /openapi.json, every GET route without parameters);
  2b. the interface must be served with `Cache-Control: no-cache` (otherwise browsers keep the old version);
  3. sign-in: the sign-in route found in OpenAPI, then `/me` right after each of 20 sign-ins (the session must be
     readable at once: a session saved after the response makes the browser's next request fail with 401);
  4. the browser, if Playwright is installed: the home page and the sign-in must raise no JavaScript error nor
     HTTP 5xx response;
  5. the server log must hold no traceback after all that.
"""

from __future__ import annotations

import argparse
import http.cookiejar
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import deploy  # noqa: E402

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
ADMIN_LOGIN, ADMIN_PASSWORD = "admin", "admin2026!"  # development defaults required by the build prompt
SIGN_IN_ROUNDS = 20
USER_FIELDS = ("username", "login", "user", "email", "identifiant")
PASSWORD_FIELDS = ("password", "motdepasse", "mot_de_passe", "pass", "passwd")
IGNORED_ERRORS = ("favicon", "/apple-touch-icon", "DevTools")

Log = Callable[[str], None]


@dataclass
class LiveReport:
    ok: bool
    url: str = ""
    seconds: float = 0.0
    problems: list[str] = field(default_factory=list)  # what the agent must fix
    notes: list[str] = field(default_factory=list)  # what was checked or skipped (not a failure)
    server_log: str = ""


def package_name(root: Path) -> str | None:
    """Python package of the application: the folder of src/ holding main.py."""
    for main in sorted((root / "src").glob("*/main.py")):
        return main.parent.name
    return None


def _request(
    opener: urllib.request.OpenerDirector, url: str, data: bytes | None = None, headers: dict[str, str] | None = None
) -> tuple[int, bytes]:
    request = urllib.request.Request(url, data=data, headers=headers or {})  # noqa: S310 - local URL built here
    try:
        with opener.open(request, timeout=10) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def _resolve(spec: dict[str, Any], node: Any) -> Any:
    """Follows a local `$ref` ("#/components/schemas/X")."""
    while isinstance(node, dict) and "$ref" in node:
        target: Any = spec
        for part in str(node["$ref"]).lstrip("#/").split("/"):
            target = target.get(part, {}) if isinstance(target, dict) else {}
        node = target
    return node


def find_sign_in(spec: dict[str, Any]) -> tuple[str, str, list[str]] | None:
    """(path, content type, field names) of the POST sign-in route, if the contract has one."""
    for path, methods in sorted(spec.get("paths", {}).items(), key=lambda kv: ("login" not in kv[0], kv[0])):
        post = methods.get("post") if isinstance(methods, dict) else None
        if not post or not re.search(r"log-?in|sign-?in|session|token|auth", path, re.I):
            continue
        content = (_resolve(spec, post.get("requestBody")) or {}).get("content", {})
        for ctype in ("application/json", "application/x-www-form-urlencoded"):
            if ctype in content:
                schema = _resolve(spec, content[ctype].get("schema"))
                names = list((schema or {}).get("properties", {}))
                if any(n.lower() in PASSWORD_FIELDS for n in names):
                    return path, ctype, names
    return None


def find_me(spec: dict[str, Any]) -> str | None:
    for path, methods in sorted(spec.get("paths", {}).items()):
        if isinstance(methods, dict) and "get" in methods and re.search(r"/(me|whoami|current-user|session)$", path, re.I):
            return path
    return None


def check_sign_in(base: str, spec: dict[str, Any], notes: list[str]) -> list[str]:
    """Signs in 20 times and reads the identity at once each time (the session race)."""
    found = find_sign_in(spec)
    if not found:
        notes.append("sign-in: no POST sign-in route in /openapi.json, not checked")
        return []
    path, ctype, names = found
    me = find_me(spec)
    user_key = next((n for n in names if n.lower() in USER_FIELDS), "username")
    pass_key = next(n for n in names if n.lower() in PASSWORD_FIELDS)
    values = {user_key: ADMIN_LOGIN, pass_key: ADMIN_PASSWORD}
    if ctype == "application/json":
        body, headers = json.dumps(values).encode(), {"Content-Type": ctype}
    else:
        body, headers = urllib.parse.urlencode(values).encode(), {"Content-Type": ctype}
    problems: list[str] = []
    refused = early = 0
    for _ in range(SIGN_IN_ROUNDS):
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        try:
            status, payload = _request(opener, base + path, body, headers)
        except OSError as exc:
            return [f"sign-in: POST {path} unreachable ({exc})"]
        if not 200 <= status < 300:
            refused += 1
            if refused == 1:
                problems.append(
                    f"sign-in: POST {path} with {ADMIN_LOGIN}/{ADMIN_PASSWORD} answers HTTP {status} {payload[:160]!r} "
                    "(the administrator account must exist at first start with these development defaults)"
                )
            continue
        if not me:
            continue
        try:
            token = json.loads(payload).get("access_token")
        except (ValueError, AttributeError):
            token = None
        extra = {"Authorization": f"Bearer {token}"} if token else {}
        auth_status, _ = _request(opener, base + me, None, extra)
        if auth_status != 200:
            early += 1
    if early:
        problems.append(
            f"sign-in: GET {me} right after POST {path} answered 401/other {early} times out of {SIGN_IN_ROUNDS} "
            "(session or token not readable immediately: commit the session BEFORE the response is sent)"
        )
    if not problems:
        notes.append(f"sign-in: {SIGN_IN_ROUNDS} sign-ins, identity read at once ({me or 'no /me route'})")
    return problems


def check_cache(base: str, notes: list[str]) -> list[str]:
    """The home page and the scripts it loads must be revalidated by the browser."""
    try:
        status, body = _request(urllib.request.build_opener(), base + "/")
    except OSError:
        return []
    paths = ["/", *dict.fromkeys(re.findall(r"""(?:src|href)=["'](/[^"'#?]+\.(?:js|css))""", body.decode("utf-8", "replace")))]
    problems = []
    for path in paths[:4]:
        try:
            with urllib.request.urlopen(base + path, timeout=10) as resp:  # noqa: S310 - local URL built here
                header = resp.headers.get("Cache-Control", "")
        except OSError:
            continue
        if "no-cache" not in header and "no-store" not in header:
            problems.append(
                f"cache: {path} is served without `Cache-Control: no-cache` (header: {header or 'none'}): browsers keep "
                "the old version after an update. Mount the interface with a StaticFiles subclass that sets it "
                "(see web_cache.py in the template)"
            )
            break
    if not problems and status == 200:
        notes.append("cache: interface revalidated by the browser (no-cache)")
    return problems


def check_browser(base: str, notes: list[str]) -> list[str]:
    """Home page, then sign-in through the form, in a real browser: JavaScript errors and HTTP 5xx."""
    try:
        from playwright.sync_api import sync_playwright  # noqa: PLC0415 - optional dependency
    except ImportError:
        notes.append("browser: Playwright not installed, not checked")
        return []
    errors: list[str] = []

    def keep(text: str) -> None:
        if not any(skip in text for skip in IGNORED_ERRORS) and text not in errors and len(errors) < 8:
            errors.append(text[:300])

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            page.on("pageerror", lambda exc: keep(f"JavaScript error: {exc}"))
            page.on("console", lambda msg: msg.type == "error" and keep(f"console: {msg.text}"))
            page.on("response", lambda res: res.status >= 500 and keep(f"HTTP {res.status} on {res.url}"))
            page.goto(base + "/", wait_until="networkidle", timeout=20000)
            password = page.locator("input[type=password]").first
            if password.count():
                page.locator("input:not([type=password]):not([type=hidden]):not([type=checkbox])").first.fill(ADMIN_LOGIN)
                password.fill(ADMIN_PASSWORD)
                password.press("Enter")
                page.wait_for_timeout(2500)
                notes.append("browser: home page and sign-in through the form")
            else:
                notes.append("browser: home page (no sign-in form found)")
            browser.close()
    except Exception as exc:  # noqa: BLE001 - a browser that cannot start must not fail the build
        notes.append(f"browser: not checked ({type(exc).__name__}: {str(exc)[:120]})")
        return []
    return [f"browser: {line}" for line in errors]


def _start(root: Path, package: str, port: int, data: Path, logfile: Path) -> subprocess.Popen[bytes]:
    env = {k: v for k, v in os.environ.items() if k not in {"VIRTUAL_ENV", "PYTHONHOME", "PYTHONPATH"}}
    env.update(
        APP_ENVIRONMENT="dev", APP_DEMO_DATA="true", APP_DB_PATH=str(data / "app.db"), APP_DATABASE_PATH=str(data / "app.db"), APP_DATA_DIR=str(data),
        DATABASE_URL="", PYTHONUTF8="1", PYTHONIOENCODING="utf-8", UV_NO_PROGRESS="1",
    )  # fmt: skip
    uv = shutil.which("uv") or "uv"
    out = logfile.open("wb")
    return subprocess.Popen(  # noqa: S603 - resolved executable, fixed arguments
        [uv, "run", "--frozen", "uvicorn", f"{package}.main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=root, stdout=out, stderr=subprocess.STDOUT, env=env, creationflags=NO_WINDOW,
    )


def _stop(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is None:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, check=False, creationflags=NO_WINDOW)  # noqa: S603, S607
        proc.kill()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass


def _tail(path: Path, lines: int = 40) -> str:
    try:
        return "\n".join(path.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:])
    except OSError:
        return ""


def live_check(root: Path, log: Log | None = None, startup: int = 60) -> LiveReport:
    """Starts the application on a free port, runs the checks, stops it. Never raises."""
    log = log or (lambda _line: None)
    begin = time.monotonic()
    package = package_name(root)
    if not package:
        return LiveReport(True, notes=["live check: no src/<package>/main.py, not checked"])
    if not shutil.which("uv"):
        return LiveReport(True, notes=["live check: uv missing, not checked"])
    port = deploy.free_port(18000)
    base = f"http://127.0.0.1:{port}"
    report = LiveReport(True, url=base)
    with tempfile.TemporaryDirectory(prefix="utilsparc-live-") as tmp:
        logfile = Path(tmp) / "server.log"
        proc = _start(root, package, port, Path(tmp), logfile)
        try:
            log(f"$ uvicorn {package}.main:app --port {port} (temporary data)")
            deadline = time.monotonic() + startup
            healthy = False
            while time.monotonic() < deadline and proc.poll() is None:
                if deploy.wait_healthy(base, 2):
                    healthy = True
                    break
            if not healthy:
                state = f"stopped with code {proc.returncode}" if proc.poll() is not None else f"no answer after {startup} s"
                report.problems.append(f"startup: the application does not start ({state}). End of the log:\n{_tail(logfile)}")
            else:
                for check in deploy.smoke(base):
                    if not check.ok:
                        report.problems.append(f"smoke: {check.name}: {check.detail}")
                try:
                    spec = json.loads(deploy.fetch(base + "/openapi.json")[1] or b"{}")
                except (OSError, ValueError):
                    spec = {}
                report.problems += check_cache(base, report.notes)
                report.problems += check_sign_in(base, spec, report.notes)
                report.problems += check_browser(base, report.notes)
                time.sleep(0.3)
                text = _tail(logfile, 400)
                if "Traceback (most recent call last)" in text:
                    report.problems.append(f"server log: exception raised while checking:\n{_tail(logfile, 40)}")
        finally:
            _stop(proc)
        report.server_log = _tail(logfile, 20) if report.problems else ""
    report.ok = not report.problems
    report.seconds = round(time.monotonic() - begin, 1)
    for note in report.notes:
        log(f"  {note}")
    return report


def failure_text(report: LiveReport) -> str:
    """What is sent back to the agent: the problems, short and one per paragraph."""
    return "## The application, started for real, misbehaves\n\n" + "\n\n".join(p[:1800] for p in report.problems)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", default=".")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    report = live_check(Path(args.root).resolve(), print)
    if args.json:
        print(json.dumps(report.__dict__, ensure_ascii=False, indent=2))
    elif not report.ok:
        print(failure_text(report))
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
