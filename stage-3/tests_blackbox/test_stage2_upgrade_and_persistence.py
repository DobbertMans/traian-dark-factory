"""Black-box tests for Stage 2 -> Stage 3 upgrade (export/import + as_of floor) and Stage 3 SIGKILL persistence."""
from __future__ import annotations

import concurrent.futures
import json
import subprocess
import sys

import pytest

from conftest import CRASH_PROBE_PATH, ExposureClient, assert_error, default_topology, prior_stage_service


def test_stage2_export_import_upgrade_verbatim_replay_and_as_of_floor(
    client: ExposureClient, stage2_url: str, reset_state: dict,
) -> None:
    """Export rich Stage 2 state, import into Stage 3, verify verbatim replay, requires=[], and as_of floor."""
    with prior_stage_service("stage-2", stage2_url) as s2_base:
        s2 = ExposureClient(s2_base)
        topo = default_topology()
        assert s2.request("POST", "/_test/reset", json_body=topo, timeout=10.0).status == 204

        rel_p = s2.request("POST", "/releases", token="tok-feed", idempotency_key="s2-rel-p", json_body={
            "package": "libz", "version": "1.0.0", "day": 1,
        })
        assert rel_p.status == 201
        rel_h1 = s2.request("POST", "/releases", token="tok-feed", idempotency_key="s2-rel-h1", json_body={
            "ecosystem": "heron", "package": "libh", "version": "1.0", "day": 1,
        })
        assert rel_h1.status == 201
        assert s2.request("POST", "/releases", token="tok-feed", idempotency_key="s2-rel-h2", json_body={
            "ecosystem": "heron", "package": "libh", "version": "2.0", "day": 1,
        }).status == 201
        assert s2.request("POST", "/releases", token="tok-feed", idempotency_key="s2-rel-h3", json_body={
            "ecosystem": "heron", "package": "libh", "version": "3.0", "day": 1,
        }).status == 201
        rel_ref = s2.request("POST", "/releases", token="tok-feed", idempotency_key="s2-rel-ref", json_body={
            "ecosystem": "heron", "package": "libh", "version": "2.0.0", "day": 1,
        })
        assert_error(rel_ref, 409, "already_released")

        # Yank heron libh 2.0
        yk = s2.request("POST", "/yanks", token="tok-feed", idempotency_key="s2-yk", json_body={
            "ecosystem": "heron", "package": "libh", "version": "2.0", "day": 2,
        })
        assert yk.status == 200

        # Advisory on heron libh < 2.0
        assert s2.request("POST", "/advisories", token="tok-feed", idempotency_key="s2-adv", json_body={
            "advisory_id": "A-S2", "ecosystem": "heron", "package": "libh",
            "ranges": [{"introduced": "1.0", "fixed": "2.0"}],
            "severity": 90, "likelihood": 400, "day": 3,
        }).status == 201

        # Scan d1 with non-canonical '0!1.0.0', freeze d1 on day [10, 10], exploit A-S2, rotate t1 token, plan on day 7
        assert s2.request("POST", "/deployments/d1/scans", token="tok-scanner", idempotency_key="s2-scan", json_body={
            "day": 4, "packages": [{"ecosystem": "heron", "package": "libh", "version": "0!1.0.0"}],
        }).status == 200
        assert s2.request("POST", "/freezes", token="tok-t1", idempotency_key="s2-fr", json_body={
            "deployment_id": "d1", "from": 10, "until": 10, "day": 5,
        }).status == 201
        assert s2.request("POST", "/advisories/A-S2/exploited", token="tok-feed", idempotency_key="s2-exp", json_body={
            "day": 6,
        }).status == 200
        assert s2.request("POST", "/tokens", token="tok-ops", idempotency_key="s2-tok", json_body={
            "team_id": "t1", "token": "tok-t1-s2", "day": 7,
        }).status == 200
        plan_s2 = s2.request("POST", "/plans", token="tok-ops", idempotency_key="s2-plan", json_body={
            "day": 9, "slots": 1,
        })
        assert plan_s2.status == 201

        s2_export = s2.request("GET", "/_test/export", timeout=10.0)
        assert s2_export.status == 200

        # Import Stage 2 export into Stage 3
        imp = client.request("POST", "/_test/import", raw_body=s2_export.raw, timeout=10.0)
        assert imp.status == 204

        # Preserved ecosystems, non-canonical scan text, via=[package] (requires=[]), and highest day=9
        dep1 = client.request("GET", "/deployments/d1", token="tok-t1-s2").json()["deployment"]
        assert dep1["packages"] == [{"ecosystem": "heron", "package": "libh", "version": "0!1.0.0"}]
        assert dep1["last_scan_day"] == 4

        exps = client.request("GET", "/exposures", token="tok-ops").json()["exposures"]
        assert len(exps) == 1
        assert exps[0]["ecosystem"] == "heron"
        assert exps[0]["via"] == ["libh"]
        assert exps[0]["opened_day"] == 4 and exps[0]["fix_by"] == 11 and exps[0]["exploited"] is True

        # Old rotated token stays invalid & taken
        assert_error(client.request("GET", "/deployments/d1", token="tok-t1"), 401, "unauthenticated")
        assert_error(
            client.request("POST", "/tokens", token="tok-ops", json_body={"team_id": "t1", "token": "tok-t1", "day": 9}),
            409, "token_taken",
        )

        # Verbatim idempotency replay of Stage 2 responses (e.g. Stage 2 POST /releases WITHOUT 'requires')
        rep_rel = client.request("POST", "/releases", token="tok-feed", idempotency_key="s2-rel-h1", json_body={
            "ecosystem": "heron", "package": "libh", "version": "1.0", "day": 1,
        })
        assert rep_rel.status == 201 and rep_rel.json() == rel_h1.json()
        assert "requires" not in rep_rel.json()["release"]

        rep_ref = client.request("POST", "/releases", token="tok-feed", idempotency_key="s2-rel-ref", json_body={
            "ecosystem": "heron", "package": "libh", "version": "2.0.0", "day": 1,
        })
        assert rep_ref.status == 409 and rep_ref.json() == rel_ref.json()

        rep_plan = client.request("POST", "/plans", token="tok-ops", idempotency_key="s2-plan", json_body={
            "day": 9, "slots": 1,
        })
        assert rep_plan.status == 201 and rep_plan.json() == plan_s2.json()

        # Imported as_of floor: as_of == 9 succeeds, as_of < 9 returns 422 validation_failed on all 3 endpoints
        assert client.request("GET", "/summary", token="tok-ops", query={"as_of": 9}).status == 200
        assert client.request("GET", "/exposures", token="tok-ops", query={"as_of": 9}).status == 200
        assert client.request("GET", "/deployments/d1", token="tok-t1-s2", query={"as_of": 9}).status == 200
        for too_early in [0, 8]:
            assert_error(client.request("GET", "/summary", token="tok-ops", query={"as_of": too_early}), 422, "validation_failed")
            assert_error(client.request("GET", "/exposures", token="tok-ops", query={"as_of": too_early}), 422, "validation_failed")
            assert_error(client.request("GET", "/deployments/d1", token="tok-t1-s2", query={"as_of": too_early}), 422, "validation_failed")

        # Advance Stage 3 quarter from day 9 -> day 12 (freeze on day 10 and yank on 2.0 remain active!)
        p10 = client.request("POST", "/plans", token="tok-ops", json_body={"day": 10, "slots": 5})
        assert p10.status == 201 and p10.json()["plan"]["upgrades"] == []  # d1 frozen on day 10!

        assert client.request("POST", "/releases", token="tok-feed", json_body={
            "ecosystem": "heron", "package": "app", "version": "1.0", "day": 12,
            "requires": [{"package": "libh", "range": {"introduced": "1.0", "fixed": None}}],
        }).status == 201
        assert client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
            "day": 12,
            "packages": [
                {"ecosystem": "heron", "package": "libh", "version": "0!1.0.0"},
                {"ecosystem": "heron", "package": "app", "version": "1.0"},
            ],
        }).status == 200

        # as_of=9..12 succeed (reflecting day 9 vs day 12 via!), while as_of=8 STILL fails 422!
        assert client.request("GET", "/exposures", token="tok-ops", query={"as_of": 9}).json()["exposures"][0]["via"] == ["libh"]
        assert client.request("GET", "/exposures", token="tok-ops", query={"as_of": 12}).json()["exposures"][0]["via"] == ["app"]
        assert_error(client.request("GET", "/summary", token="tok-ops", query={"as_of": 8}), 422, "validation_failed")

        # Stage 3 export -> reset -> import preserves the Stage 2 floor (>= 9) AND Stage 3 history;
        # a fresh POST /_test/reset clears the floor back to 0.
        s3_export = client.request("GET", "/_test/export", timeout=10.0)
        assert s3_export.status == 200
        assert client.request("POST", "/_test/reset", json_body=topo, timeout=10.0).status == 204
        assert client.request("GET", "/summary", token="tok-ops", query={"as_of": 0}).status == 200
        assert client.request("POST", "/_test/import", raw_body=s3_export.raw, timeout=10.0).status == 204
        assert_error(client.request("GET", "/summary", token="tok-ops", query={"as_of": 8}), 422, "validation_failed")
        assert client.request("GET", "/exposures", token="tok-ops", query={"as_of": 9}).json()["exposures"][0]["via"] == ["libh"]
        assert client.request("GET", "/exposures", token="tok-ops", query={"as_of": 12}).json()["exposures"][0]["via"] == ["app"]


