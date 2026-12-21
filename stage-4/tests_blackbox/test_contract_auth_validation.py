"""Black-box tests for runtime contract, authentication, RBAC, validation, and precedence (Stage 2)."""
from __future__ import annotations

import copy
import pytest

from conftest import ExposureClient, assert_error, default_topology


def test_health_and_dashboard_no_auth_required(client: ExposureClient) -> None:
    resp = client.request("GET", "/health")
    assert resp.status == 200
    dash = client.request("GET", "/dashboard")
    assert dash.status == 200


def test_unauthenticated_requests_rejected(client: ExposureClient, reset_state: dict) -> None:
    endpoints = [
        ("POST", "/releases", {"package": "libz", "version": "1.0.0", "day": 0}),
        ("POST", "/advisories", {
            "advisory_id": "A1", "package": "libz",
            "ranges": [{"introduced": "1.0.0", "fixed": "1.1.0"}],
            "severity": 50, "likelihood": 100, "day": 0,
        }),
        ("POST", "/advisories/A1/exploited", {"day": 0}),
        ("POST", "/advisories/A1/amendments", {"day": 0, "severity": 50}),
        ("POST", "/advisories/A1/withdrawal", {"day": 0}),
        ("GET", "/advisories/A1", None),
        ("POST", "/deployments/d1/scans", {"day": 0, "packages": []}),
        ("GET", "/deployments/d1", None),
        ("POST", "/deployments/d1/changes", {"day": 0, "criticality": 2}),
        ("GET", "/exposures", None),
        ("POST", "/plans", {"day": 0, "slots": 1}),
        ("POST", "/tokens", {"team_id": "t1", "token": "new-tok", "day": 0}),
        ("GET", "/summary", None),
        ("POST", "/yanks", {"package": "libz", "version": "1.0.0", "day": 0}),
        ("POST", "/freezes", {"deployment_id": "d1", "from": 1, "until": 2, "day": 0}),
        ("POST", "/acceptances", {"deployment_id": "d1", "advisory_id": "A1", "until": 5, "day": 0}),
    ]
    for method, path, body in endpoints:
        kw = {"json_body": body} if body is not None else {}
        assert_error(client.request(method, path, **kw), 401, "unauthenticated")
        assert_error(client.request(method, path, auth_header="Basic abc", **kw), 401, "unauthenticated")
        assert_error(client.request(method, path, auth_header="Bearer ", **kw), 401, "unauthenticated")
        assert_error(client.request(method, path, token="unknown-token", **kw), 401, "unauthenticated")


