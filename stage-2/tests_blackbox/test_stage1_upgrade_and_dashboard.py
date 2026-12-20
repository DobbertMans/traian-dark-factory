"""Black-box tests for Stage 1 -> Stage 2 upgrade (export/import), Stage 2 restart persistence, and GET /dashboard."""
from __future__ import annotations

import contextlib
import html.parser
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.parse
from typing import Any, Iterator

import pytest

from conftest import CRASH_PROBE_PATH, ExposureClient, REPO_ROOT, assert_error, default_topology


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_healthy(url: str, timeout: float = 20.0) -> bool:
    c = ExposureClient(url)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if c.request("GET", "/health", timeout=1.0).status == 200:
                return True
        except Exception:
            pass
        time.sleep(0.2)
    return False


@contextlib.contextmanager
def _stage1_service(stage1_url: str) -> Iterator[str]:
    if stage1_url:
        assert _wait_healthy(stage1_url, timeout=10.0), f"Stage 1 service at {stage1_url} not healthy"
        yield stage1_url
        return

    stage1_dir = REPO_ROOT / "stage-1"
    if not stage1_dir.is_dir():
        pytest.skip("Set --stage1-url or STAGE1_BASE_URL (stage-1 directory not found).")

    # Option 1: spawn uvicorn in stage-1/ if fastapi + uvicorn are available in current python
    has_uvicorn = subprocess.run(
        [sys.executable, "-c", "import fastapi, uvicorn"],
        capture_output=True, check=False,
    ).returncode == 0
    if has_uvicorn:
        port = _free_port()
        with tempfile.TemporaryDirectory() as tmpdir:
            env = dict(os.environ)
            env["DATA_DIR"] = tmpdir
            env["PORT"] = str(port)
            proc = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port), "--workers", "1"],
                cwd=str(stage1_dir),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            try:
                url = f"http://127.0.0.1:{port}"
                if not _wait_healthy(url, timeout=15.0):
                    pytest.skip("Could not start local Stage 1 uvicorn server.")
                yield url
                return
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()

    # Option 2: docker fallback if docker is available
    has_docker = subprocess.run(["docker", "info"], capture_output=True, check=False).returncode == 0
    if has_docker and (stage1_dir / "Dockerfile").is_file():
        tag = f"exposure-stage1-test-{os.getpid()}"
        build = subprocess.run(["docker", "build", "-q", "-t", tag, str(stage1_dir)], capture_output=True, text=True, check=False)
        if build.returncode == 0:
            port = _free_port()
            cname = f"{tag}-{port}"
            run = subprocess.run(
                ["docker", "run", "-d", "--rm", "--name", cname, "-e", f"PORT={port}", "-p", f"127.0.0.1:{port}:{port}", tag],
                capture_output=True, text=True, check=False,
            )
            if run.returncode == 0:
                try:
                    url = f"http://127.0.0.1:{port}"
                    if _wait_healthy(url, timeout=25.0):
                        yield url
                        return
                finally:
                    subprocess.run(["docker", "rm", "-f", cname], capture_output=True, check=False)

    pytest.skip("Set --stage1-url / STAGE1_BASE_URL (neither uvicorn nor docker Stage 1 runtime was available).")


