"""Black-box tests for day monotonicity, tokens, releases, advisories, scans, exposures, and risk (§§ 3, 5-9, 11)."""
from __future__ import annotations

import pytest

from conftest import ExposureClient, assert_error


def test_monotonic_day_and_stale_time(client: ExposureClient, reset_state: dict) -> None:
    # Fresh reset starts at highest accepted day = 0
    s0 = client.request("GET", "/summary", token="tok-ops")
    assert s0.status == 200
    assert s0.json() == {
        "day": 0, "open_exposures": 0, "overdue": 0, "exploited_open": 0, "risk": 0,
    }

    # Accept day=7
    assert client.request(
        "POST", "/releases", token="tok-feed",
        json_body={"package": "libz", "version": "1.0.0", "day": 7},
    ).status == 201
    assert client.request("GET", "/summary", token="tok-ops").json()["day"] == 7

    # Refused requests (422, 404, 409) with day=50 must NOT raise highest accepted day
    assert_error(
        client.request("POST", "/releases", token="tok-feed", json_body={"package": "BAD", "version": "1.0.0", "day": 50}),
        422, "validation_failed",
    )
    assert_error(
        client.request("POST", "/deployments/unknown/scans", token="tok-scanner", json_body={"day": 50, "packages": []}),
        404, "not_found",
    )
    assert_error(
        client.request("POST", "/releases", token="tok-feed", json_body={"package": "libz", "version": "1.0.0", "day": 50}),
        409, "already_released",
    )
    assert client.request("GET", "/summary", token="tok-ops").json()["day"] == 7

    # Day < 7 is refused with 409 stale_time and changes nothing
    assert_error(
        client.request("POST", "/releases", token="tok-feed", json_body={"package": "libz", "version": "1.1.0", "day": 6}),
        409, "stale_time",
    )
    # Day == 7 still accepted
    assert client.request(
        "POST", "/releases", token="tok-feed",
        json_body={"package": "libz", "version": "1.1.0", "day": 7},
    ).status == 201


def test_token_rotation_and_history(client: ExposureClient, reset_state: dict) -> None:
    # Validation errors on POST /tokens
    bad_bodies = [
        {"day": 1, "token": "new-1"},
        {"day": 1, "token": "new-1", "role": "feed", "team_id": "t1"},
        {"day": 1, "token": "new-1", "role": "ops"},
        {"day": 1, "token": "new-1", "role": "team"},
        {"day": 1, "token": "", "team_id": "t1"},
        {"day": 1, "token": "new-1", "team_id": "t1", "extra": 1},
    ]
    for body in bad_bodies:
        assert_error(client.request("POST", "/tokens", token="tok-ops", json_body=body), 422, "validation_failed")

    # Unknown team -> 404
    assert_error(
        client.request("POST", "/tokens", token="tok-ops", json_body={"day": 1, "token": "new-1", "team_id": "t-unknown"}),
        404, "not_found",
    )

    # Taken by currently active caller (including ops) -> 409 token_taken
    assert_error(
        client.request("POST", "/tokens", token="tok-ops", json_body={"day": 1, "token": "tok-scanner", "team_id": "t1"}),
        409, "token_taken",
    )
    assert_error(
        client.request("POST", "/tokens", token="tok-ops", json_body={"day": 1, "token": "tok-ops", "team_id": "t1"}),
        409, "token_taken",
    )
    assert_error(
        client.request("POST", "/tokens", token="tok-ops", json_body={"day": 1, "token": "tok-t1", "team_id": "t1"}),
        409, "token_taken",
    )

    # Rotate t1 token
    r_team = client.request(
        "POST", "/tokens", token="tok-ops",
        json_body={"team_id": "t1", "token": "tok-t1-v2", "day": 2},
    )
    assert r_team.status == 200
    assert r_team.json() == {"token": {"team_id": "t1", "day": 2}}

    # Old token is now unknown (401); new token works
    assert_error(client.request("GET", "/deployments/d1", token="tok-t1"), 401, "unauthenticated")
    assert client.request("GET", "/deployments/d1", token="tok-t1-v2").status == 200

    # Previously held token cannot be reused by any caller (409 token_taken)
    assert_error(
        client.request("POST", "/tokens", token="tok-ops", json_body={"role": "feed", "token": "tok-t1", "day": 2}),
        409, "token_taken",
    )

    # Rotate feed and scanner tokens
    r_feed = client.request(
        "POST", "/tokens", token="tok-ops",
        json_body={"role": "feed", "token": "tok-feed-v2", "day": 3},
    )
    assert r_feed.status == 200
    assert r_feed.json() == {"token": {"role": "feed", "day": 3}}
    assert_error(
        client.request("POST", "/releases", token="tok-feed", json_body={"package": "libz", "version": "1.0.0", "day": 3}),
        401, "unauthenticated",
    )
    assert client.request(
        "POST", "/releases", token="tok-feed-v2",
        json_body={"package": "libz", "version": "1.0.0", "day": 3},
    ).status == 201

    r_scan = client.request(
        "POST", "/tokens", token="tok-ops",
        json_body={"role": "scanner", "token": "tok-scanner-v2", "day": 4},
    )
    assert r_scan.status == 200
    assert r_scan.json() == {"token": {"role": "scanner", "day": 4}}
    assert_error(
        client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={"day": 4, "packages": []}),
        401, "unauthenticated",
    )
    assert client.request(
        "POST", "/deployments/d1/scans", token="tok-scanner-v2",
        json_body={"day": 4, "packages": [{"package": "libz", "version": "1.0.0"}]},
    ).status == 200