def test_role_authorization_matrix_and_team_404_isolation(client: ExposureClient, reset_state: dict) -> None:
    # Seed one advisory for GET /advisories/A1 and exploited checks
    r = client.request(
        "POST", "/advisories", token="tok-feed",
        json_body={
            "advisory_id": "A1", "package": "libz",
            "ranges": [{"introduced": "1.0.0", "fixed": "1.2.0"}],
            "severity": 70, "likelihood": 100, "day": 0,
        },
    )
    assert r.status == 201

    # Forbidden calls per role
    forbidden_cases = [
        # team cannot mutate or read advisory/summary or other endpoints
        ("tok-t1", "POST", "/releases", {"package": "libz", "version": "1.0.0", "day": 0}),
        ("tok-t1", "POST", "/advisories", {"advisory_id": "A2", "package": "libz", "ranges": [{"introduced": None, "fixed": None}], "severity": 10, "likelihood": 10, "day": 0}),
        ("tok-t1", "POST", "/advisories/A1/exploited", {"day": 0}),
        ("tok-t1", "POST", "/advisories/A1/amendments", {"day": 0, "severity": 50}),
        ("tok-t1", "POST", "/advisories/A1/withdrawal", {"day": 0}),
        ("tok-t1", "POST", "/deployments/d1/scans", {"day": 0, "packages": []}),
        ("tok-t1", "POST", "/deployments/d1/changes", {"day": 0, "criticality": 2}),
        ("tok-t1", "POST", "/plans", {"day": 0, "slots": 1}),
        ("tok-t1", "POST", "/tokens", {"team_id": "t1", "token": "x1", "day": 0}),
        ("tok-t1", "GET", "/advisories/A1", None),
        ("tok-t1", "GET", "/summary", None),
        ("tok-t1", "POST", "/yanks", {"package": "libz", "version": "1.0.0", "day": 0}),
        # feed cannot scan, plan, change, freeze, token, or read deployments/exposures/advisories/summary
        ("tok-feed", "POST", "/deployments/d1/scans", {"day": 0, "packages": []}),
        ("tok-feed", "POST", "/deployments/d1/changes", {"day": 0, "criticality": 2}),
        ("tok-feed", "POST", "/freezes", {"deployment_id": "d1", "from": 1, "until": 2, "day": 0}),
        ("tok-feed", "POST", "/acceptances", {"deployment_id": "d1", "advisory_id": "A1", "until": 5, "day": 0}),
        ("tok-feed", "POST", "/plans", {"day": 0, "slots": 1}),
        ("tok-feed", "POST", "/tokens", {"role": "feed", "token": "x2", "day": 0}),
        ("tok-feed", "GET", "/deployments/d1", None),
        ("tok-feed", "GET", "/exposures", None),
        ("tok-feed", "GET", "/advisories/A1", None),
        ("tok-feed", "GET", "/summary", None),
        # scanner cannot release, yank, freeze, advisory, plan, change, token, or read deployments/exposures/advisories/summary
        ("tok-scanner", "POST", "/releases", {"package": "libz", "version": "1.0.0", "day": 0}),
        ("tok-scanner", "POST", "/yanks", {"package": "libz", "version": "1.0.0", "day": 0}),
        ("tok-scanner", "POST", "/advisories", {"advisory_id": "A2", "package": "libz", "ranges": [{"introduced": None, "fixed": None}], "severity": 10, "likelihood": 10, "day": 0}),
        ("tok-scanner", "POST", "/advisories/A1/exploited", {"day": 0}),
        ("tok-scanner", "POST", "/advisories/A1/amendments", {"day": 0, "severity": 50}),
        ("tok-scanner", "POST", "/advisories/A1/withdrawal", {"day": 0}),
        ("tok-scanner", "POST", "/deployments/d1/changes", {"day": 0, "criticality": 2}),
        ("tok-scanner", "POST", "/freezes", {"deployment_id": "d1", "from": 1, "until": 2, "day": 0}),
        ("tok-scanner", "POST", "/acceptances", {"deployment_id": "d1", "advisory_id": "A1", "until": 5, "day": 0}),
        ("tok-scanner", "POST", "/plans", {"day": 0, "slots": 1}),
        ("tok-scanner", "POST", "/tokens", {"role": "scanner", "token": "x3", "day": 0}),
        ("tok-scanner", "GET", "/deployments/d1", None),
        ("tok-scanner", "GET", "/exposures", None),
        ("tok-scanner", "GET", "/advisories/A1", None),
        ("tok-scanner", "GET", "/summary", None),
        # ops cannot publish releases/yanks/advisories/exploited or submit scans
        ("tok-ops", "POST", "/releases", {"package": "libz", "version": "1.0.0", "day": 0}),
        ("tok-ops", "POST", "/yanks", {"package": "libz", "version": "1.0.0", "day": 0}),
        ("tok-ops", "POST", "/advisories", {"advisory_id": "A2", "package": "libz", "ranges": [{"introduced": None, "fixed": None}], "severity": 10, "likelihood": 10, "day": 0}),
        ("tok-ops", "POST", "/advisories/A1/exploited", {"day": 0}),
        ("tok-ops", "POST", "/advisories/A1/amendments", {"day": 0, "severity": 50}),
        ("tok-ops", "POST", "/advisories/A1/withdrawal", {"day": 0}),
        ("tok-ops", "POST", "/deployments/d1/scans", {"day": 0, "packages": []}),
    ]
    for tok, method, path, body in forbidden_cases:
        kw = {"json_body": body} if body is not None else {}
        assert_error(client.request(method, path, token=tok, **kw), 403, "forbidden")

    # Another team's deployment is 404 to a team, not 403
    assert_error(client.request("GET", "/deployments/d3", token="tok-t1"), 404, "not_found")
    assert_error(client.request("GET", "/exposures", token="tok-t1", query={"deployment_id": "d3"}), 404, "not_found")
    # Own deployment succeeds
    assert client.request("GET", "/deployments/d1", token="tok-t1").status == 200
    assert client.request("GET", "/deployments/d3", token="tok-ops").status == 200