def test_stage1_export_import_upgrade_and_verbatim_idempotency(
    client: ExposureClient, stage1_url: str, reset_state: dict,
) -> None:
    """Export state from a Stage 1 service, import into Stage 2, verify 'plain' upgrade and verbatim replays."""
    with _stage1_service(stage1_url) as s1_base:
        s1 = ExposureClient(s1_base)
        topo = default_topology()
        assert s1.request("POST", "/_test/reset", json_body=topo, timeout=10.0).status == 204

        rel1 = s1.request("POST", "/releases", token="tok-feed", idempotency_key="s1-rel-1", json_body={
            "package": "libz", "version": "1.0.0", "day": 1,
        })
        assert rel1.status == 201
        rel2 = s1.request("POST", "/releases", token="tok-feed", idempotency_key="s1-rel-2", json_body={
            "package": "libz", "version": "1.2.0", "day": 1,
        })
        assert rel2.status == 201
        rel_ref = s1.request("POST", "/releases", token="tok-feed", idempotency_key="s1-ref-1", json_body={
            "package": "libz", "version": "1.0.0", "day": 1,
        })
        assert_error(rel_ref, 409, "already_released")

        adv1 = s1.request("POST", "/advisories", token="tok-feed", idempotency_key="s1-adv-1", json_body={
            "advisory_id": "A1", "package": "libz",
            "ranges": [{"introduced": "1.0.0", "fixed": "1.2.0"}],
            "severity": 90, "likelihood": 300, "day": 1,
        })
        assert adv1.status == 201
        assert s1.request("POST", "/deployments/d1/scans", token="tok-scanner", idempotency_key="s1-scan-1", json_body={
            "day": 2, "packages": [{"package": "libz", "version": "1.0.0"}],
        }).status == 200
        assert s1.request("POST", "/advisories/A1/exploited", token="tok-feed", idempotency_key="s1-exp-1", json_body={
            "day": 4,
        }).status == 200
        assert s1.request("POST", "/tokens", token="tok-ops", idempotency_key="s1-tok-1", json_body={
            "team_id": "t1", "token": "tok-t1-s1", "day": 5,
        }).status == 200
        plan1 = s1.request("POST", "/plans", token="tok-ops", idempotency_key="s1-plan-1", json_body={
            "day": 7, "slots": 2,
        })
        assert plan1.status == 201

        s1_export = s1.request("GET", "/_test/export", timeout=10.0)
        assert s1_export.status == 200

        # Import Stage 1 export into Stage 2 service
        imp = client.request("POST", "/_test/import", raw_body=s1_export.raw, timeout=10.0)
        assert imp.status == 204

        # Stage 2 queries show every Stage 1 package in 'plain'
        dep1 = client.request("GET", "/deployments/d1", token="tok-t1-s1").json()["deployment"]
        assert dep1["packages"] == [{"ecosystem": "plain", "package": "libz", "version": "1.0.0"}]
        assert dep1["last_scan_day"] == 2
        assert client.request("GET", "/advisories/A1", token="tok-ops").json()["advisory"]["ecosystem"] == "plain"

        exps = client.request("GET", "/exposures", token="tok-ops").json()["exposures"]
        assert len(exps) == 1
        assert exps[0]["ecosystem"] == "plain"
        assert exps[0]["opened_day"] == 2 and exps[0]["fix_by"] == 9 and exps[0]["exploited"] is True

        summary = client.request("GET", "/summary", token="tok-ops").json()
        assert summary["day"] == 7 and summary["open_exposures"] == 1

        # Old token remains invalid & taken
        assert_error(client.request("GET", "/deployments/d1", token="tok-t1"), 401, "unauthenticated")
        assert_error(
            client.request("POST", "/tokens", token="tok-ops", json_body={"team_id": "t1", "token": "tok-t1", "day": 7}),
            409, "token_taken",
        )

        # Prior Stage 1 completed responses are repeated VERBATIM as they were (no ecosystem injected)
        rep_rel = client.request("POST", "/releases", token="tok-feed", idempotency_key="s1-rel-1", json_body={
            "package": "libz", "version": "1.0.0", "day": 1,
        })
        assert rep_rel.status == 201 and rep_rel.json() == rel1.json()

        rep_plan = client.request("POST", "/plans", token="tok-ops", idempotency_key="s1-plan-1", json_body={
            "day": 7, "slots": 2,
        })
        assert rep_plan.status == 201 and rep_plan.json() == plan1.json()

        rep_ref = client.request("POST", "/releases", token="tok-feed", idempotency_key="s1-ref-1", json_body={
            "package": "libz", "version": "1.0.0", "day": 1,
        })
        assert rep_ref.status == 409 and rep_ref.json() == rel_ref.json()

        # Quarter continues seamlessly from day 7 into Stage 2 features
        assert_error(
            client.request("POST", "/releases", token="tok-feed", json_body={"ecosystem": "heron", "package": "libz", "version": "1.0", "day": 6}),
            409, "stale_time",
        )
        assert_error(
            client.request("POST", "/plans", token="tok-ops", json_body={"day": 7, "slots": 1}),
            409, "already_planned",
        )
        # Can yank the imported plain release and freeze d1, and add heron packages
        yk = client.request("POST", "/yanks", token="tok-feed", json_body={"package": "libz", "version": "1.2.0", "day": 8})
        assert yk.status == 200 and yk.json()["yank"]["ecosystem"] == "plain"
        assert client.request("POST", "/freezes", token="tok-t1-s1", json_body={"deployment_id": "d1", "from": 10, "until": 10, "day": 8}).status == 201
        assert client.request("POST", "/releases", token="tok-feed", json_body={"ecosystem": "heron", "package": "libz", "version": "1.0", "day": 10}).status == 201
        assert client.request("GET", "/summary", token="tok-ops").json() == {
            "day": 10, "open_exposures": 1, "overdue": 1, "exploited_open": 1, "risk": 3 * 90 * 50,
        }


