"""Shared fixtures and black-box HTTP client for Stage 2 exposure tests."""
from __future__ import annotations

import json
import os
import pathlib
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass
from typing import Any

import pytest


REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
CRASH_PROBE_PATH = REPO_ROOT / "mandates" / "tools" / "crash_parallel_probe.py"


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--base-url",
        action="store",
        default=os.environ.get("BASE_URL") or os.environ.get("EXPOSURE_BASE_URL") or "http://127.0.0.1:8080",
        help="Base URL of the running Stage 1 exposure service.",
    )
    parser.addoption(
        "--restart-cmd",
        action="store",
        default=os.environ.get("RESTART_CMD") or os.environ.get("EXPOSURE_RESTART_CMD") or "",
        help="Shell command to abruptly restart the service for crash-persistence tests.",
    )
    parser.addoption(
        "--stage1-url",
        action="store",
        default=os.environ.get("STAGE1_BASE_URL") or "",
        help="Optional base URL of a running Stage 1 service for Stage 1->2 upgrade tests.",
    )


@dataclass
class HttpResponse:
    status: int
    raw: bytes
    headers: dict[str, str]

    @property
    def text(self) -> str:
        return self.raw.decode("utf-8", errors="replace")

    def json(self) -> Any:
        return json.loads(self.text)


class ExposureClient:
    """Thin stdlib HTTP client treating the service strictly as a black box."""

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")

    def request(
        self,
        method: str,
        path: str,
        *,
        token: str | None = None,
        auth_header: str | None = None,
        json_body: Any = ...,
        raw_body: bytes | None = None,
        idempotency_key: str | None = ...,
        headers: dict[str, str] | None = None,
        query: dict[str, Any] | None = None,
        timeout: float = 5.0,
    ) -> HttpResponse:
        url = f"{self.base_url}{path}"
        if query:
            qs = urllib.parse.urlencode({k: v for k, v in query.items() if v is not None})
            if qs:
                url = f"{url}?{qs}"

        req_headers: dict[str, str] = {}
        if headers:
            req_headers.update(headers)
        if auth_header is not None:
            req_headers["Authorization"] = auth_header
        elif token is not None:
            req_headers["Authorization"] = f"Bearer {token}"

        if idempotency_key is ...:
            if method.upper() == "POST" and not path.startswith("/_test/"):
                req_headers["Idempotency-Key"] = f"key-{uuid.uuid4().hex}"
        elif idempotency_key is not None:
            req_headers["Idempotency-Key"] = idempotency_key

        body_bytes: bytes | None = None
        if raw_body is not None:
            body_bytes = raw_body
            req_headers.setdefault("Content-Type", "application/json")
        elif json_body is not ...:
            body_bytes = json.dumps(json_body).encode("utf-8")
            req_headers.setdefault("Content-Type", "application/json")

        req = urllib.request.Request(url, data=body_bytes, method=method.upper())
        for k, v in req_headers.items():
            req.add_header(k, v)

        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return HttpResponse(
                    status=resp.status,
                    raw=resp.read(),
                    headers={k.lower(): v for k, v in resp.headers.items()},
                )
        except urllib.error.HTTPError as exc:
            return HttpResponse(
                status=exc.code,
                raw=exc.read() if exc.fp else b"",
                headers={k.lower(): v for k, v in exc.headers.items()} if exc.headers else {},
            )


def assert_error(resp: HttpResponse, status: int, code: str) -> dict[str, Any]:
    assert resp.status == status, f"Expected HTTP {status}, got {resp.status}: {resp.text}"
    payload = resp.json()
    assert isinstance(payload, dict) and "error" in payload, f"Invalid error payload: {payload}"
    err = payload["error"]
    assert isinstance(err, dict)
    assert err.get("code") == code, f"Expected error code {code!r}, got {err!r}"
    assert isinstance(err.get("message"), str) and len(err["message"]) > 0
    return payload


def default_topology() -> dict[str, Any]:
    return {
        "teams": [
            {"team_id": "t1", "token": "tok-t1"},
            {"team_id": "t2", "token": "tok-t2"},
        ],
        "deployments": [
            {"deployment_id": "d1", "team_id": "t1", "criticality": 3, "windows": [0, 3]},
            {"deployment_id": "d2", "team_id": "t1", "criticality": 5, "windows": [1, 4]},
            {"deployment_id": "d3", "team_id": "t2", "criticality": 2, "windows": [0, 6]},
        ],
        "feed_token": "tok-feed",
        "scanner_token": "tok-scanner",
        "ops_token": "tok-ops",
    }


@pytest.fixture(scope="session")
def base_url(request: pytest.FixtureRequest) -> str:
    return str(request.config.getoption("--base-url")).rstrip("/")


@pytest.fixture(scope="session")
def restart_cmd(request: pytest.FixtureRequest) -> str:
    return str(request.config.getoption("--restart-cmd")).strip()


@pytest.fixture(scope="session")
def stage1_url(request: pytest.FixtureRequest) -> str:
    return str(request.config.getoption("--stage1-url")).strip().rstrip("/")


@pytest.fixture(scope="session")
def client(base_url: str) -> ExposureClient:
    return ExposureClient(base_url)


@pytest.fixture()
def reset_state(client: ExposureClient) -> dict[str, Any]:
    topo = default_topology()
    resp = client.request("POST", "/_test/reset", json_body=topo, timeout=10.0)
    assert resp.status == 204, f"Reset failed: {resp.status} {resp.text}"
    return topo
