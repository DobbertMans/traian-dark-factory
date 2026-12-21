"""Black-box tests for idempotency (§ 12), export/import (§ 13), concurrency, and restart probes (§ 2)."""
from __future__ import annotations

import concurrent.futures
import json
import subprocess
import sys
import time

import pytest

from conftest import CRASH_PROBE_PATH, ExposureClient, assert_error


def test_idempotency_key_validation_replay_reuse_and_token_rotation(client: ExposureClient, reset_state: dict) -> None:
    # Missing, empty, or 201-char Idempotency-Key -> 422 validation_failed across all 7 POST endpoints
    # Seed A1 and release 1.0.0 first
    assert client.request(
        "POST", "/releases", token="tok-feed", idempotency_key="seed-rel",
        json_body={"package": "libz", "version": "1.0.0", "day": 0},
    ).status == 201
    assert client.request(
        "POST", "/advisories", token="tok-feed", idempotency_key="seed-adv",
        json_body={
            "advisory_id": "A1", "package": "libz",
            "ranges": [{"introduced": "1.0.0", "fixed": "1.2.0"}],
            "severity": 60, "likelihood": 100, "day": 0,
        },
    ).status == 201

    post_targets = [
        ("tok-feed", "/releases", {"package": "libz", "version": "1.1.0", "day": 1}),
        ("tok-feed", "/yanks", {"package": "libz", "version": "1.0.0", "day": 1}),
        ("tok-feed", "/advisories", {"advisory_id": "A2", "package": "libz", "ranges": [{"introduced": None, "fixed": None}], "severity": 10, "likelihood": 10, "day": 1}),
        ("tok-feed", "/advisories/A1/exploited", {"day": 1}),
        ("tok-feed", "/advisories/A1/amendments", {"day": 1, "severity": 65}),
        ("tok-feed", "/advisories/A1/withdrawal", {"day": 1}),
        ("tok-scanner", "/deployments/d1/scans", {"day": 1, "packages": []}),
        ("tok-ops", "/deployments/d1/changes", {"day": 1, "criticality": 2}),
        ("tok-ops", "/freezes", {"deployment_id": "d1", "from": 2, "until": 3, "day": 1}),
        ("tok-ops", "/acceptances", {"deployment_id": "d1", "advisory_id": "A1", "until": 5, "day": 1}),
        ("tok-ops", "/tokens", {"team_id": "t2", "token": "tok-t2-tmp", "day": 1}),
        ("tok-ops", "/plans", {"day": 1, "slots": 1}),
    ]
    for tok, path, body in post_targets:
        for bad_key in [None, "", "k" * 201]:
            assert_error(
                client.request("POST", path, token=tok, idempotency_key=bad_key, json_body=body),
                422, "validation_failed",
            )

    # 1-char and 200-char keys are accepted
    assert client.request(
        "POST", "/releases", token="tok-feed", idempotency_key="x",
        json_body={"package": "libz", "version": "1.2.0", "day": 1},
    ).status == 201
    r_200 = client.request(
        "POST", "/releases", token="tok-feed", idempotency_key="y" * 200,
        json_body={"package": "libz", "version": "1.3.0", "day": 2},
    )
    assert r_200.status == 201

    # Same key on different body or different path -> 409 idempotency_key_reuse
    assert_error(
        client.request("POST", "/releases", token="tok-feed", idempotency_key="x", json_body={"package": "libz", "version": "1.4.0", "day": 2}),
        409, "idempotency_key_reuse",
    )
    assert_error(
        client.request("POST", "/advisories/A1/exploited", token="tok-feed", idempotency_key="x", json_body={"day": 2}),
        409, "idempotency_key_reuse",
    )

    # Different caller (ops) CAN use the exact same key string "x" independently
    r_ops = client.request(
        "POST", "/plans", token="tok-ops", idempotency_key="x",
        json_body={"day": 3, "slots": 2},
    )
    assert r_ops.status == 201

    # Refusal replay: first call returns 409 already_released, repeat returns exact same 409
    r_ref1 = client.request(
        "POST", "/releases", token="tok-feed", idempotency_key="ref-key",
        json_body={"package": "libz", "version": "1.0.0", "day": 4},
    )
    assert_error(r_ref1, 409, "already_released")
    r_ref2 = client.request(
        "POST", "/releases", token="tok-feed", idempotency_key="ref-key",
        json_body={"package": "libz", "version": "1.0.0", "day": 4},
    )
    assert r_ref2.status == 409
    assert r_ref2.json() == r_ref1.json()

    # Rotate feed's token: feed keeps prior idempotency keys!
    assert client.request(
        "POST", "/tokens", token="tok-ops", idempotency_key="rot-feed",
        json_body={"role": "feed", "token": "tok-feed-rotated", "day": 5},
    ).status == 200

    # Replay day=2 call using new rotated token after day=5 (must succeed, not 409 stale_time!)
    r_replay = client.request(
        "POST", "/releases", token="tok-feed-rotated", idempotency_key="y" * 200,
        json_body={"package": "libz", "version": "1.3.0", "day": 2},
    )
    assert r_replay.status == 201
    assert r_replay.json() == r_200.json()

    # Reusing key "x" with new token and different body -> 409 idempotency_key_reuse
    assert_error(
        client.request("POST", "/releases", token="tok-feed-rotated", idempotency_key="x", json_body={"package": "libz", "version": "9.9.9", "day": 5}),
        409, "idempotency_key_reuse",
    )