def test_stage2_restart_persistence_preserves_yanks_freezes_and_ecosystems(
    client: ExposureClient, base_url: str, restart_cmd: str, reset_state: dict,
) -> None:
    if not restart_cmd:
        pytest.skip("Set --restart-cmd or EXPOSURE_RESTART_CMD to verify Stage 2 restart persistence.")

    assert client.request("POST", "/releases", token="tok-feed", json_body={"ecosystem": "heron", "package": "libz", "version": "1.0", "day": 1}).status == 201
    assert client.request("POST", "/releases", token="tok-feed", json_body={"ecosystem": "heron", "package": "libz", "version": "2.0", "day": 1}).status == 201
    assert client.request("POST", "/releases", token="tok-feed", json_body={"ecosystem": "heron", "package": "libz", "version": "2.1", "day": 1}).status == 201
    assert client.request("POST", "/yanks", token="tok-feed", idempotency_key="rst2-yank", json_body={"ecosystem": "heron", "package": "libz", "version": "2.0.0", "day": 2}).status == 200
    assert client.request("POST", "/advisories", token="tok-feed", json_body={
        "advisory_id": "A-H", "ecosystem": "heron", "package": "libz",
        "ranges": [{"introduced": "1.0", "fixed": "2.0"}],
        "severity": 80, "likelihood": 100, "day": 2,
    }).status == 201
    assert client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
        "day": 3, "packages": [{"ecosystem": "heron", "package": "libz", "version": "0!1.0.0"}],
    }).status == 200
    assert client.request("POST", "/freezes", token="tok-t1", idempotency_key="rst2-fr", json_body={
        "deployment_id": "d1", "from": 7, "until": 7, "day": 3,
    }).status == 201

    proc = subprocess.run(
        [
            sys.executable, str(CRASH_PROBE_PATH), "restart",
            "--health-url", f"{base_url}/health",
            "--state-url", f"{base_url}/_test/export",
            "--restart-cmd", restart_cmd,
        ],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, f"crash_parallel_probe restart failed: {proc.stdout} {proc.stderr}"

    # Verify non-canonical scan version text, yank, freeze, and idempotency survive restart
    dep1 = client.request("GET", "/deployments/d1", token="tok-t1").json()["deployment"]
    assert dep1["packages"] == [{"ecosystem": "heron", "package": "libz", "version": "0!1.0.0"}]
    assert_error(
        client.request("POST", "/yanks", token="tok-feed", json_body={"ecosystem": "heron", "package": "libz", "version": "2.0", "day": 4}),
        409, "already_yanked",
    )
    # Day 7: d1 is frozen -> 0 upgrades; day 10: d1 unfrozen -> upgrades to non-yanked 2.1!
    p7 = client.request("POST", "/plans", token="tok-ops", json_body={"day": 7, "slots": 5})
    assert p7.status == 201 and p7.json()["plan"]["upgrades"] == []
    p10 = client.request("POST", "/plans", token="tok-ops", json_body={"day": 10, "slots": 5})
    assert p10.status == 201 and p10.json()["plan"]["upgrades"] == [
        {"deployment_id": "d1", "ecosystem": "heron", "package": "libz", "version": "2.1"},
    ]


class _AssetExtractor(html.parser.HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.attr_urls: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for k, v in attrs:
            if v and k.lower() in {"src", "href", "action", "poster", "data"}:
                self.attr_urls.append(v.strip())


def test_dashboard_http_self_contained_no_external_hosts(client: ExposureClient, reset_state: dict) -> None:
    """GET /dashboard requires no auth, returns HTML, and loads zero external-host resources."""
    resp = client.request("GET", "/dashboard")
    assert resp.status == 200
    ctype = resp.headers.get("content-type", "")
    assert "html" in ctype.lower(), f"Expected text/html, got {ctype!r}"

    html_text = resp.text
    extractor = _AssetExtractor()
    extractor.feed(html_text)

    for url in extractor.attr_urls:
        lower = url.lower()
        assert not lower.startswith("http://") and not lower.startswith("https://") and not lower.startswith("//"), (
            f"External asset URL found in dashboard HTML: {url!r}"
        )
        # Verify local script/stylesheet paths are served with 200 and also have no external URLs
        if url.startswith("/") and not url.startswith("//"):
            asset = client.request("GET", url)
            assert asset.status == 200, f"Local dashboard asset {url!r} failed: {asset.status}"
            assert not re.search(r"""(?:src|href|@import|fetch)\s*\(?\s*['"]https?://""", asset.text, re.IGNORECASE), (
                f"External URL found inside local asset {url!r}"
            )


def _seed_dashboard_fleet(client: ExposureClient) -> dict[str, Any]:
    """Seed >50 exposures across all 4 ecosystems with open, overdue, and exploited+overdue states."""
    topo = {
        "teams": [{"team_id": "t1", "token": "tok-t1"}],
        "deployments": [
            {"deployment_id": f"d{i:02d}", "team_id": "t1", "criticality": (i % 5) + 1, "windows": [0, 3]}
            for i in range(1, 20)
        ],
        "feed_token": "tok-feed",
        "scanner_token": "tok-scanner",
        "ops_token": "tok-ops",
    }
    assert client.request("POST", "/_test/reset", json_body=topo, timeout=10.0).status == 204

    specs = [
        ("plain", "libz", "1.0.0", "1.0.0", "2.0.0", 90),     # fix_by = opened + 7 (will be exploited+overdue)
        ("heron", "libh", "2.0", "0!2.0.0", "3.0", 80),       # fix_by = opened + 30 (will be overdue, NOT exploited)
        ("crane", "libc", "1.2", "0:1.2-0", "2.0", 40),       # fix_by = opened + 90 (will stay open)
        ("wren", "libw", "1.0.0+b1", "1.0.0+b2", "2.0.0", 30),# fix_by = opened + 180 (will stay open)
    ]
    for eco, pkg, rel_v, _, fix_v, _ in specs:
        assert client.request("POST", "/releases", token="tok-feed", json_body={"ecosystem": eco, "package": pkg, "version": rel_v, "day": 0}).status == 201
        assert client.request("POST", "/releases", token="tok-feed", json_body={"ecosystem": eco, "package": pkg, "version": fix_v, "day": 0}).status == 201

    for idx, (eco, pkg, rel_v, _, fix_v, sev) in enumerate(specs, start=1):
        assert client.request("POST", "/advisories", token="tok-feed", json_body={
            "advisory_id": f"ADV-{idx}", "ecosystem": eco, "package": pkg,
            "ranges": [{"introduced": rel_v, "fixed": fix_v}],
            "severity": sev, "likelihood": 200, "day": 0,
        }).status == 201

    # 15 deployments x 4 packages = 60 open exposures (> 50 cap) opened on day 0
    for i in range(1, 16):
        pkgs = [{"ecosystem": eco, "package": pkg, "version": scan_v} for eco, pkg, _, scan_v, _, _ in specs]
        assert client.request("POST", f"/deployments/d{i:02d}/scans", token="tok-scanner", json_body={
            "day": 0, "packages": pkgs,
        }).status == 200

    # Flag ADV-1 (plain) as exploited on day 1; advance day to 35 so ADV-1 (fix_by=7) and ADV-2 (fix_by=30) are overdue
    assert client.request("POST", "/advisories/ADV-1/exploited", token="tok-feed", json_body={"day": 1}).status == 200
    assert client.request("POST", "/releases", token="tok-feed", json_body={"ecosystem": "plain", "package": "bump", "version": "1.0.0", "day": 35}).status == 201
    return topo


def test_dashboard_browser_ui_flow_and_viewports(client: ExposureClient, base_url: str) -> None:
    pw = pytest.importorskip("playwright.sync_api", reason="Playwright not installed in test environment.")
    _seed_dashboard_fleet(client)

    with pw.sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            for width, height in [(1440, 900), (375, 812)]:
                context = browser.new_context(viewport={"width": width, "height": height})
                page = context.new_page()
                external_requests: list[str] = []
                page_errors: list[str] = []
                console_errors: list[str] = []
                allow_auth_errors = False

                def on_request(req: Any) -> None:
                    u = req.url
                    if not (u.startswith(base_url) or u.startswith("data:") or u.startswith("blob:")):
                        external_requests.append(u)

                def on_console(msg: Any) -> None:
                    if msg.type == "error":
                        txt = msg.text
                        if allow_auth_errors and ("401" in txt or "403" in txt):
                            return
                        console_errors.append(txt)

                page.on("request", on_request)
                page.on("pageerror", lambda err: page_errors.append(str(err)))
                page.on("console", on_console)

                page.goto(f"{base_url}/dashboard", wait_until="networkidle")

                # 1. Before dashboard-open succeeds: controls present, no summary-* or exposure-* visible, no dashboard-error
                assert page.get_by_test_id("dashboard-token").is_visible()
                assert page.get_by_test_id("dashboard-open").is_visible()
                assert page.get_by_test_id("dashboard-refresh").is_visible()
                eco_select = page.get_by_test_id("exposures-ecosystem")
                assert eco_select.is_visible()
                option_vals = eco_select.locator("option").evaluate_all("els => els.map(e => e.value)")
                assert option_vals == ["", "plain", "wren", "heron", "crane"]

                assert page.locator('[data-testid^="summary-"]').evaluate_all("els => els.filter(e => e.offsetParent !== null).length") == 0
                assert page.locator('[data-testid^="exposure-"]').evaluate_all("els => els.filter(e => e.offsetParent !== null).length") == 0
                err_loc = page.get_by_test_id("dashboard-error")
                assert err_loc.count() == 0 or not err_loc.is_visible()

                # 2. Invalid / non-ops tokens -> dashboard-error visible with message, no fleet visible
                allow_auth_errors = True
                for bad_tok in ["", "wrong-token", "tok-t1", "tok-feed", "tok-scanner"]:
                    page.get_by_test_id("dashboard-token").fill(bad_tok)
                    page.get_by_test_id("dashboard-open").click()
                    err_loc.wait_for(state="visible", timeout=3000)
                    assert len(err_loc.inner_text().strip()) > 0
                    assert page.locator('[data-testid^="summary-"]').evaluate_all("els => els.filter(e => e.offsetParent !== null).length") == 0
                    assert page.locator('[data-testid^="exposure-"]').evaluate_all("els => els.filter(e => e.offsetParent !== null).length") == 0
                allow_auth_errors = False

                # 3. Valid ops token -> fleet rendered, dashboard-error hidden/absent
                page.get_by_test_id("dashboard-token").fill("tok-ops")
                page.get_by_test_id("dashboard-open").click()
                page.get_by_test_id("summary-day").wait_for(state="visible", timeout=3000)
                assert err_loc.count() == 0 or not err_loc.is_visible()

                api_summary = client.request("GET", "/summary", token="tok-ops").json()
                assert page.get_by_test_id("summary-day").inner_text().strip() == str(api_summary["day"])
                assert page.get_by_test_id("summary-open-exposures").inner_text().strip() == str(api_summary["open_exposures"])
                assert page.get_by_test_id("summary-overdue").inner_text().strip() == str(api_summary["overdue"])
                assert page.get_by_test_id("summary-exploited-open").inner_text().strip() == str(api_summary["exploited_open"])
                assert page.get_by_test_id("summary-risk").inner_text().strip() == str(api_summary["risk"])

                # Exposures container children == first 50 exposures in exact order
                api_exps_50 = client.request("GET", "/exposures", token="tok-ops", query={"limit": 50}).json()["exposures"]
                assert len(api_exps_50) == 50
                container = page.get_by_test_id("exposures")
                child_testids = container.locator(":scope > *").evaluate_all(
                    "els => els.map(e => e.getAttribute('data-testid'))"
                )
                assert child_testids == [f"exposure-{e['deployment_id']}/{e['advisory_id']}" for e in api_exps_50]

                # Spot-check row contents & state precedence (exploited+overdue -> 'exploited', overdue -> 'overdue', open -> 'open')
                for e in api_exps_50[:8]:
                    key = f"{e['deployment_id']}/{e['advisory_id']}"
                    assert page.get_by_test_id(f"exposure-{key}-package").inner_text().strip() == f"{e['ecosystem']} {e['package']}"
                    assert page.get_by_test_id(f"exposure-{key}-version").inner_text().strip() == e["version"]
                    assert page.get_by_test_id(f"exposure-{key}-due").inner_text().strip() == str(e["fix_by"])
                    expected_state = "exploited" if e["exploited"] else ("overdue" if e["overdue"] else "open")
                    assert page.get_by_test_id(f"exposure-{key}-state").inner_text().strip() == expected_state

                # 4. Ecosystem filter selection
                for eco in ["heron", "crane", "wren", "plain", ""]:
                    eco_select.select_option(eco)
                    q = {"limit": 50}
                    if eco:
                        q["ecosystem"] = eco
                    expected_exps = client.request("GET", "/exposures", token="tok-ops", query=q).json()["exposures"]
                    expected_ids = [f"exposure-{e['deployment_id']}/{e['advisory_id']}" for e in expected_exps]
                    page.wait_for_function(
                        "(expIds) => { const c = document.querySelector('[data-testid=\"exposures\"]'); if (!c) return false; const got = Array.from(c.children).map(x => x.getAttribute('data-testid')); return got.length === expIds.length && got.every((v, i) => v === expIds[i]); }",
                        arg=expected_ids,
                        timeout=3000,
                    )

                # 5. Refresh keeps token & ecosystem filter, reflects new backend state
                eco_select.select_option("heron")
                page.wait_for_function(
                    "() => document.querySelector('[data-testid=\"exposures\"]').children.length === 15",
                    timeout=3000,
                )
                if width == 1440:
                    # Flag ADV-2 (heron) as exploited so state changes from overdue -> exploited on refresh
                    assert client.request("POST", "/advisories/ADV-2/exploited", token="tok-feed", json_body={"day": 36}).status == 200
                    page.get_by_test_id("dashboard-refresh").click()
                    page.wait_for_function(
                        "() => document.querySelector('[data-testid=\"summary-day\"]')?.textContent?.trim() === '36'",
                        timeout=3000,
                    )
                    assert eco_select.input_value() == "heron"
                    assert page.get_by_test_id("exposure-d01/ADV-2-state").inner_text().strip() == "exploited"

                # 6. Responsive check: no horizontal overflow
                overflow = page.evaluate("document.documentElement.scrollWidth > window.innerWidth + 2")
                assert not overflow, f"Horizontal overflow detected at {width}x{height}"

                # 7. Switching back to bad/non-ops token via open or refresh clears/hides fleet completely
                allow_auth_errors = True
                page.get_by_test_id("dashboard-token").fill("tok-t1")
                page.get_by_test_id("dashboard-open").click()
                err_loc.wait_for(state="visible", timeout=3000)
                assert page.locator('[data-testid^="summary-"]').evaluate_all("els => els.filter(e => e.offsetParent !== null).length") == 0
                assert page.locator('[data-testid^="exposure-"]').evaluate_all("els => els.filter(e => e.offsetParent !== null).length") == 0

                # Re-authenticate, then change token to invalid and click dashboard-refresh -> fleet hidden again
                allow_auth_errors = False
                page.get_by_test_id("dashboard-token").fill("tok-ops")
                page.get_by_test_id("dashboard-open").click()
                page.get_by_test_id("summary-day").wait_for(state="visible", timeout=3000)
                allow_auth_errors = True
                page.get_by_test_id("dashboard-token").fill("bad-refresh-tok")
                page.get_by_test_id("dashboard-refresh").click()
                err_loc.wait_for(state="visible", timeout=3000)
                assert page.locator('[data-testid^="summary-"]').evaluate_all("els => els.filter(e => e.offsetParent !== null).length") == 0
                assert page.locator('[data-testid^="exposure-"]').evaluate_all("els => els.filter(e => e.offsetParent !== null).length") == 0

                assert not external_requests, f"External host requests detected: {external_requests}"
                assert not page_errors, f"Uncaught page errors: {page_errors}"
                assert not console_errors, f"Console errors: {console_errors}"
                context.close()
        finally:
            browser.close()
