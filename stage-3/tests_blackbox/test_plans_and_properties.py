"""Black-box tests for POST /plans invariants and metamorphic/property checks (§§ 1, 10, 14)."""
from __future__ import annotations

import pytest

from conftest import ExposureClient, assert_error


def _parse_ver(v: str) -> tuple[int, int, int]:
    a, b, c = v.split(".")
    return int(a), int(b), int(c)


def _in_ranges(v: str, ranges: list[dict]) -> bool:
    vt = _parse_ver(v)
    for r in ranges:
        lo = _parse_ver(r["introduced"]) if r["introduced"] is not None else None
        hi = _parse_ver(r["fixed"]) if r["fixed"] is not None else None
        if (lo is None or vt >= lo) and (hi is None or vt < hi):
            return True
    return False


def test_plan_validation_duplicates_and_non_mutation(client: ExposureClient, reset_state: dict) -> None:
    # Seed released package and exposure on d1 (windows [0, 3])
    assert client.request("POST", "/releases", token="tok-feed", json_body={"package": "libz", "version": "1.0.0", "day": 0}).status == 201
    assert client.request("POST", "/releases", token="tok-feed", json_body={"package": "libz", "version": "1.2.0", "day": 0}).status == 201
    assert client.request("POST", "/advisories", token="tok-feed", json_body={
        "advisory_id": "A1", "package": "libz",
        "ranges": [{"introduced": "1.0.0", "fixed": "1.2.0"}],
        "severity": 80, "likelihood": 200, "day": 0,
    }).status == 201
    assert client.request(
        "POST", "/deployments/d1/scans", token="tok-scanner",
        json_body={"day": 0, "packages": [{"package": "libz", "version": "1.0.0"}]},
    ).status == 200

    # Validation: slots out of [0, 1000] or bool
    for bad_slots in [-1, 1001, True, "5"]:
        assert_error(
            client.request("POST", "/plans", token="tok-ops", json_body={"day": 0, "slots": bad_slots}),
            422, "validation_failed",
        )

    # slots = 0 yields empty upgrades
    p0 = client.request("POST", "/plans", token="tok-ops", json_body={"day": 0, "slots": 0})
    assert p0.status == 201
    assert p0.json() == {"plan": {"day": 0, "slots": 0, "upgrades": []}}

    # Second plan on same day -> 409 already_planned
    assert_error(
        client.request("POST", "/plans", token="tok-ops", json_body={"day": 0, "slots": 5}),
        409, "already_planned",
    )

    # Plan on day=3 (3 mod 7 == 3, in d1 windows [0, 3]) with max boundary slots=1000 selects d1 libz -> 1.2.0
    p3 = client.request("POST", "/plans", token="tok-ops", json_body={"day": 3, "slots": 1000})
    assert p3.status == 201
    plan3 = p3.json()["plan"]
    assert plan3 == {
        "day": 3,
        "slots": 1000,
        "upgrades": [{"deployment_id": "d1", "ecosystem": "plain", "package": "libz", "version": "1.2.0"}],
    }

    # Invariant 1: plan did NOT change what d1 runs or close its exposure
    dep1 = client.request("GET", "/deployments/d1", token="tok-t1").json()["deployment"]
    assert dep1["packages"] == [{"ecosystem": "plain", "package": "libz", "version": "1.0.0"}]
    assert len(client.request("GET", "/exposures", token="tok-t1").json()["exposures"]) == 1