def test_state_export_import_roundtrip_and_invalid_rejection(client: ExposureClient, reset_state: dict) -> None:
    # Build rich state before export
    assert client.request("POST", "/releases", token="tok-feed", idempotency_key="rel-1", json_body={"package": "libz", "version": "1.0.0", "day": 1}).status == 201
    assert client.request("POST", "/releases", token="tok-feed", idempotency_key="rel-2", json_body={"package": "libz", "version": "1.2.0", "day": 1}).status == 201
    assert client.request("POST", "/advisories", token="tok-feed", idempotency_key="adv-1", json_body={
        "advisory_id": "A1", "package": "libz",
        "ranges": [{"introduced": "1.0.0", "fixed": "1.2.0"}],
        "severity": 90, "likelihood": 400, "day": 2,
    }).status == 201
    assert client.request("POST", "/deployments/d1/scans", token="tok-scanner", idempotency_key="scan-1", json_body={
        "day": 3, "packages": [{"package": "libz", "version": "1.0.0"}],
    }).status == 200
    assert client.request("POST", "/advisories/A1/exploited", token="tok-feed", idempotency_key="exp-1", json_body={"day": 4}).status == 200
    assert client.request("POST", "/deployments/d1/changes", token="tok-ops", idempotency_key="chg-1", json_body={"day": 5, "criticality": 5}).status == 200
    assert client.request("POST", "/tokens", token="tok-ops", idempotency_key="tok-1", json_body={"team_id": "t1", "token": "tok-t1-new", "day": 6}).status == 200
    plan_res = client.request("POST", "/plans", token="tok-ops", idempotency_key="plan-1", json_body={"day": 7, "slots": 3})
    assert plan_res.status == 201

    exp_summary = client.request("GET", "/summary", token="tok-ops").json()
    exp_exposures = client.request("GET", "/exposures", token="tok-ops").json()
    exp_dep1 = client.request("GET", "/deployments/d1", token="tok-t1-new").json()

    exported = client.request("GET", "/_test/export", timeout=10.0)
    assert exported.status == 200
    snapshot_bytes = exported.raw

    # Reset to blank state, then import
    blank = {
        "teams": [{"team_id": "tx", "token": "tok-tx"}],
        "deployments": [],
        "feed_token": "f0", "scanner_token": "s0", "ops_token": "o0",
    }
    assert client.request("POST", "/_test/reset", json_body=blank, timeout=10.0).status == 204
    assert client.request("GET", "/summary", token="o0").json()["day"] == 0

    # Invalid import payloads must return 422 validation_failed and preserve current state
    for bad_raw in [b"{not-json", b"{}", b'{"arbitrary": 123}', b"[]"]:
        assert_error(client.request("POST", "/_test/import", raw_body=bad_raw, timeout=10.0), 422, "validation_failed")
    assert client.request("GET", "/summary", token="o0").json()["day"] == 0

    # Valid import restores full behavior
    imp = client.request("POST", "/_test/import", raw_body=snapshot_bytes, timeout=10.0)
    assert imp.status == 204

    assert client.request("GET", "/summary", token="tok-ops").json() == exp_summary
    assert client.request("GET", "/exposures", token="tok-ops").json() == exp_exposures
    assert client.request("GET", "/deployments/d1", token="tok-t1-new").json() == exp_dep1

    # Old rotated token remains invalid & token_taken
    assert_error(client.request("GET", "/deployments/d1", token="tok-t1"), 401, "unauthenticated")
    assert_error(
        client.request("POST", "/tokens", token="tok-ops", json_body={"team_id": "t1", "token": "tok-t1", "day": 7}),
        409, "token_taken",
    )
    # Stale time, duplicate plan, and idempotency replay preserved
    assert_error(
        client.request("POST", "/releases", token="tok-feed", json_body={"package": "libz", "version": "2.0.0", "day": 6}),
        409, "stale_time",
    )
    assert_error(
        client.request("POST", "/plans", token="tok-ops", json_body={"day": 7, "slots": 1}),
        409, "already_planned",
    )
    replay_plan = client.request("POST", "/plans", token="tok-ops", idempotency_key="plan-1", json_body={"day": 7, "slots": 3})
    assert replay_plan.status == 201
    assert replay_plan.json() == plan_res.json()