def test_reset_validation_preserves_existing_state(client: ExposureClient, reset_state: dict) -> None:
    # Seed state so we can verify failed reset does not erase it
    assert client.request(
        "POST", "/releases", token="tok-feed",
        json_body={"package": "libz", "version": "1.0.0", "day": 5},
    ).status == 201

    base = default_topology()
    bad_payloads = []

    # Duplicate team_id
    p = copy.deepcopy(base)
    p["teams"].append({"team_id": "t1", "token": "tok-t3"})
    bad_payloads.append(p)

    # Duplicate deployment_id
    p = copy.deepcopy(base)
    p["deployments"].append({"deployment_id": "d1", "team_id": "t2", "criticality": 1, "windows": [0]})
    bad_payloads.append(p)

    # Duplicate token across roles/teams
    p = copy.deepcopy(base)
    p["ops_token"] = "tok-feed"
    bad_payloads.append(p)

    p = copy.deepcopy(base)
    p["teams"][1]["token"] = "tok-t1"
    bad_payloads.append(p)

    # Empty token
    p = copy.deepcopy(base)
    p["scanner_token"] = ""
    bad_payloads.append(p)

    # Unknown team_id on deployment
    p = copy.deepcopy(base)
    p["deployments"][0]["team_id"] = "t-missing"
    bad_payloads.append(p)

    # Criticality boundaries & bool
    for bad_crit in [0, 6, True, "3", 2.5]:
        p = copy.deepcopy(base)
        p["deployments"][0]["criticality"] = bad_crit
        bad_payloads.append(p)

    # Windows boundaries & duplicates & bool
    for bad_win in [[], [7], [-1], [1, 1], [True], "0"]:
        p = copy.deepcopy(base)
        p["deployments"][0]["windows"] = bad_win
        bad_payloads.append(p)

    # Extra unknown fields at root and nested levels
    p = copy.deepcopy(base)
    p["extra"] = 1
    bad_payloads.append(p)

    p = copy.deepcopy(base)
    p["teams"][0]["extra"] = 1
    bad_payloads.append(p)

    p = copy.deepcopy(base)
    p["deployments"][0]["extra"] = 1
    bad_payloads.append(p)

    for bad in bad_payloads:
        assert_error(client.request("POST", "/_test/reset", json_body=bad), 422, "validation_failed")

    # Malformed JSON
    assert_error(client.request("POST", "/_test/reset", raw_body=b"{not json"), 422, "validation_failed")

    # Existing state must remain untouched (highest day is still 5)
    summary = client.request("GET", "/summary", token="tok-ops")
    assert summary.status == 200
    assert summary.json()["day"] == 5


