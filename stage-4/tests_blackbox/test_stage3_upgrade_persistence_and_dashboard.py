"""Black-box tests for Stage 3 -> Stage 4 upgrades, Stage 4 roundtrip, SIGKILL persistence, concurrency, and Dashboard."""
from __future__ import annotations

import concurrent.futures
import json
import subprocess
import sys
from typing import Any

import pytest

from conftest import CRASH_PROBE_PATH, ExposureClient, assert_error, default_topology, prior_stage_service
from test_stage1_upgrade_and_dashboard import _seed_dashboard_fleet


def test_stage3_export_import_upgrade_floors_and_verbatim_idempotency(
    client: ExposureClient, stage3_url: str, reset_state: dict,
) -> None:
    """Export rich Stage 3 state up to H_imp, import into Stage 4, and verify floors & verbatim replay."""
    with prior_stage_service("stage-3", stage3_url) as s3_base:
        s3 = ExposureClient(s3_base)
        topo = default_topology()
        assert s3.request("POST", "/_test/reset", json_body=topo, timeout=10.0).status == 204

        r_lib = s3.request("POST", "/releases", token="tok-feed", idempotency_key="s3-rel-lib", json_body={
            "ecosystem": "wren", "package": "libz", "version": "1.0.0", "day": 1,
        })
        assert r_lib.status == 201
        r_app = s3.request("POST", "/releases", token="tok-feed", idempotency_key="s3-rel-app", json_body={
            "ecosystem": "wren", "package": "app", "version": "1.0.0", "day": 1,
            "requires": [{"package": "libz", "range": {"introduced": "1.0.0", "fixed": None}}],
        })
        assert r_app.status == 201
        adv3 = s3.request("POST", "/advisories", token="tok-feed", idempotency_key="s3-adv", json_body={
            "advisory_id": "A-S3", "ecosystem": "wren", "package": "libz",
            "ranges": [{"introduced": "1.0.0", "fixed": "2.0.0"}],
            "severity": 80, "likelihood": 200, "day": 2,
        })
        assert adv3.status == 201
        assert s3.request("POST", "/deployments/d1/scans", token="tok-scanner", idempotency_key="s3-scan", json_body={
            "day": 3,
            "packages": [
                {"ecosystem": "wren", "package": "libz", "version": "1.0.0"},
                {"ecosystem": "wren", "package": "app", "version": "1.0.0"},
            ],
        }).status == 200
        # Advance Stage 3 highest day to H_imp = 10
        assert s3.request("POST", "/plans", token="tok-ops", idempotency_key="s3-plan", json_body={"day": 10, "slots": 1}).status == 201

        s3_export = s3.request("GET", "/_test/export", timeout=10.0)
        assert s3_export.status == 200

        # Import into Stage 4
        assert client.request("POST", "/_test/import", raw_body=s3_export.raw, timeout=10.0).status == 204

        # Advisories have amended_day=None, withdrawn_day=None; exposures have accepted_until=None and preserved via=['app']
        g_adv = client.request("GET", "/advisories/A-S3", token="tok-ops").json()["advisory"]
        assert g_adv["amended_day"] is None and g_adv["withdrawn_day"] is None
        exps = client.request("GET", "/exposures", token="tok-ops").json()["exposures"]
        assert len(exps) == 1
        assert exps[0]["via"] == ["app"] and exps[0]["accepted_until"] is None

        # Verbatim idempotency replay of Stage 3 responses (without Stage 4 amended_day/withdrawn_day!)
        rep_adv = client.request("POST", "/advisories", token="tok-feed", idempotency_key="s3-adv", json_body={
            "advisory_id": "A-S3", "ecosystem": "wren", "package": "libz",
            "ranges": [{"introduced": "1.0.0", "fixed": "2.0.0"}],
            "severity": 80, "likelihood": 200, "day": 2,
        })
        assert rep_adv.status == 201 and rep_adv.json() == adv3.json()
        assert "amended_day" not in rep_adv.json()["advisory"]

        # Historical as_of < H_imp (10) IS valid (Stage 3 recorded full history), and known == 10 works;
        # but known < H_imp (10) MUST fail with 422 validation_failed!
        assert client.request("GET", "/exposures", token="tok-ops", query={"as_of": 3}).json()["exposures"][0]["via"] == ["app"]
        assert client.request("GET", "/summary", token="tok-ops", query={"as_of": 2}).json()["open_exposures"] == 0
        assert client.request("GET", "/exposures", token="tok-ops", query={"as_of": 3, "known": 10}).status == 200
        assert client.request("GET", "/summary", token="tok-ops", query={"as_of": 3, "known": 10}).status == 200
        for bad_k in [3, 9]:
            assert_error(client.request("GET", "/exposures", token="tok-ops", query={"as_of": 3, "known": bad_k}), 422, "validation_failed")
            assert_error(client.request("GET", "/summary", token="tok-ops", query={"as_of": 3, "known": bad_k}), 422, "validation_failed")

        # Late scan BEFORE H_imp (day=9, even though 9 >= 10 - 14!) -> 409 stale_time; day=10 -> 200
        assert_error(
            client.request("POST", "/deployments/d2/scans", token="tok-scanner", json_body={"day": 9, "packages": []}),
            409, "stale_time",
        )
        assert client.request("POST", "/deployments/d2/scans", token="tok-scanner", json_body={
            "day": 10, "packages": [{"ecosystem": "wren", "package": "libz", "version": "1.0.0"}],
        }).status == 200

        # Advance Stage 4 to day 15: scan at day 9 STILL fails 409 stale_time (even though 15 - 14 = 1!),
        # while scan at day 10 succeeds and known < 10 STILL fails 422!
        assert client.request("POST", "/releases", token="tok-feed", json_body={
            "ecosystem": "wren", "package": "bump", "version": "1.0.0", "day": 15,
        }).status == 201
        assert_error(
            client.request("POST", "/deployments/d2/scans", token="tok-scanner", json_body={"day": 9, "packages": []}),
            409, "stale_time",
        )
        assert client.request("POST", "/deployments/d2/scans", token="tok-scanner", json_body={"day": 10, "packages": []}).status == 200
        assert_error(client.request("GET", "/summary", token="tok-ops", query={"as_of": 3, "known": 9}), 422, "validation_failed")

        # Fresh POST /_test/reset clears all floors back to 0
        assert client.request("POST", "/_test/reset", json_body=topo, timeout=10.0).status == 204
        assert client.request("POST", "/releases", token="tok-feed", json_body={"package": "x", "version": "1.0.0", "day": 5}).status == 201
        assert client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={"day": 0, "packages": []}).status == 200
        assert client.request("GET", "/summary", token="tok-ops", query={"as_of": 0, "known": 0}).status == 200