def test_plan_invariants_windows_newer_released_completeness_and_changes(client: ExposureClient, reset_state: dict) -> None:
    # Deployments: d1 (t1, crit 3, [0,3]), d2 (t1, crit 5, [1,4]), d3 (t2, crit 2, [0,6])
    releases = [
        ("pkg-a", "1.0.0"), ("pkg-a", "1.1.0"), ("pkg-a", "1.2.0"),
        ("pkg-b", "2.0.0"), ("pkg-b", "2.1.0"),
        ("pkg-c", "1.0.0"),  # no newer release exists for pkg-c!
    ]
    for pkg, ver in releases:
        assert client.request("POST", "/releases", token="tok-feed", json_body={"package": pkg, "version": ver, "day": 0}).status == 201

    advisories = [
        # pkg-a has two advisories: A1 closed at 1.1.0, A2 closed at 1.2.0
        {"advisory_id": "A1", "package": "pkg-a", "ranges": [{"introduced": "1.0.0", "fixed": "1.1.0"}], "severity": 60, "likelihood": 100, "day": 0},
        {"advisory_id": "A2", "package": "pkg-a", "ranges": [{"introduced": "1.0.0", "fixed": "1.2.0"}], "severity": 80, "likelihood": 100, "day": 0},
        # pkg-b fixed at 2.1.0
        {"advisory_id": "B1", "package": "pkg-b", "ranges": [{"introduced": "2.0.0", "fixed": "2.1.0"}], "severity": 95, "likelihood": 300, "day": 0},
        # pkg-c has NO newer fixed release
        {"advisory_id": "C1", "package": "pkg-c", "ranges": [{"introduced": "1.0.0", "fixed": None}], "severity": 99, "likelihood": 900, "day": 0},
    ]
    for adv in advisories:
        assert client.request("POST", "/advisories", token="tok-feed", json_body=adv).status == 201

    # d1 runs pkg-a 1.0.0, pkg-b 2.0.0, pkg-c 1.0.0
    # d2 runs pkg-a 1.0.0 (window [1, 4])
    # d3 runs pkg-b 2.0.0 (window [0, 6])
    assert client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
        "day": 0, "packages": [
            {"package": "pkg-a", "version": "1.0.0"},
            {"package": "pkg-b", "version": "2.0.0"},
            {"package": "pkg-c", "version": "1.0.0"},
        ],
    }).status == 200
    assert client.request("POST", "/deployments/d2/scans", token="tok-scanner", json_body={
        "day": 0, "packages": [{"package": "pkg-a", "version": "1.0.0"}],
    }).status == 200
    assert client.request("POST", "/deployments/d3/scans", token="tok-scanner", json_body={
        "day": 0, "packages": [{"package": "pkg-b", "version": "2.0.0"}],
    }).status == 200

    # Move d2's window from [1, 4] to [0] on day 1 before asking for plan on day 7 (7 mod 7 == 0)
    assert client.request("POST", "/deployments/d2/changes", token="tok-ops", json_body={"day": 1, "windows": [0]}).status == 200

    # On day 7 (mod 7 == 0): d1 [0,3], d2 [0], d3 [0,6] are ALL in window.
    # Eligible closable (dep, pkg) pairs: (d1, pkg-a), (d1, pkg-b), (d2, pkg-a), (d3, pkg-b) => 4 pairs.
    # (d1, pkg-c) has NO newer released version and MUST NOT be upgraded.
    plan_resp = client.request("POST", "/plans", token="tok-ops", json_body={"day": 7, "slots": 10})
    assert plan_resp.status == 201
    plan = plan_resp.json()["plan"]
    upgrades = plan["upgrades"]
    assert len(upgrades) == 4  # completeness: slots=10, all 4 closable pairs must be upgraded, pkg-c not upgradable

    # Verify every rule-3 constraint
    seen_pairs = set()
    deployments = {
        did: client.request("GET", f"/deployments/{did}", token="tok-ops").json()["deployment"]
        for did in ["d1", "d2", "d3"]
    }
    released_map = {"pkg-a": {"1.0.0", "1.1.0", "1.2.0"}, "pkg-b": {"2.0.0", "2.1.0"}, "pkg-c": {"1.0.0"}}
    for up in upgrades:
        did, eco, pkg, ver = up["deployment_id"], up["ecosystem"], up["package"], up["version"]
        assert eco == "plain"
        assert (did, eco, pkg) not in seen_pairs
        seen_pairs.add((did, eco, pkg))
        dep = deployments[did]
        assert (7 % 7) in dep["windows"]
        cur = {(p["ecosystem"], p["package"]): p["version"] for p in dep["packages"]}[(eco, pkg)]
        assert ver in released_map[pkg]
        assert _parse_ver(ver) > _parse_ver(cur)

    # Verify day 8 (8 mod 7 == 1): d1 [0,3], d2 [0], d3 [0,6] -> NONE in window!
    p8 = client.request("POST", "/plans", token="tok-ops", json_body={"day": 8, "slots": 5})
    assert p8.status == 201
    assert p8.json()["plan"]["upgrades"] == []


def test_read_endpoints_are_repeat_safe_and_consistent(client: ExposureClient, reset_state: dict) -> None:
    assert client.request("POST", "/releases", token="tok-feed", json_body={"package": "libz", "version": "1.0.0", "day": 1}).status == 201
    assert client.request("POST", "/advisories", token="tok-feed", json_body={
        "advisory_id": "A1", "package": "libz",
        "ranges": [{"introduced": "1.0.0", "fixed": "1.1.0"}],
        "severity": 50, "likelihood": 100, "day": 1,
    }).status == 201
    assert client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
        "day": 1, "packages": [{"package": "libz", "version": "1.0.0"}],
    }).status == 200

    # Repeat-safe read endpoints return identical JSON across repeated calls
    for method, path, tok in [
        ("GET", "/deployments/d1", "tok-t1"),
        ("GET", "/advisories/A1", "tok-ops"),
        ("GET", "/exposures", "tok-ops"),
        ("GET", "/summary", "tok-ops"),
    ]:
        first = client.request(method, path, token=tok)
        second = client.request(method, path, token=tok)
        assert first.status == 200 and second.status == 200
        assert first.json() == second.json()
