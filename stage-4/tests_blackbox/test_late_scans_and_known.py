"""Black-box tests for Stage 4 late scans (14-day window) and bitemporal 'known' queries."""
from __future__ import annotations

from conftest import ExposureClient, assert_error


def test_late_scan_14_day_window_vs_strict_other_endpoints(
    client: ExposureClient, reset_state: dict,
) -> None:
    """Scans allow day >= highest_day - 14; all other operational POSTs strictly require day >= highest_day."""
    assert client.request("POST", "/releases", token="tok-feed", json_body={"package": "libz", "version": "1.0.0", "day": 1}).status == 201
    assert client.request("POST", "/releases", token="tok-feed", json_body={"package": "libz", "version": "2.0.0", "day": 1}).status == 201
    assert client.request("POST", "/advisories", token="tok-feed", json_body={
        "advisory_id": "A1", "package": "libz",
        "ranges": [{"introduced": "1.0.0", "fixed": "2.0.0"}],
        "severity": 50, "likelihood": 100, "day": 1,
    }).status == 201
    assert client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
        "day": 1, "packages": [{"package": "libz", "version": "1.0.0"}],
    }).status == 200

    # Advance highest_accepted_day to 20
    assert client.request("POST", "/releases", token="tok-feed", json_body={"package": "bump", "version": "1.0.0", "day": 20}).status == 201

    # Scan at day 5 (20 - 15) -> 409 stale_time; day -1 -> 422
    assert_error(
        client.request("POST", "/deployments/d2/scans", token="tok-scanner", json_body={"day": -1, "packages": []}),
        422, "validation_failed",
    )
    assert_error(
        client.request("POST", "/deployments/d2/scans", token="tok-scanner", json_body={
            "day": 5, "packages": [{"package": "libz", "version": "1.0.0"}],
        }),
        409, "stale_time",
    )
    # Scan at exact boundary day 6 (20 - 14) -> 200, and highest_accepted_day stays 20!
    sc6 = client.request("POST", "/deployments/d2/scans", token="tok-scanner", json_body={
        "day": 6, "packages": [{"package": "libz", "version": "1.0.0"}],
    })
    assert sc6.status == 200
    assert client.request("GET", "/summary", token="tok-ops").json()["day"] == 20

    # Every other operational POST at day 19 (< 20) must return 409 stale_time
    non_scan_stale = [
        ("tok-feed", "/releases", {"package": "bump", "version": "2.0.0", "day": 19}),
        ("tok-feed", "/yanks", {"package": "libz", "version": "2.0.0", "day": 19}),
        ("tok-feed", "/advisories", {"advisory_id": "A2", "package": "libz", "ranges": [{"introduced": None, "fixed": None}], "severity": 10, "likelihood": 10, "day": 19}),
        ("tok-feed", "/advisories/A1/amendments", {"day": 19, "severity": 60}),
        ("tok-feed", "/advisories/A1/withdrawal", {"day": 19}),
        ("tok-feed", "/advisories/A1/exploited", {"day": 19}),
        ("tok-ops", "/deployments/d1/changes", {"day": 19, "criticality": 2}),
        ("tok-ops", "/freezes", {"deployment_id": "d1", "from": 25, "until": 26, "day": 19}),
        ("tok-ops", "/acceptances", {"deployment_id": "d1", "advisory_id": "A1", "until": 25, "day": 19}),
        ("tok-ops", "/plans", {"day": 19, "slots": 1}),
        ("tok-ops", "/tokens", {"team_id": "t2", "token": "tok-t2-late", "day": 19}),
    ]
    for tok, path, body in non_scan_stale:
        assert_error(client.request("POST", path, token=tok, json_body=body), 409, "stale_time")