def test_stage4_export_import_roundtrip_preserves_timeline_without_artificial_scan_floor(
    client: ExposureClient, reset_state: dict,
) -> None:
    """Stage 4 export -> reset -> import preserves amendments, withdrawals, since, late scans, acceptances, and allows late scans within [H-14, H]."""
    assert client.request("POST", "/releases", token="tok-feed", json_body={"package": "libz", "version": "1.0.0", "day": 1}).status == 201
    assert client.request("POST", "/advisories", token="tok-feed", json_body={
        "advisory_id": "A1", "package": "libz",
        "ranges": [{"introduced": "1.0.0", "fixed": "2.0.0"}],
        "severity": 50, "likelihood": 100, "day": 1,
    }).status == 201
    assert client.request("POST", "/advisories", token="tok-feed", json_body={
        "advisory_id": "A2", "package": "libz",
        "ranges": [{"introduced": "1.0.0", "fixed": "2.0.0"}],
        "severity": 50, "likelihood": 100, "day": 1,
    }).status == 201
    assert client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
        "day": 2, "packages": [{"package": "libz", "version": "1.0.0"}],
    }).status == 200
    assert client.request("POST", "/advisories/A1/amendments", token="tok-feed", idempotency_key="s4-amd", json_body={
        "day": 5, "severity": 90,
    }).status == 200
    assert client.request("POST", "/advisories/A2/withdrawal", token="tok-feed", idempotency_key="s4-wd", json_body={"day": 6}).status == 200
    assert client.request("POST", "/acceptances", token="tok-t1", idempotency_key="s4-acc", json_body={
        "deployment_id": "d1", "advisory_id": "A1", "until": 20, "day": 7,
    }).status == 201
    assert client.request("POST", "/advisories/A1/exploited", token="tok-feed", idempotency_key="s4-exp", json_body={
        "day": 12, "since": 4,
    }).status == 200
    # Late scan on d2 for day 3
    assert client.request("POST", "/deployments/d2/scans", token="tok-scanner", json_body={
        "day": 3, "packages": [{"package": "libz", "version": "1.0.0"}],
    }).status == 200

    snap = client.request("GET", "/_test/export", timeout=10.0)
    assert snap.status == 200

    assert client.request("POST", "/_test/reset", json_body=default_topology(), timeout=10.0).status == 204
    assert client.request("POST", "/_test/import", raw_body=snap.raw, timeout=10.0).status == 204

    # Preserved Stage 4 state
    a1 = client.request("GET", "/advisories/A1", token="tok-ops").json()["advisory"]
    a2 = client.request("GET", "/advisories/A2", token="tok-ops").json()["advisory"]
    assert a1["amended_day"] == 5 and a1["severity"] == 90 and a1["exploited_day"] == 4
    assert a2["withdrawn_day"] == 6
    assert_error(client.request("POST", "/advisories/A2/amendments", token="tok-feed", json_body={"day": 12, "severity": 10}), 409, "withdrawn")

    # Bitemporal known=7 (before day-12 exploit and day-12 late scan on d2) still works after native Stage 4 import!
    ex_3_7 = client.request("GET", "/exposures", token="tok-ops", query={"as_of": 3, "known": 7}).json()["exposures"]
    assert [(e["deployment_id"], e["advisory_id"], e["exploited"]) for e in ex_3_7] == [
        ("d1", "A1", False), ("d1", "A2", False),
    ]
    ex_3_now = client.request("GET", "/exposures", token="tok-ops", query={"as_of": 3}).json()["exposures"]
    assert [(e["deployment_id"], e["advisory_id"], e["exploited"]) for e in ex_3_now] == [
        ("d1", "A1", False), ("d1", "A2", False), ("d2", "A1", False), ("d2", "A2", False),
    ]
    # Native Stage 4 late scan at day 0 (within 12 - 14) still allowed!
    assert client.request("POST", "/deployments/d3/scans", token="tok-scanner", json_body={"day": 0, "packages": []}).status == 200


