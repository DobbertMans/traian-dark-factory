"""Black-box tests for Stage 3 'as_of' historical queries on /exposures, /summary, and /deployments/{id}."""
from __future__ import annotations

from conftest import ExposureClient, assert_error


def test_as_of_validation_and_precedence(client: ExposureClient, reset_state: dict) -> None:
    # Immediately after reset: highest_accepted_day is 0 -> as_of=0 succeeds, as_of=1 / -1 fail 422
    assert client.request("GET", "/summary", token="tok-ops", query={"as_of": 0}).status == 200
    assert client.request("GET", "/exposures", token="tok-ops", query={"as_of": 0}).status == 200
    assert client.request("GET", "/deployments/d1", token="tok-t1", query={"as_of": 0}).status == 200

    for bad_as_of in [-1, 1, "", "abc", "1.5", "true"]:
        assert_error(client.request("GET", "/summary", token="tok-ops", query={"as_of": bad_as_of}), 422, "validation_failed")
        assert_error(client.request("GET", "/exposures", token="tok-ops", query={"as_of": bad_as_of}), 422, "validation_failed")
        assert_error(client.request("GET", "/deployments/d1", token="tok-t1", query={"as_of": bad_as_of}), 422, "validation_failed")

    # Advance highest accepted day to 5; failed day=99 does not raise it
    assert client.request("POST", "/releases", token="tok-feed", json_body={"package": "libz", "version": "1.0.0", "day": 5}).status == 201
    assert_error(client.request("POST", "/releases", token="tok-feed", json_body={"package": "BAD", "version": "1.0.0", "day": 99}), 422, "validation_failed")
    assert client.request("GET", "/summary", token="tok-ops", query={"as_of": 5}).status == 200
    assert_error(client.request("GET", "/summary", token="tok-ops", query={"as_of": 6}), 422, "validation_failed")

    # Precedence: 401 -> 403 -> 404 path -> 422 query (and on /exposures, limit/after checked before as_of)
    assert_error(client.request("GET", "/summary", query={"as_of": -1}), 401, "unauthenticated")
    assert_error(client.request("GET", "/summary", token="tok-t1", query={"as_of": -1}), 403, "forbidden")
    assert_error(client.request("GET", "/deployments/unknown", token="tok-ops", query={"as_of": -1}), 404, "not_found")
    assert_error(client.request("GET", "/deployments/d3", token="tok-t1", query={"as_of": -1}), 404, "not_found")
    assert_error(client.request("GET", "/exposures", token="tok-ops", query={"limit": 0, "as_of": 999}), 422, "validation_failed")
    assert_error(client.request("GET", "/exposures", token="tok-ops", query={"after": "bad", "as_of": 999}), 422, "validation_failed")