def test_late_scan_bounded_interval_last_scan_day_split_and_opened_day_shift(
    client: ExposureClient, reset_state: dict,
) -> None:
    """Verify late scan interval scoping, opened_day shifting, splitting, via updates, and last_scan_day."""
    rels = [
        ("wren", "libz", "1.0.0", []),
        ("wren", "libz", "2.0.0", []),
        ("wren", "app", "1.0.0", [{"package": "libz", "range": {"introduced": "1.0.0", "fixed": None}}]),
    ]
    for eco, pkg, ver, reqs in rels:
        assert client.request("POST", "/releases", token="tok-feed", json_body={
            "ecosystem": eco, "package": pkg, "version": ver, "day": 1, "requires": reqs,
        }).status == 201
    assert client.request("POST", "/advisories", token="tok-feed", json_body={
        "advisory_id": "A1", "ecosystem": "wren", "package": "libz",
        "ranges": [{"introduced": "1.0.0", "fixed": "2.0.0"}],
        "severity": 90, "likelihood": 200, "day": 1,
    }).status == 201

    # d1: safe on day 10; d2: vulnerable on day 10; d3: vulnerable on day 3 & vulnerable on day 10
    assert client.request("POST", "/deployments/d3/scans", token="tok-scanner", json_body={
        "day": 3, "packages": [{"ecosystem": "wren", "package": "libz", "version": "1.0.0"}],
    }).status == 200
    assert client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
        "day": 10, "packages": [{"ecosystem": "wren", "package": "libz", "version": "2.0.0"}],
    }).status == 200
    assert client.request("POST", "/deployments/d2/scans", token="tok-scanner", json_body={
        "day": 10, "packages": [{"ecosystem": "wren", "package": "libz", "version": "1.0.0"}],
    }).status == 200
    assert client.request("POST", "/deployments/d3/scans", token="tok-scanner", json_body={
        "day": 10, "packages": [{"ecosystem": "wren", "package": "libz", "version": "1.0.0"}],
    }).status == 200

    # Advance day to 12; before late scans, d2 opened_day=10, d3 opened_day=3
    assert client.request("POST", "/releases", token="tok-feed", json_body={
        "ecosystem": "wren", "package": "bump", "version": "1.0.0", "day": 12,
    }).status == 201

    # 1. Late scan on d1 at day 4 (vulnerable + app) -> creates closed [4, 10) exposure without changing current d1!
    assert client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
        "day": 4,
        "packages": [
            {"ecosystem": "wren", "package": "libz", "version": "1.0.0"},
            {"ecosystem": "wren", "package": "app", "version": "1.0.0"},
        ],
    }).status == 200
    dep1_now = client.request("GET", "/deployments/d1", token="tok-t1").json()["deployment"]
    assert dep1_now["last_scan_day"] == 10
    assert dep1_now["packages"] == [{"ecosystem": "wren", "package": "libz", "version": "2.0.0"}]
    dep1_6 = client.request("GET", "/deployments/d1", token="tok-t1", query={"as_of": 6}).json()["deployment"]
    assert dep1_6["last_scan_day"] == 4
    assert [p["package"] for p in dep1_6["packages"]] == ["app", "libz"]
    ex_d1_6 = client.request("GET", "/exposures", token="tok-t1", query={"deployment_id": "d1", "as_of": 6}).json()["exposures"]
    assert len(ex_d1_6) == 1 and ex_d1_6[0]["opened_day"] == 4 and ex_d1_6[0]["via"] == ["app"]

    # 2. Late scan on d2 at day 5 (vulnerable + app) -> shifts d2's open exposure opened_day 10 -> 5 & fix_by 17 -> 12!
    # Also test same-day late scan on day 5: first scan safe, second scan vulnerable -> acceptance order wins!
    assert client.request("POST", "/deployments/d2/scans", token="tok-scanner", json_body={
        "day": 5, "packages": [{"ecosystem": "wren", "package": "libz", "version": "2.0.0"}],
    }).status == 200
    assert client.request("POST", "/deployments/d2/scans", token="tok-scanner", json_body={
        "day": 5,
        "packages": [
            {"ecosystem": "wren", "package": "libz", "version": "1.0.0"},
            {"ecosystem": "wren", "package": "app", "version": "1.0.0"},
        ],
    }).status == 200
    ex_d2_now = client.request("GET", "/exposures", token="tok-t1", query={"deployment_id": "d2"}).json()["exposures"]
    assert len(ex_d2_now) == 1 and ex_d2_now[0]["opened_day"] == 5 and ex_d2_now[0]["fix_by"] == 12
    assert ex_d2_now[0]["via"] == ["libz"]  # on day 10 d2 didn't have app!
    assert client.request("GET", "/exposures", token="tok-t1", query={"deployment_id": "d2", "as_of": 6}).json()["exposures"][0]["via"] == ["app"]

    # 3. Late scan on d3 at day 6 (safe 2.0.0) -> splits d3 exposure: [3, 6) closed, [10, now] opened_day=10!
    assert client.request("POST", "/deployments/d3/scans", token="tok-scanner", json_body={
        "day": 6, "packages": [{"ecosystem": "wren", "package": "libz", "version": "2.0.0"}],
    }).status == 200
    assert client.request("GET", "/exposures", token="tok-t2", query={"as_of": 4}).json()["exposures"][0]["opened_day"] == 3
    assert client.request("GET", "/exposures", token="tok-t2", query={"as_of": 6}).json()["exposures"] == []
    ex_d3_now = client.request("GET", "/exposures", token="tok-t2").json()["exposures"]
    assert len(ex_d3_now) == 1 and ex_d3_now[0]["opened_day"] == 10 and ex_d3_now[0]["fix_by"] == 17

    # 4. Deployment with NO later scan: d1 scans on day 12? No, test late scan at day 11 (after day 10) when H=12 -> updates current d1!
    sc11 = client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
        "day": 11, "packages": [{"ecosystem": "wren", "package": "libz", "version": "1.0.0"}],
    })
    assert sc11.status == 200
    assert sc11.json()["deployment"]["last_scan_day"] == 11
    ex_d1_now = client.request("GET", "/exposures", token="tok-t1", query={"deployment_id": "d1"}).json()["exposures"]
    assert len(ex_d1_now) == 1 and ex_d1_now[0]["opened_day"] == 11