def test_version_range_name_id_and_strict_schema_validation(client: ExposureClient, reset_state: dict) -> None:
    # Valid edge versions: 0.0.0 and 999999999.0.1
    assert client.request(
        "POST", "/releases", token="tok-feed",
        json_body={"package": "a", "version": "0.0.0", "day": 0},
    ).status == 201
    assert client.request(
        "POST", "/releases", token="tok-feed",
        json_body={"package": "a" * 64, "version": "999999999.0.1", "day": 0},
    ).status == 201

    invalid_versions = [
        "01.0.0", "1.02.0", "1.0.03", "1.0", "1", "1.0.0.1",
        "1.0.0-alpha", "v1.0.0", "1000000000.0.0", " 1.0.0", "1.0.0 ", "-1.0.0", "",
    ]
    for ver in invalid_versions:
        assert_error(
            client.request("POST", "/releases", token="tok-feed", json_body={"package": "libz", "version": ver, "day": 0}),
            422, "validation_failed",
        )

    invalid_packages = ["", "-libz", "Libz", "lib_z", "lib.z", "a" * 65, "lib z"]
    for pkg in invalid_packages:
        assert_error(
            client.request("POST", "/releases", token="tok-feed", json_body={"package": pkg, "version": "1.0.0", "day": 0}),
            422, "validation_failed",
        )

    # Extra fields & bool-as-int on releases
    assert_error(
        client.request("POST", "/releases", token="tok-feed", json_body={"package": "libz", "version": "1.0.0", "day": 0, "extra": 1}),
        422, "validation_failed",
    )
    assert_error(
        client.request("POST", "/releases", token="tok-feed", json_body={"package": "libz", "version": "1.0.0", "day": True}),
        422, "validation_failed",
    )
    assert_error(
        client.request("POST", "/releases", token="tok-feed", json_body={"package": "libz", "version": "1.0.0", "day": -1}),
        422, "validation_failed",
    )
    assert_error(
        client.request("POST", "/releases", token="tok-feed", raw_body=b"{bad"),
        422, "validation_failed",
    )

    # Advisory validation: ids, ranges, severity, likelihood, extra fields
    for bad_adv_id in ["", "A/1", "A 1", "A" * 65]:
        assert_error(
            client.request("POST", "/advisories", token="tok-feed", json_body={
                "advisory_id": bad_adv_id, "package": "libz",
                "ranges": [{"introduced": "1.0.0", "fixed": "1.1.0"}],
                "severity": 50, "likelihood": 50, "day": 0,
            }),
            422, "validation_failed",
        )

    # Ranges: 0, 11, introduced == fixed, introduced > fixed, extra field on range
    bad_range_lists = [
        [],
        [{"introduced": "1.0.0", "fixed": "1.1.0"}] * 11,
        [{"introduced": "1.2.0", "fixed": "1.2.0"}],
        [{"introduced": "1.10.0", "fixed": "1.9.0"}],
        [{"introduced": "1.0.0", "fixed": "1.1.0", "extra": 1}],
    ]
    for ranges in bad_range_lists:
        assert_error(
            client.request("POST", "/advisories", token="tok-feed", json_body={
                "advisory_id": "A-bad", "package": "libz",
                "ranges": ranges, "severity": 50, "likelihood": 50, "day": 0,
            }),
            422, "validation_failed",
        )

    # Severity / likelihood boundaries & bools
    for sev, lik in [(-1, 0), (101, 0), (True, 0), (0, -1), (0, 1001), (0, False)]:
        assert_error(
            client.request("POST", "/advisories", token="tok-feed", json_body={
                "advisory_id": "A-bad", "package": "libz",
                "ranges": [{"introduced": None, "fixed": None}],
                "severity": sev, "likelihood": lik, "day": 0,
            }),
            422, "validation_failed",
        )

    # Valid null-bounded ranges
    assert client.request("POST", "/advisories", token="tok-feed", json_body={
        "advisory_id": "A_ok.1:2-3", "package": "libz",
        "ranges": [
            {"introduced": None, "fixed": "1.0.0"},
            {"introduced": "2.0.0", "fixed": None},
            {"introduced": None, "fixed": None},
        ],
        "severity": 0, "likelihood": 1000, "day": 0,
    }).status == 201