def test_stage3_export_import_roundtrip_and_invalid_payloads(
    client: ExposureClient, reset_state: dict,
) -> None:
    """Stage 3 export -> reset -> import preserves requires, via, and multi-day as_of history."""
    assert client.request("POST", "/releases", token="tok-feed", json_body={
        "ecosystem": "wren", "package": "libz", "version": "1.0.0", "day": 1,
    }).status == 201
    assert client.request("POST", "/releases", token="tok-feed", json_body={
        "ecosystem": "wren", "package": "app", "version": "1.0.0", "day": 1,
        "requires": [{"package": "libz", "range": {"introduced": "1.0.0", "fixed": None}}],
    }).status == 201
    assert client.request("POST", "/advisories", token="tok-feed", json_body={
        "advisory_id": "A1", "ecosystem": "wren", "package": "libz",
        "ranges": [{"introduced": "1.0.0", "fixed": "2.0.0"}],
        "severity": 80, "likelihood": 100, "day": 1,
    }).status == 201
    assert client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
        "day": 2, "packages": [{"ecosystem": "wren", "package": "libz", "version": "1.0.0"}],
    }).status == 200
    assert client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
        "day": 4,
        "packages": [
            {"ecosystem": "wren", "package": "libz", "version": "1.0.0"},
            {"ecosystem": "wren", "package": "app", "version": "1.0.0"},
        ],
    }).status == 200

    snap = client.request("GET", "/_test/export", timeout=10.0)
    assert snap.status == 200

    assert client.request("POST", "/_test/reset", json_body=default_topology(), timeout=10.0).status == 204
    for bad_raw in [b"{bad", b'{"unknown": 1}', b"[]"]:
        assert_error(client.request("POST", "/_test/import", raw_body=bad_raw, timeout=10.0), 422, "validation_failed")
    assert client.request("GET", "/summary", token="tok-ops").json()["day"] == 0

    assert client.request("POST", "/_test/import", raw_body=snap.raw, timeout=10.0).status == 204
    assert client.request("GET", "/exposures", token="tok-ops", query={"as_of": 2}).json()["exposures"][0]["via"] == ["libz"]
    assert client.request("GET", "/exposures", token="tok-ops", query={"as_of": 4}).json()["exposures"][0]["via"] == ["app"]