def test_releases_advisories_scans_and_changes(client: ExposureClient, reset_state: dict) -> None:
    # Before first scan: last_scan_day is null and packages is []
    d1 = client.request("GET", "/deployments/d1", token="tok-t1")
    assert d1.status == 200
    assert d1.json()["deployment"] == {
        "deployment_id": "d1", "team_id": "t1", "criticality": 3,
        "windows": [0, 3], "packages": [], "last_scan_day": None,
    }

    # Advisory on package with zero releases yet is allowed
    a1 = client.request("POST", "/advisories", token="tok-feed", json_body={
        "advisory_id": "A1", "package": "pkg-b",
        "ranges": [{"introduced": "1.0.0", "fixed": "1.10.0"}],
        "severity": 75, "likelihood": 120, "day": 1,
    })
    assert a1.status == 201
    assert a1.json()["advisory"]["ecosystem"] == "plain"
    assert a1.json()["advisory"]["published_day"] == 1
    assert a1.json()["advisory"]["exploited_day"] is None

    # Duplicate advisory_id -> 409 already_exists
    assert_error(
        client.request("POST", "/advisories", token="tok-feed", json_body={
            "advisory_id": "A1", "package": "pkg-a",
            "ranges": [{"introduced": None, "fixed": None}],
            "severity": 10, "likelihood": 10, "day": 1,
        }),
        409, "already_exists",
    )

    # Releases (including releasing an older backport version on a later day)
    for pkg, ver in [("pkg-a", "1.0.0"), ("pkg-b", "1.9.0"), ("pkg-b", "1.10.0")]:
        r = client.request("POST", "/releases", token="tok-feed", json_body={"package": pkg, "version": ver, "day": 2})
        assert r.status == 201
        assert r.json() == {"release": {"ecosystem": "plain", "package": pkg, "version": ver, "day": 2, "requires": []}}
    assert client.request("POST", "/releases", token="tok-feed", json_body={"package": "pkg-a", "version": "0.9.0", "day": 2}).status == 201

    # Duplicate release -> 409 already_released
    assert_error(
        client.request("POST", "/releases", token="tok-feed", json_body={"package": "pkg-a", "version": "1.0.0", "day": 2}),
        409, "already_released",
    )

    # Scan with duplicate package -> 422
    assert_error(
        client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
            "day": 3,
            "packages": [{"package": "pkg-a", "version": "1.0.0"}, {"package": "pkg-a", "version": "1.0.0"}],
        }),
        422, "validation_failed",
    )

    # Scan with unreleased version -> 409 unknown_release (leaves deployment unchanged)
    assert_error(
        client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
            "day": 3,
            "packages": [{"package": "pkg-b", "version": "9.9.9"}],
        }),
        409, "unknown_release",
    )
    assert client.request("GET", "/deployments/d1", token="tok-t1").json()["deployment"]["last_scan_day"] is None

    # Scan with packages in reverse order -> returned sorted by package name
    sc = client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
        "day": 4,
        "packages": [{"package": "pkg-b", "version": "1.9.0"}, {"package": "pkg-a", "version": "1.0.0"}],
    })
    assert sc.status == 200
    assert sc.json()["deployment"]["packages"] == [
        {"ecosystem": "plain", "package": "pkg-a", "version": "1.0.0"},
        {"ecosystem": "plain", "package": "pkg-b", "version": "1.9.0"},
    ]
    assert sc.json()["deployment"]["last_scan_day"] == 4

    # Deployment change validation (neither or null fields) & partial updates
    for bad_chg in [{"day": 5}, {"day": 5, "criticality": None}, {"day": 5, "windows": None}]:
        assert_error(
            client.request("POST", "/deployments/d1/changes", token="tok-ops", json_body=bad_chg),
            422, "validation_failed",
        )
    ch1 = client.request("POST", "/deployments/d1/changes", token="tok-ops", json_body={"day": 5, "criticality": 5})
    assert ch1.status == 200
    assert ch1.json()["deployment"]["criticality"] == 5
    assert ch1.json()["deployment"]["windows"] == [0, 3]
    # Packages and last_scan_day untouched; open exposure fix_by untouched (4 + 30 = 34)
    assert ch1.json()["deployment"]["last_scan_day"] == 4
    exp = client.request("GET", "/exposures", token="tok-ops", query={"deployment_id": "d1"}).json()["exposures"]
    assert len(exp) == 1
    assert exp[0]["ecosystem"] == "plain"
    assert exp[0]["opened_day"] == 4
    assert exp[0]["fix_by"] == 34

    # Flag exploited & verify GET /advisories/{id}
    ex_resp = client.request("POST", "/advisories/A1/exploited", token="tok-feed", json_body={"day": 6})
    assert ex_resp.status == 200
    assert ex_resp.json()["advisory"]["exploited_day"] == 6
    assert_error(
        client.request("POST", "/advisories/A1/exploited", token="tok-feed", json_body={"day": 7}),
        409, "already_exploited",
    )
    g_adv = client.request("GET", "/advisories/A1", token="tok-ops")
    assert g_adv.status == 200
    assert g_adv.json()["advisory"]["exploited_day"] == 6