def test_crash_parallel_probe_reads_and_concurrent_writes(client: ExposureClient, base_url: str, reset_state: dict) -> None:
    assert CRASH_PROBE_PATH.is_file(), f"Missing probe script: {CRASH_PROBE_PATH}"

    # 1. Parallel GET /health via mandates/tools/crash_parallel_probe.py
    proc = subprocess.run(
        [
            sys.executable, str(CRASH_PROBE_PATH), "parallel",
            "--url", f"{base_url}/health",
            "--requests", "50",
            "--concurrency", "25",
            "--max-ms", "1000",
        ],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, f"crash_parallel_probe parallel /health failed: {proc.stdout} {proc.stderr}"

    # 2. Concurrent identical POST /releases with same Idempotency-Key -> all 201, exact same body, only 1 release created
    def fire_same_release(_i: int) -> tuple[int, dict]:
        r = client.request(
            "POST", "/releases", token="tok-feed", idempotency_key="concurrent-same-key",
            json_body={"package": "libz", "version": "1.0.0", "day": 1},
        )
        return r.status, r.json()

    with concurrent.futures.ThreadPoolExecutor(max_workers=20) as pool:
        results = list(pool.map(fire_same_release, range(20)))
    assert all(code == 201 for code, _ in results), results
    assert all(body == results[0][1] for _, body in results)

    # 3. Concurrent distinct POST /releases -> zero 5xx/transport errors, all 25 versions usable in scan
    def fire_distinct_release(idx: int) -> int:
        r = client.request(
            "POST", "/releases", token="tok-feed", idempotency_key=f"rel-par-{idx}",
            json_body={"package": "libpar", "version": f"1.{idx}.0", "day": 2},
        )
        return r.status

    with concurrent.futures.ThreadPoolExecutor(max_workers=20) as pool:
        rel_codes = list(pool.map(fire_distinct_release, range(25)))
    assert all(c == 201 for c in rel_codes), rel_codes

    # Verify all 25 releases exist by scanning one of the last ones
    assert client.request(
        "POST", "/deployments/d1/scans", token="tok-scanner",
        json_body={"day": 2, "packages": [{"package": "libpar", "version": "1.24.0"}]},
    ).status == 200

    # 4. Concurrent POST /plans on same day with distinct keys -> exactly 1 succeeds (201), rest get 409 already_planned
    def fire_plan(idx: int) -> int:
        r = client.request(
            "POST", "/plans", token="tok-ops", idempotency_key=f"plan-race-{idx}",
            json_body={"day": 3, "slots": 1},
        )
        return r.status

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        plan_codes = list(pool.map(fire_plan, range(10)))
    assert plan_codes.count(201) == 1, plan_codes
    assert plan_codes.count(409) == 9, plan_codes


def test_crash_parallel_probe_restart_persistence(
    client: ExposureClient, base_url: str, restart_cmd: str, reset_state: dict,
) -> None:
    if not restart_cmd:
        pytest.skip("Set --restart-cmd or EXPOSURE_RESTART_CMD to verify abrupt container/process restart persistence.")

    # Populate realistic state + idempotency key + rotated token before restart
    assert client.request("POST", "/releases", token="tok-feed", idempotency_key="rst-rel", json_body={"package": "libz", "version": "1.0.0", "day": 1}).status == 201
    assert client.request("POST", "/advisories", token="tok-feed", idempotency_key="rst-adv", json_body={
        "advisory_id": "A-RST", "package": "libz",
        "ranges": [{"introduced": "1.0.0", "fixed": "2.0.0"}],
        "severity": 92, "likelihood": 600, "day": 1,
    }).status == 201
    assert client.request("POST", "/deployments/d1/scans", token="tok-scanner", idempotency_key="rst-scn", json_body={
        "day": 2, "packages": [{"package": "libz", "version": "1.0.0"}],
    }).status == 200
    assert client.request("POST", "/tokens", token="tok-ops", idempotency_key="rst-tok", json_body={
        "team_id": "t1", "token": "tok-t1-rst", "day": 3,
    }).status == 200

    summary_before = client.request("GET", "/summary", token="tok-ops").json()
    exposures_before = client.request("GET", "/exposures", token="tok-ops").json()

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

    # Verify authenticated reads, rotated token, stale_time, and idempotency replay after restart
    assert client.request("GET", "/summary", token="tok-ops").json() == summary_before
    assert client.request("GET", "/exposures", token="tok-ops").json() == exposures_before
    assert_error(client.request("GET", "/deployments/d1", token="tok-t1"), 401, "unauthenticated")
    assert client.request("GET", "/deployments/d1", token="tok-t1-rst").status == 200
    replay = client.request(
        "POST", "/releases", token="tok-feed", idempotency_key="rst-rel",
        json_body={"package": "libz", "version": "1.0.0", "day": 1},
    )
    assert replay.status == 201
    assert_error(
        client.request("POST", "/releases", token="tok-feed", json_body={"package": "libz", "version": "2.0.0", "day": 2}),
        409, "stale_time",
    )


def test_scale_and_latency_budget(client: ExposureClient) -> None:
    """Verify per-request <=1s and reset/import <=10s latency under Stage 1 scale topology (§ 2)."""
    teams = [{"team_id": f"team-{i}", "token": f"tok-team-{i}"} for i in range(20)]
    deployments = [
        {
            "deployment_id": f"dep-{i:03d}",
            "team_id": f"team-{i % 20}",
            "criticality": (i % 5) + 1,
            "windows": [i % 7, (i + 3) % 7],
        }
        for i in range(300)
    ]
    topo = {
        "teams": teams,
        "deployments": deployments,
        "feed_token": "tok-feed-scale",
        "scanner_token": "tok-scan-scale",
        "ops_token": "tok-ops-scale",
    }

    t0 = time.monotonic()
    r_reset = client.request("POST", "/_test/reset", json_body=topo, timeout=10.0)
    reset_s = time.monotonic() - t0
    assert r_reset.status == 204
    assert reset_s <= 10.0, f"Reset took {reset_s:.3f}s (> 10s)"

    # Publish 100 packages x 3 versions (300 releases) and 100 advisories
    release_items = [(f"pkg-{p:03d}", f"1.{v}.0") for p in range(100) for v in range(3)]
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
        rel_codes = list(pool.map(
            lambda pv: client.request(
                "POST", "/releases", token="tok-feed-scale",
                json_body={"package": pv[0], "version": pv[1], "day": 0},
                timeout=5.0,
            ).status,
            release_items,
        ))
    assert all(c == 201 for c in rel_codes)

    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
        adv_codes = list(pool.map(
            lambda p: client.request(
                "POST", "/advisories", token="tok-feed-scale",
                json_body={
                    "advisory_id": f"ADV-{p:03d}",
                    "package": f"pkg-{p:03d}",
                    "ranges": [{"introduced": "1.0.0", "fixed": "1.2.0"}],
                    "severity": 50 + (p % 51),
                    "likelihood": 100 + p,
                    "day": 0,
                },
                timeout=5.0,
            ).status,
            range(100),
        ))
    assert all(c == 201 for c in adv_codes)

    # Scan 100 deployments with 10 vulnerable packages each -> 1,000 open exposures
    def scan_dep(d_idx: int) -> int:
        pkgs = [{"package": f"pkg-{(d_idx * 7 + k) % 100:03d}", "version": "1.0.0"} for k in range(10)]
        return client.request(
            "POST", f"/deployments/dep-{d_idx:03d}/scans", token="tok-scan-scale",
            json_body={"day": 1, "packages": pkgs},
            timeout=5.0,
        ).status

    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
        scan_codes = list(pool.map(scan_dep, range(100)))
    assert all(c == 200 for c in scan_codes)

    # Time single operational endpoints against 1s budget
    t1 = time.monotonic()
    r_sum = client.request("GET", "/summary", token="tok-ops-scale", timeout=5.0)
    assert r_sum.status == 200
    assert r_sum.json()["open_exposures"] == 1000
    assert (time.monotonic() - t1) <= 1.0

    t2 = time.monotonic()
    r_exp = client.request("GET", "/exposures", token="tok-ops-scale", query={"limit": 500}, timeout=5.0)
    assert r_exp.status == 200
    assert len(r_exp.json()["exposures"]) == 500 and r_exp.json()["has_more"] is True
    assert (time.monotonic() - t2) <= 1.0

    # Default limit=100 when limit query param is omitted
    r_exp_def = client.request("GET", "/exposures", token="tok-ops-scale", timeout=5.0)
    assert r_exp_def.status == 200
    assert len(r_exp_def.json()["exposures"]) == 100 and r_exp_def.json()["has_more"] is True

    t3 = time.monotonic()
    r_plan = client.request("POST", "/plans", token="tok-ops-scale", json_body={"day": 7, "slots": 50}, timeout=5.0)
    assert r_plan.status == 201
    assert len(r_plan.json()["plan"]["upgrades"]) <= 50
    assert (time.monotonic() - t3) <= 1.0

    # Export / Import within 10s
    t4 = time.monotonic()
    exp = client.request("GET", "/_test/export", timeout=10.0)
    assert exp.status == 200
    assert (time.monotonic() - t4) <= 10.0

    t5 = time.monotonic()
    imp = client.request("POST", "/_test/import", raw_body=exp.raw, timeout=10.0)
    assert imp.status == 204
    assert (time.monotonic() - t5) <= 10.0