def test_known_parameter_validation_and_check_precedence(
    client: ExposureClient, reset_state: dict,
) -> None:
    """Verify 'known' validation and precedence on GET /exposures and GET /summary."""
    assert client.request("POST", "/releases", token="tok-feed", json_body={"package": "libz", "version": "1.0.0", "day": 5}).status == 201

    # known without as_of -> 422
    assert_error(client.request("GET", "/exposures", token="tok-ops", query={"known": 5}), 422, "validation_failed")
    assert_error(client.request("GET", "/summary", token="tok-ops", query={"known": 5}), 422, "validation_failed")

    # Invalid known values (known < as_of, known > H, non-int, leading zero, bool, float, empty)
    for bad_known in [2, 6, -1, "", "abc", "1.5", "true", "05"]:
        assert_error(
            client.request("GET", "/exposures", token="tok-ops", query={"as_of": 3, "known": bad_known}),
            422, "validation_failed",
        )
        assert_error(
            client.request("GET", "/summary", token="tok-ops", query={"as_of": 3, "known": bad_known}),
            422, "validation_failed",
        )

    # Valid boundaries: known == as_of and known == H
    for k in [3, 5]:
        assert client.request("GET", "/exposures", token="tok-ops", query={"as_of": 3, "known": k}).status == 200
        assert client.request("GET", "/summary", token="tok-ops", query={"as_of": 3, "known": k}).status == 200

    # Precedence: 401 -> 403 -> 404 -> 422 (limit -> after -> ecosystem -> as_of -> known)
    assert_error(client.request("GET", "/summary", query={"known": 0}), 401, "unauthenticated")
    assert_error(client.request("GET", "/summary", token="tok-t1", query={"known": 0}), 403, "forbidden")
    assert_error(
        client.request("GET", "/exposures", token="tok-t1", query={"deployment_id": "d3", "as_of": -1, "known": -1}),
        404, "not_found",
    )
    assert_error(
        client.request("GET", "/exposures", token="tok-ops", query={"limit": 0, "as_of": 999, "known": 999}),
        422, "validation_failed",
    )
    assert_error(
        client.request("GET", "/exposures", token="tok-ops", query={"after": "bad", "as_of": 999, "known": 999}),
        422, "validation_failed",
    )
    assert_error(
        client.request("GET", "/exposures", token="tok-ops", query={"as_of": -1, "known": 5}),
        422, "validation_failed",
    )