def test_stage4_restart_persistence_and_50_way_concurrency(
    client: ExposureClient, base_url: str, restart_cmd: str, reset_state: dict,
) -> None:
    """Verify Stage 4 concurrency (50 workers) and SIGKILL restart durability for all Stage 4 state."""
    assert client.request("POST", "/releases", token="tok-feed", json_body={"package": "libz", "version": "1.0.0", "day": 1}).status == 201
    assert client.request("POST", "/advisories", token="tok-feed", json_body={
        "advisory_id": "A1", "package": "libz",
        "ranges": [{"introduced": "1.0.0", "fixed": "2.0.0"}],
        "severity": 50, "likelihood": 100, "day": 1,
    }).status == 201
    assert client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
        "day": 2, "packages": [{"package": "libz", "version": "1.0.0"}],
    }).status == 200
    assert client.request("POST", "/advisories/A1/amendments", token="tok-feed", json_body={"day": 5, "severity": 92}).status == 200
    assert client.request("POST", "/acceptances", token="tok-t1", json_body={
        "deployment_id": "d1", "advisory_id": "A1", "until": 20, "day": 8,
    }).status == 201
    assert client.request("POST", "/advisories/A1/exploited", token="tok-feed", json_body={"day": 10, "since": 3}).status == 200
    assert client.request("POST", "/deployments/d2/scans", token="tok-scanner", json_body={
        "day": 4, "packages": [{"package": "libz", "version": "1.0.0"}],
    }).status == 200

    # 50-way concurrent GET /summary and GET /exposures with as_of & known
    def query_once(idx: int) -> tuple[int, int]:
        r1 = client.request("GET", "/summary", token="tok-ops", query={"as_of": 5, "known": 8})
        r2 = client.request("GET", "/exposures", token="tok-ops", query={"as_of": 5, "known": 10})
        return r1.status, r2.status

    with concurrent.futures.ThreadPoolExecutor(max_workers=50) as pool:
        results = list(pool.map(query_once, range(50)))
    assert all(s1 == 200 and s2 == 200 for s1, s2 in results)

    if not restart_cmd:
        pytest.skip("Set --restart-cmd or EXPOSURE_RESTART_CMD to verify Stage 4 SIGKILL persistence.")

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
    probe_out = json.loads(proc.stdout)
    assert probe_out.get("ok") is True and probe_out.get("state_preserved") is True

    # Verify amended severity, acceptance, since exploit, and late-scan bitemporal known state survive SIGKILL
    assert client.request("GET", "/advisories/A1", token="tok-ops").json()["advisory"]["amended_day"] == 5
    ex_now = client.request("GET", "/exposures", token="tok-ops").json()["exposures"]
    assert [(e["deployment_id"], e["accepted_until"], e["fix_by"], e["exploited"]) for e in ex_now] == [
        ("d1", 20, 9, True),
        ("d2", None, 11, True),
    ]
    ex_5_8 = client.request("GET", "/exposures", token="tok-ops", query={"as_of": 5, "known": 8}).json()["exposures"]
    assert [(e["deployment_id"], e["exploited"], e["accepted_until"]) for e in ex_5_8] == [
        ("d1", False, None),
    ]