def test_stage3_restart_persistence_and_concurrent_as_of(
    client: ExposureClient, base_url: str, restart_cmd: str, reset_state: dict,
) -> None:
    """Verify Stage 3 requires, via, and multi-day as_of history survive SIGKILL and concurrent reads/writes."""
    assert client.request("POST", "/releases", token="tok-feed", json_body={
        "ecosystem": "wren", "package": "base", "version": "1.0.0", "day": 1,
    }).status == 201

    # Concurrent releases with requires + concurrent reads
    def pub_rel(i: int) -> int:
        return client.request("POST", "/releases", token="tok-feed", json_body={
            "ecosystem": "wren", "package": f"dep-{i:02d}", "version": "1.0.0", "day": 1,
            "requires": [{"package": "base", "range": {"introduced": "1.0.0", "fixed": None}}],
        }).status

    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        codes = list(pool.map(pub_rel, range(20)))
    assert all(c == 201 for c in codes)

    if not restart_cmd:
        pytest.skip("Set --restart-cmd or EXPOSURE_RESTART_CMD to verify Stage 3 SIGKILL persistence.")

    assert client.request("POST", "/advisories", token="tok-feed", json_body={
        "advisory_id": "A-BASE", "ecosystem": "wren", "package": "base",
        "ranges": [{"introduced": "1.0.0", "fixed": "2.0.0"}],
        "severity": 75, "likelihood": 200, "day": 1,
    }).status == 201
    assert client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
        "day": 2, "packages": [{"ecosystem": "wren", "package": "base", "version": "1.0.0"}],
    }).status == 200
    assert client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
        "day": 4,
        "packages": [
            {"ecosystem": "wren", "package": "base", "version": "1.0.0"},
            {"ecosystem": "wren", "package": "dep-01", "version": "1.0.0"},
        ],
    }).status == 200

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

    # Verify historical as_of reconstructions & via survive SIGKILL intact
    assert client.request("GET", "/exposures", token="tok-ops", query={"as_of": 2}).json()["exposures"][0]["via"] == ["base"]
    assert client.request("GET", "/exposures", token="tok-ops", query={"as_of": 4}).json()["exposures"][0]["via"] == ["dep-01"]
    assert client.request("GET", "/deployments/d1", token="tok-t1", query={"as_of": 2}).json()["deployment"]["last_scan_day"] == 2