def test_known_epistemic_cutoff_bitemporal_exposures_and_summary(
    client: ExposureClient, reset_state: dict,
) -> None:
    """Verify exact epistemic cutoff: prefix before the first accepted request with day > known."""
    for ver in ["1.0.0", "2.0.0"]:
        assert client.request("POST", "/releases", token="tok-feed", json_body={"package": "libz", "version": ver, "day": 1}).status == 201
    assert client.request("POST", "/advisories", token="tok-feed", json_body={
        "advisory_id": "A1", "package": "libz",
        "ranges": [{"introduced": "1.0.0", "fixed": "2.0.0"}],
        "severity": 50, "likelihood": 100, "day": 1,
    }).status == 201

    # Day 5: d1 scans safe 2.0.0
    assert client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
        "day": 5, "packages": [{"package": "libz", "version": "2.0.0"}],
    }).status == 200

    # Day 10: d2 scans vulnerable 1.0.0 (opened=10, fix_by=100)
    assert client.request("POST", "/deployments/d2/scans", token="tok-scanner", json_body={
        "day": 10, "packages": [{"package": "libz", "version": "1.0.0"}],
    }).status == 200

    # Day 12: first request with day > 10 is POST /plans (day=12)
    assert client.request("POST", "/plans", token="tok-ops", json_body={"day": 12, "slots": 0}).status == 201

    # Late scan FOR DAY 10 arrives AFTER the day-12 request (reporting d1 vulnerable 1.0.0 on day 10!)
    assert client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
        "day": 10, "packages": [{"package": "libz", "version": "1.0.0"}],
    }).status == 200

    # Day 15: flag A1 exploited since=6, AND amend A1 severity to 90 (+7 days)
    assert client.request("POST", "/advisories/A1/exploited", token="tok-feed", json_body={"day": 15, "since": 6}).status == 200
    assert client.request("POST", "/advisories/A1/amendments", token="tok-feed", json_body={"day": 15, "severity": 90}).status == 200

    # 1. At as_of=10, known=10: cutoff is strictly BEFORE the day-12 POST /plans!
    # So the day-10 late scan on d1 (arrived after day 12) AND day-15 exploit/amendment are EXCLUDED!
    ex_10_10 = client.request("GET", "/exposures", token="tok-ops", query={"as_of": 10, "known": 10}).json()["exposures"]
    assert [(e["deployment_id"], e["exploited"], e["fix_by"]) for e in ex_10_10] == [("d2", False, 100)]
    assert client.request("GET", "/summary", token="tok-ops", query={"as_of": 10, "known": 10}).json() == {
        "day": 10, "open_exposures": 1, "overdue": 0, "exploited_open": 0, "risk": 250,
    }
    # Team t1 sees only d2 (not d1) and team t2 sees [] at (as_of=10, known=10)
    t1_ex = client.request("GET", "/exposures", token="tok-t1", query={"as_of": 10, "known": 10}).json()["exposures"]
    assert [(e["deployment_id"], e["exploited"]) for e in t1_ex] == [("d2", False)]
    assert client.request("GET", "/exposures", token="tok-t2", query={"as_of": 10, "known": 10}).json()["exposures"] == []

    # 2. At as_of=10, known=12: cutoff is strictly BEFORE day-15 requests -> includes day-10 late scan on d1, excludes day-15 exploit/amend!
    ex_10_12 = client.request("GET", "/exposures", token="tok-ops", query={"as_of": 10, "known": 12}).json()["exposures"]
    assert [(e["deployment_id"], e["exploited"], e["fix_by"]) for e in ex_10_12] == [
        ("d1", False, 100),
        ("d2", False, 100),
    ]
    assert client.request("GET", "/summary", token="tok-ops", query={"as_of": 10, "known": 12}).json() == {
        "day": 10, "open_exposures": 2, "overdue": 0, "exploited_open": 0, "risk": 400,
    }

    # 3. At as_of=10, known=15 (equals highest_day=15) MUST match as_of=10 without known:
    # Includes day-10 late scan on d1 AND day-15 exploit since=6 (so exploited=True; severity at as_of=10 was still 50!).
    ex_10_15 = client.request("GET", "/exposures", token="tok-ops", query={"as_of": 10, "known": 15}).json()
    ex_10_now = client.request("GET", "/exposures", token="tok-ops", query={"as_of": 10}).json()
    assert ex_10_15 == ex_10_now
    assert [(e["deployment_id"], e["exploited"], e["fix_by"]) for e in ex_10_15["exposures"]] == [
        ("d1", True, 100),
        ("d2", True, 100),
    ]
    sum_10_15 = client.request("GET", "/summary", token="tok-ops", query={"as_of": 10, "known": 15}).json()
    sum_10_now = client.request("GET", "/summary", token="tok-ops", query={"as_of": 10}).json()
    assert sum_10_15 == sum_10_now == {
        "day": 10, "open_exposures": 2, "overdue": 0, "exploited_open": 2, "risk": 4000,
    }