def test_as_of_end_of_day_reconstruction_across_timeline(client: ExposureClient, reset_state: dict) -> None:
    """Walk days 0..12 with changes, same-day mutations, via updates, exploit, overdue, close/reopen, and token rotation."""
    # Day 1: releases (wren libz 1.0.0, 1.1.0, 2.0.0; app 1.0.0 & worker 1.0.0 requiring libz)
    rels = [
        ("wren", "libz", "1.0.0", []),
        ("wren", "libz", "1.1.0", []),
        ("wren", "libz", "2.0.0", []),
        ("wren", "app", "1.0.0", [{"package": "libz", "range": {"introduced": "1.0.0", "fixed": None}}]),
        ("wren", "worker", "1.0.0", [{"package": "libz", "range": {"introduced": "1.0.0", "fixed": None}}]),
    ]
    for eco, pkg, ver, reqs in rels:
        assert client.request("POST", "/releases", token="tok-feed", json_body={
            "ecosystem": eco, "package": pkg, "version": ver, "day": 1, "requires": reqs,
        }).status == 201

    # Day 2: first scan of d1 (criticality=3, windows=[0,3]) running libz 1.0.0 + app 1.0.0 (via=['app'])
    assert client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
        "day": 2,
        "packages": [
            {"ecosystem": "wren", "package": "libz", "version": "1.0.0"},
            {"ecosystem": "wren", "package": "app", "version": "1.0.0"},
        ],
    }).status == 200

    # Day 3: publish A1 on libz < 2.0.0, severity=90 (fix_by = 3 + 7 = 10)
    assert client.request("POST", "/advisories", token="tok-feed", json_body={
        "advisory_id": "A1", "ecosystem": "wren", "package": "libz",
        "ranges": [{"introduced": "1.0.0", "fixed": "2.0.0"}],
        "severity": 90, "likelihood": 500, "day": 3,
    }).status == 201

    # Day 4: two changes on d1 on the same day -> end of day 4 has criticality=4, windows=[2]
    assert client.request("POST", "/deployments/d1/changes", token="tok-ops", json_body={"day": 4, "criticality": 5, "windows": [2]}).status == 200
    assert client.request("POST", "/deployments/d1/changes", token="tok-ops", json_body={"day": 4, "criticality": 4}).status == 200

    # Day 5: flag A1 exploited; scan d1 twice on day 5 (first solo libz 1.0.0, second libz 1.1.0 + app + worker -> end of day 5 has 1.1.0, via=['app','worker'])
    assert client.request("POST", "/advisories/A1/exploited", token="tok-feed", json_body={"day": 5}).status == 200
    assert client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
        "day": 5, "packages": [{"ecosystem": "wren", "package": "libz", "version": "1.0.0"}],
    }).status == 200
    assert client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
        "day": 5,
        "packages": [
            {"ecosystem": "wren", "package": "libz", "version": "1.1.0"},
            {"ecosystem": "wren", "package": "app", "version": "1.0.0"},
            {"ecosystem": "wren", "package": "worker", "version": "1.0.0"},
        ],
    }).status == 200

    # Day 8: scan d2 (crit=5, windows=[1,4]) with libz 1.0.0 -> opens A1 on d2 (opened_day=8, fix_by=15)
    assert client.request("POST", "/deployments/d2/scans", token="tok-scanner", json_body={
        "day": 8, "packages": [{"ecosystem": "wren", "package": "libz", "version": "1.0.0"}],
    }).status == 200

    # Day 11: bump day via release so d1's exposure (fix_by=10) is overdue on day 11
    assert client.request("POST", "/releases", token="tok-feed", json_body={
        "ecosystem": "plain", "package": "bump", "version": "1.0.0", "day": 11,
    }).status == 201

    # Day 12: scan d1 with fixed libz 2.0.0 (closes d1/A1) and rotate t1 token
    assert client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
        "day": 12,
        "packages": [
            {"ecosystem": "wren", "package": "libz", "version": "2.0.0"},
            {"ecosystem": "wren", "package": "app", "version": "1.0.0"},
            {"ecosystem": "wren", "package": "worker", "version": "1.0.0"},
        ],
    }).status == 200
    assert client.request("POST", "/tokens", token="tok-ops", json_body={
        "team_id": "t1", "token": "tok-t1-v2", "day": 12,
    }).status == 200

    # Day 13: re-expose d1 to libz 1.0.0 -> new exposure opened_day=13, fix_by=20
    assert client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
        "day": 13, "packages": [{"ecosystem": "wren", "package": "libz", "version": "1.0.0"}],
    }).status == 200

    # Active token is checked even for historical as_of queries
    assert_error(client.request("GET", "/deployments/d1", token="tok-t1", query={"as_of": 2}), 401, "unauthenticated")

    # Verify GET /deployments/d1?as_of=D across key days
    d_day0 = client.request("GET", "/deployments/d1", token="tok-t1-v2", query={"as_of": 0}).json()["deployment"]
    assert d_day0 == {"deployment_id": "d1", "team_id": "t1", "criticality": 3, "windows": [0, 3], "packages": [], "last_scan_day": None}

    d_day2 = client.request("GET", "/deployments/d1", token="tok-t1-v2", query={"as_of": 2}).json()["deployment"]
    assert d_day2["criticality"] == 3 and d_day2["windows"] == [0, 3] and d_day2["last_scan_day"] == 2
    assert d_day2["packages"] == [
        {"ecosystem": "wren", "package": "app", "version": "1.0.0"},
        {"ecosystem": "wren", "package": "libz", "version": "1.0.0"},
    ]

    d_day4 = client.request("GET", "/deployments/d1", token="tok-t1-v2", query={"as_of": 4}).json()["deployment"]
    assert d_day4["criticality"] == 4 and d_day4["windows"] == [2] and d_day4["last_scan_day"] == 2

    d_day5 = client.request("GET", "/deployments/d1", token="tok-t1-v2", query={"as_of": 5}).json()["deployment"]
    assert d_day5["last_scan_day"] == 5
    assert [p["package"] for p in d_day5["packages"]] == ["app", "libz", "worker"]

    # Verify GET /exposures?as_of=D and GET /summary?as_of=D across days
    assert client.request("GET", "/exposures", token="tok-ops", query={"as_of": 2}).json() == {"exposures": [], "has_more": False}
    assert client.request("GET", "/summary", token="tok-ops", query={"as_of": 2}).json() == {
        "day": 2, "open_exposures": 0, "overdue": 0, "exploited_open": 0, "risk": 0,
    }

    # Day 3: d1/A1 opened (crit=3, sev=90, not exploited, not overdue -> risk=270)
    ex3 = client.request("GET", "/exposures", token="tok-ops", query={"as_of": 3}).json()["exposures"]
    assert len(ex3) == 1 and ex3[0]["version"] == "1.0.0" and ex3[0]["via"] == ["app"]
    assert ex3[0]["exploited"] is False and ex3[0]["overdue"] is False and ex3[0]["opened_day"] == 3 and ex3[0]["fix_by"] == 10
    assert client.request("GET", "/summary", token="tok-ops", query={"as_of": 3}).json() == {
        "day": 3, "open_exposures": 1, "overdue": 0, "exploited_open": 0, "risk": 270,
    }

    # Day 4: crit changed to 4 -> risk=360
    assert client.request("GET", "/summary", token="tok-ops", query={"as_of": 4}).json() == {
        "day": 4, "open_exposures": 1, "overdue": 0, "exploited_open": 0, "risk": 360,
    }

    # Day 5: version updated to 1.1.0, via=['app', 'worker'], exploited=True -> risk=4*90*10=3600
    ex5 = client.request("GET", "/exposures", token="tok-ops", query={"as_of": 5}).json()["exposures"]
    assert ex5[0]["version"] == "1.1.0" and ex5[0]["via"] == ["app", "worker"] and ex5[0]["exploited"] is True
    assert client.request("GET", "/summary", token="tok-ops", query={"as_of": 5}).json() == {
        "day": 5, "open_exposures": 1, "overdue": 0, "exploited_open": 1, "risk": 3600,
    }

    # Day 10: d1 (fix_by=10 -> overdue=False) + d2 (crit=5, opened=8, fix_by=15 -> overdue=False), both exploited
    ex10 = client.request("GET", "/exposures", token="tok-ops", query={"as_of": 10}).json()["exposures"]
    assert [(e["deployment_id"], e["overdue"]) for e in ex10] == [("d1", False), ("d2", False)]
    assert client.request("GET", "/summary", token="tok-ops", query={"as_of": 10}).json() == {
        "day": 10, "open_exposures": 2, "overdue": 0, "exploited_open": 2, "risk": 3600 + 4500,
    }

    # Day 11: d1 overdue=True (5x*10x = 50x -> 4*90*50=18000), d2 overdue=False (4500)
    ex11 = client.request("GET", "/exposures", token="tok-ops", query={"as_of": 11}).json()["exposures"]
    assert [(e["deployment_id"], e["overdue"]) for e in ex11] == [("d1", True), ("d2", False)]
    assert client.request("GET", "/summary", token="tok-ops", query={"as_of": 11}).json() == {
        "day": 11, "open_exposures": 2, "overdue": 1, "exploited_open": 2, "risk": 18000 + 4500,
    }

    # Day 12: d1 was closed -> only d2 open!
    ex12 = client.request("GET", "/exposures", token="tok-ops", query={"as_of": 12}).json()["exposures"]
    assert len(ex12) == 1 and ex12[0]["deployment_id"] == "d2"
    assert client.request("GET", "/summary", token="tok-ops", query={"as_of": 12}).json() == {
        "day": 12, "open_exposures": 1, "overdue": 0, "exploited_open": 1, "risk": 4500,
    }

    # Day 13: d1 re-opened (opened_day=13, fix_by=20, via=['libz'])
    ex13 = client.request("GET", "/exposures", token="tok-ops", query={"as_of": 13}).json()["exposures"]
    assert [(e["deployment_id"], e["opened_day"], e["fix_by"], e["via"]) for e in ex13] == [
        ("d1", 13, 20, ["libz"]), ("d2", 8, 15, ["libz"]),
    ]

    # Combined filters + pagination + team scoping with as_of
    p1 = client.request("GET", "/exposures", token="tok-t1-v2", query={"ecosystem": "wren", "limit": 1, "as_of": 10}).json()
    assert len(p1["exposures"]) == 1 and p1["exposures"][0]["deployment_id"] == "d1" and p1["has_more"] is True
    p2 = client.request("GET", "/exposures", token="tok-t1-v2", query={"ecosystem": "wren", "limit": 1, "after": "d1/A1", "as_of": 10}).json()
    assert len(p2["exposures"]) == 1 and p2["exposures"][0]["deployment_id"] == "d2" and p2["has_more"] is False
    assert_error(client.request("GET", "/exposures", token="tok-t1-v2", query={"deployment_id": "d3", "as_of": 10}), 404, "not_found")