def test_request_check_precedence_order(client: ExposureClient, reset_state: dict) -> None:
    """Verify exact order: token -> permission -> path ids -> body -> repeated key -> stale_time -> state."""
    # Advance highest accepted day to 10 via release on day 10
    assert client.request(
        "POST", "/releases", token="tok-feed", idempotency_key="rel-day10",
        json_body={"package": "libz", "version": "1.0.0", "day": 10},
    ).status == 201

    # Record a valid call at day 10 with key 'k-valid' for replay precedence test later
    r_prev = client.request(
        "POST", "/releases", token="tok-feed", idempotency_key="k-valid",
        json_body={"package": "libz", "version": "1.1.0", "day": 10},
    )
    assert r_prev.status == 201

    # 1. Token (401) beats permission (403), path id (404), body (422)
    assert_error(
        client.request("POST", "/deployments/unknown-dep/scans", token="bad-tok", idempotency_key="", raw_body=b"{"),
        401, "unauthenticated",
    )

    # 2. Permission (403) beats path id (404), body (422), missing idempotency key
    assert_error(
        client.request("POST", "/deployments/unknown-dep/scans", token="tok-feed", idempotency_key=None, raw_body=b"{"),
        403, "forbidden",
    )

    # 3. Path id (404) beats body (422) and missing idempotency key
    assert_error(
        client.request("POST", "/deployments/unknown-dep/scans", token="tok-scanner", idempotency_key=None, raw_body=b"{"),
        404, "not_found",
    )
    assert_error(
        client.request("POST", "/advisories/unknown-adv/exploited", token="tok-feed", idempotency_key=None, json_body={"day": -1}),
        404, "not_found",
    )
    assert_error(
        client.request("POST", "/deployments/unknown-dep/changes", token="tok-ops", idempotency_key=None, json_body={}),
        404, "not_found",
    )

    # 4. Body validation (422) beats repeated key (409 idempotency_key_reuse)
    # Also a failure at step 3/4 must NOT record the key in idempotency store.
    assert_error(
        client.request("POST", "/releases", token="tok-feed", idempotency_key="k-step4-unused", json_body={"package": "BAD", "version": "1.0.0", "day": 10}),
        422, "validation_failed",
    )
    assert client.request(
        "POST", "/releases", token="tok-feed", idempotency_key="k-step4-unused",
        json_body={"package": "libz", "version": "1.1.5", "day": 10},
    ).status == 201

    assert_error(
        client.request("POST", "/releases", token="tok-feed", idempotency_key="k-valid", json_body={"package": "BAD", "version": "1.0.0", "day": 10}),
        422, "validation_failed",
    )
    # Original key must still replay cleanly after that 422
    r_replay = client.request(
        "POST", "/releases", token="tok-feed", idempotency_key="k-valid",
        json_body={"package": "libz", "version": "1.1.0", "day": 10},
    )
    assert r_replay.status == 201
    assert r_replay.json() == r_prev.json()

    # 5. Repeated key (replay or 409 idempotency_key_reuse) beats stale_time (409): advance day to 20, then replay/reuse day=10 key
    assert client.request(
        "POST", "/releases", token="tok-feed",
        json_body={"package": "libz", "version": "1.2.0", "day": 20},
    ).status == 201
    r_replay_stale = client.request(
        "POST", "/releases", token="tok-feed", idempotency_key="k-valid",
        json_body={"package": "libz", "version": "1.1.0", "day": 10},
    )
    assert r_replay_stale.status == 201
    assert r_replay_stale.json() == r_prev.json()
    assert_error(
        client.request("POST", "/releases", token="tok-feed", idempotency_key="k-valid", json_body={"package": "libz", "version": "1.9.0", "day": 10}),
        409, "idempotency_key_reuse",
    )

    # 6. stale_time (409) beats state checks (already_released / body team_id not_found), and step-6 409 is recorded for replay
    r_stale = client.request("POST", "/releases", token="tok-feed", idempotency_key="k-stale-ref", json_body={"package": "libz", "version": "1.0.0", "day": 5})
    assert_error(r_stale, 409, "stale_time")
    assert client.request("POST", "/releases", token="tok-feed", idempotency_key="k-stale-ref", json_body={"package": "libz", "version": "1.0.0", "day": 5}).status == 409
    assert_error(
        client.request("POST", "/tokens", token="tok-ops", json_body={"team_id": "missing-team", "token": "tok-new", "day": 5}),
        409, "stale_time",
    )