def test_exposure_lifecycle_fix_by_tiers_overdue_and_pagination(client: ExposureClient, reset_state: dict) -> None:
    # Release versions 1.0.0, 1.1.0, 1.2.0 for libz and 1.0.0 for liba
    for pkg, ver in [("liba", "1.0.0"), ("libz", "1.0.0"), ("libz", "1.1.0"), ("libz", "1.2.0")]:
        assert client.request(
            "POST", "/releases", token="tok-feed",
            json_body={"package": pkg, "version": ver, "day": 0},
        ).status == 201

    # Initial scan on d1 and d3 at day 2
    assert client.request(
        "POST", "/deployments/d1/scans", token="tok-scanner",
        json_body={"day": 2, "packages": [{"package": "libz", "version": "1.0.0"}, {"package": "liba", "version": "1.0.0"}]},
    ).status == 200
    assert client.request(
        "POST", "/deployments/d3/scans", token="tok-scanner",
        json_body={"day": 2, "packages": [{"package": "libz", "version": "1.0.0"}]},
    ).status == 200

    # Publish advisories testing exact severity SLA boundaries on day 10
    # Sevs: 90(+7), 89(+30), 70(+30), 69(+90), 40(+90), 39(+180), 0(+180)
    tiers = [
        ("ADV-90", "libz", 90, 17),
        ("ADV-89", "libz", 89, 40),
        ("ADV-70", "libz", 70, 40),
        ("ADV-69", "liba", 69, 100),
        ("ADV-40", "liba", 40, 100),
        ("ADV-39", "liba", 39, 190),
        ("ADV-00", "liba", 0, 190),
    ]
    for aid, pkg, sev, _ in tiers:
        assert client.request("POST", "/advisories", token="tok-feed", json_body={
            "advisory_id": aid, "package": pkg,
            "ranges": [{"introduced": "1.0.0", "fixed": "1.2.0"}],
            "severity": sev, "likelihood": 500, "day": 10,
        }).status == 201

    # Verify fix_by and opened_day=10 on d1
    d1_exps = client.request("GET", "/exposures", token="tok-t1", query={"deployment_id": "d1"}).json()["exposures"]
    by_id = {e["advisory_id"]: e for e in d1_exps}
    for aid, _, _, expected_fix in tiers:
        assert by_id[aid]["opened_day"] == 10
        assert by_id[aid]["fix_by"] == expected_fix
        assert by_id[aid]["overdue"] is False

    # Re-scan d1 from vulnerable 1.0.0 to still-vulnerable 1.1.0 at day 15:
    # Exposure remains the SAME (opened_day=10, fix_by unchanged), version updates to 1.1.0
    assert client.request(
        "POST", "/deployments/d1/scans", token="tok-scanner",
        json_body={"day": 15, "packages": [{"package": "libz", "version": "1.1.0"}, {"package": "liba", "version": "1.0.0"}]},
    ).status == 200
    d1_exps2 = {e["advisory_id"]: e for e in client.request("GET", "/exposures", token="tok-t1").json()["exposures"]}
    assert d1_exps2["ADV-90"]["opened_day"] == 10
    assert d1_exps2["ADV-90"]["fix_by"] == 17
    assert d1_exps2["ADV-90"]["version"] == "1.1.0"

    # At day == 17 (fix_by), ADV-90 is NOT overdue yet
    assert client.request("POST", "/releases", token="tok-feed", json_body={"package": "libx", "version": "1.0.0", "day": 17}).status == 201
    exps_17 = { (e["deployment_id"], e["advisory_id"]): e for e in client.request("GET", "/exposures", token="tok-ops").json()["exposures"] }
    assert exps_17[("d1", "ADV-90")]["overdue"] is False

    # At day == 18 (fix_by + 1), ADV-90 becomes overdue
    assert client.request("POST", "/releases", token="tok-feed", json_body={"package": "libx", "version": "1.0.1", "day": 18}).status == 201
    exps_18 = { (e["deployment_id"], e["advisory_id"]): e for e in client.request("GET", "/exposures", token="tok-ops").json()["exposures"] }
    assert exps_18[("d1", "ADV-90")]["overdue"] is True

    # Close libz exposures on d1 by scanning fixed version 1.2.0 (at exact fixed boundary) at day 19
    assert client.request(
        "POST", "/deployments/d1/scans", token="tok-scanner",
        json_body={"day": 19, "packages": [{"package": "libz", "version": "1.2.0"}, {"package": "liba", "version": "1.0.0"}]},
    ).status == 200
    d1_after_fix = {e["advisory_id"] for e in client.request("GET", "/exposures", token="tok-t1").json()["exposures"]}
    assert "ADV-90" not in d1_after_fix
    assert "ADV-89" not in d1_after_fix

    # Re-expose d1 to libz 1.0.0 at day 20 -> opens NEW exposure with opened_day=20, fix_by=27
    assert client.request(
        "POST", "/deployments/d1/scans", token="tok-scanner",
        json_body={"day": 20, "packages": [{"package": "libz", "version": "1.0.0"}, {"package": "liba", "version": "1.0.0"}]},
    ).status == 200
    d1_reopen = {e["advisory_id"]: e for e in client.request("GET", "/exposures", token="tok-t1").json()["exposures"]}
    assert d1_reopen["ADV-90"]["opened_day"] == 20
    assert d1_reopen["ADV-90"]["fix_by"] == 27
    assert d1_reopen["ADV-90"]["overdue"] is False

    # Pagination & sorting on GET /exposures (ops sees 10 total: 7 on d1 + 3 on d3)
    full = client.request("GET", "/exposures", token="tok-ops").json()
    assert full["has_more"] is False
    keys = [(e["deployment_id"], e["advisory_id"]) for e in full["exposures"]]
    assert keys == sorted(keys)
    assert len(keys) == 10

    # Paginate with limit=3 and after cursor
    collected = []
    after = None
    while True:
        page = client.request("GET", "/exposures", token="tok-ops", query={"limit": 3, "after": after})
        assert page.status == 200
        body = page.json()
        collected.extend(body["exposures"])
        if not body["has_more"]:
            break
        last = body["exposures"][-1]
        after = f"{last['deployment_id']}/{last['advisory_id']}"
    assert collected == full["exposures"]

    # Query validation on limit and after
    for bad_q in [{"limit": 0}, {"limit": 501}, {"limit": "abc"}, {"after": "bad"}, {"after": "a/b/c"}, {"after": "/A1"}, {"after": "d1/"}, {"after": "d 1/A1"}]:
        assert_error(client.request("GET", "/exposures", token="tok-ops", query=bad_q), 422, "validation_failed")
    assert_error(client.request("GET", "/exposures", token="tok-ops", query={"deployment_id": "d-unknown"}), 404, "not_found")

    # Empty scan closes everything on d1
    assert client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={"day": 21, "packages": []}).status == 200
    assert client.request("GET", "/exposures", token="tok-t1").json()["exposures"] == []


