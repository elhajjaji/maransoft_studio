"""Live check: sign-in race detection, OpenAPI discovery, and the fix-loop guard."""

from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "studio"))

import developer  # noqa: E402
import livecheck  # noqa: E402

SPEC = {
    "paths": {
        "/api/auth/login": {
            "post": {"requestBody": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Login"}}}}}
        },
        "/api/auth/me": {"get": {}},
    },
    "components": {"schemas": {"Login": {"properties": {"username": {}, "password": {}}}}},
}


def serve(race: bool):  # type: ignore[no-untyped-def]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_a: object) -> None:
            pass

        def do_POST(self) -> None:
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            self.send_response(200)
            self.send_header("Set-Cookie", "sid=1; Path=/")
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b"{}")

        def do_GET(self) -> None:
            self.send_response(401 if race else 200)  # race: the session is not readable yet
            self.end_headers()
            self.wfile.write(b"{}")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def test_find_sign_in_and_me() -> None:
    assert livecheck.find_sign_in(SPEC) == ("/api/auth/login", "application/json", ["username", "password"])
    assert livecheck.find_me(SPEC) == "/api/auth/me"
    assert livecheck.find_sign_in({"paths": {}}) is None


def test_sign_in_race_is_reported() -> None:
    server = serve(race=True)
    try:
        notes: list[str] = []
        problems = livecheck.check_sign_in(f"http://127.0.0.1:{server.server_port}", SPEC, notes)
    finally:
        server.shutdown()
    assert len(problems) == 1 and "20 times out of 20" in problems[0]


def test_sign_in_ok() -> None:
    server = serve(race=False)
    try:
        notes: list[str] = []
        problems = livecheck.check_sign_in(f"http://127.0.0.1:{server.server_port}", SPEC, notes)
    finally:
        server.shutdown()
    assert problems == [] and notes


def test_no_sign_in_route_is_not_a_failure() -> None:
    notes: list[str] = []
    assert livecheck.check_sign_in("http://127.0.0.1:1", {"paths": {}}, notes) == []
    assert "not checked" in notes[0]


def test_failure_signature_ignores_numbers() -> None:
    a = "FAILED tests/test_x.py::t - assert 3 == 4 (0.12s) at 0x7f12ab"
    b = "FAILED tests/test_x.py::t - assert 9 == 8 (1.50s) at 0x1a2b3c"
    assert developer.failure_signature(a) == developer.failure_signature(b)
    assert developer.failure_signature(a) != developer.failure_signature("mypy: error: missing type")


def test_failure_text_lists_problems() -> None:
    report = livecheck.LiveReport(False, problems=["smoke: GET /x: HTTP 500"])
    assert "HTTP 500" in livecheck.failure_text(report)


def test_cache_check_flags_missing_no_cache() -> None:
    class Plain(BaseHTTPRequestHandler):
        def log_message(self, *_a: object) -> None:
            pass

        def do_GET(self) -> None:
            body = b'<html><script src="/js/app.js"></script></html>'
            self.send_response(200)
            if self.path == "/js/app.js":
                self.send_header("Cache-Control", "no-cache")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Plain)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        problems = livecheck.check_cache(f"http://127.0.0.1:{server.server_port}", [])
    finally:
        server.shutdown()
    assert len(problems) == 1 and problems[0].startswith("cache: / is served")