def test_stage4_dashboard_reflects_accepted_risk_amendments_and_late_scans(
    client: ExposureClient, base_url: str,
) -> None:
    """Verify GET /dashboard reflects Stage 4 accepted-risk zero weight and non-overdue counts cleanly."""
    pw = pytest.importorskip("playwright.sync_api", reason="Playwright not installed in test environment.")
    _seed_dashboard_fleet(client)

    # Accept all 15 ADV-1 (plain, exploited+overdue) exposures on day 35 until day 50 -> overdue & risk drop!
    for i in range(1, 16):
        assert client.request("POST", "/acceptances", token="tok-ops", json_body={
            "deployment_id": f"d{i:02d}", "advisory_id": "ADV-1", "until": 50, "day": 35,
        }).status == 201

    expected_summary = client.request("GET", "/summary", token="tok-ops").json()
    with pw.sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            for width, height in [(1440, 900), (375, 812)]:
                context = browser.new_context(viewport={"width": width, "height": height})
                page = context.new_page()
                external_requests: list[str] = []
                page_errors: list[str] = []
                console_errors: list[str] = []

                page.on("request", lambda req: external_requests.append(req.url) if not (req.url.startswith(base_url) or req.url.startswith("data:") or req.url.startswith("blob:")) else None)
                page.on("pageerror", lambda err: page_errors.append(str(err)))
                page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)

                page.goto(f"{base_url}/dashboard", wait_until="networkidle")
                page.get_by_test_id("dashboard-token").fill("tok-ops")
                page.get_by_test_id("dashboard-open").click()
                page.get_by_test_id("summary-day").wait_for(state="visible", timeout=3000)

                assert page.get_by_test_id("summary-overdue").inner_text().strip() == str(expected_summary["overdue"])
                assert page.get_by_test_id("summary-risk").inner_text().strip() == str(expected_summary["risk"])
                assert not page.evaluate("document.documentElement.scrollWidth > window.innerWidth + 2")
                assert not external_requests and not page_errors and not console_errors
                context.close()
        finally:
            browser.close()