def test_risk_weight_formula_and_summary(client: ExposureClient, reset_state: dict) -> None:
    # d1 criticality=3, d2 criticality=5
    assert client.request("POST", "/releases", token="tok-feed", json_body={"package": "libz", "version": "1.0.0", "day": 0}).status == 201
    assert client.request("POST", "/advisories", token="tok-feed", json_body={
        "advisory_id": "A1", "package": "libz",
        "ranges": [{"introduced": "1.0.0", "fixed": "2.0.0"}],
        "severity": 90, "likelihood": 200, "day": 0,
    }).status == 201  # fix_by = 0 + 7 = 7
    assert client.request("POST", "/advisories", token="tok-feed", json_body={
        "advisory_id": "A2", "package": "libz",
        "ranges": [{"introduced": "1.0.0", "fixed": "2.0.0"}],
        "severity": 50, "likelihood": 100, "day": 0,
    }).status == 201  # fix_by = 0 + 90 = 90

    assert client.request(
        "POST", "/deployments/d1/scans", token="tok-scanner",
        json_body={"day": 0, "packages": [{"package": "libz", "version": "1.0.0"}]},
    ).status == 200
    assert client.request(
        "POST", "/deployments/d2/scans", token="tok-scanner",
        json_body={"day": 0, "packages": [{"package": "libz", "version": "1.0.0"}]},
    ).status == 200

    # Day 0: neither exploited nor overdue
    # d1: 3*90 + 3*50 = 420; d2: 5*90 + 5*50 = 700 -> total 1120
    assert client.request("GET", "/summary", token="tok-ops").json() == {
        "day": 0, "open_exposures": 4, "overdue": 0, "exploited_open": 0, "risk": 1120,
    }

    # Day 5: flag A1 exploited; change d1 criticality from 3 to 4
    assert client.request("POST", "/advisories/A1/exploited", token="tok-feed", json_body={"day": 5}).status == 200
    assert client.request("POST", "/deployments/d1/changes", token="tok-ops", json_body={"day": 5, "criticality": 4}).status == 200
    # d1: 4*90*10 + 4*50 = 3800; d2: 5*90*10 + 5*50 = 4750 -> total 8550
    assert client.request("GET", "/summary", token="tok-ops").json() == {
        "day": 5, "open_exposures": 4, "overdue": 0, "exploited_open": 2, "risk": 8550,
    }

    # Day 8: A1 (fix_by=7) is now overdue AND exploited (10x * 5x = 50x)
    assert client.request("POST", "/releases", token="tok-feed", json_body={"package": "libz", "version": "2.0.0", "day": 8}).status == 201
    # d1: 4*90*50 + 4*50 = 18200; d2: 5*90*50 + 5*50 = 22750 -> total 40950
    assert client.request("GET", "/summary", token="tok-ops").json() == {
        "day": 8, "open_exposures": 4, "overdue": 2, "exploited_open": 2, "risk": 40950,
    }
