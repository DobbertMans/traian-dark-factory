"""Black-box tests for POST /yanks, POST /freezes, multi-ecosystem slot sharing, and Stage 2 planner invariants."""
from __future__ import annotations

import concurrent.futures

from conftest import ExposureClient, assert_error


def test_yanks_validation_precedence_idempotency_and_plan_scan_effects(
    client: ExposureClient, reset_state: dict,
) -> None:
    # Seed heron libz releases: 1.0, 2.0, 2.1
    for ver in ["1.0", "2.0", "2.1"]:
        assert client.request("POST", "/releases", token="tok-feed", json_body={
            "ecosystem": "heron", "package": "libz", "version": ver, "day": 1,
        }).status == 201
    # Also plain pkg-p 1.0 and 2.0
    for ver in ["1.0.0", "2.0.0"]:
        assert client.request("POST", "/releases", token="tok-feed", json_body={
            "package": "pkg-p", "version": ver, "day": 1,
        }).status == 201

    assert client.request("POST", "/advisories", token="tok-feed", json_body={
        "advisory_id": "A-H", "ecosystem": "heron", "package": "libz",
        "ranges": [{"introduced": "1.0", "fixed": "2.0"}],
        "severity": 80, "likelihood": 100, "day": 1,
    }).status == 201
    assert client.request("POST", "/advisories", token="tok-feed", json_body={
        "advisory_id": "A-P", "package": "pkg-p",
        "ranges": [{"introduced": "1.0.0", "fixed": "2.0.0"}],
        "severity": 90, "likelihood": 100, "day": 1,
    }).status == 201

    # Validation & precedence checks
    assert_error(
        client.request("POST", "/yanks", token="tok-feed", idempotency_key="y-bad-ver", json_body={
            "ecosystem": "heron", "package": "libz", "version": "1.0.0.0.0.0", "day": 2,
        }),
        422, "validation_failed",
    )
    assert_error(
        client.request("POST", "/yanks", token="tok-feed", json_body={
            "ecosystem": "heron", "package": "libz", "version": "2.0", "day": 2, "extra": 1,
        }),
        422, "validation_failed",
    )
    # Unknown release (unreleased version or wrong ecosystem) -> 409 unknown_release
    assert_error(
        client.request("POST", "/yanks", token="tok-feed", json_body={
            "ecosystem": "heron", "package": "libz", "version": "9.9", "day": 2,
        }),
        409, "unknown_release",
    )
    assert_error(
        client.request("POST", "/yanks", token="tok-feed", json_body={
            "package": "libz", "version": "2.0.0", "day": 2,
        }),
        409, "unknown_release",
    )

    # Yank heron libz 2.0 via equivalent "2.0.0" at day 3
    y1 = client.request("POST", "/yanks", token="tok-feed", idempotency_key="yk-1", json_body={
        "ecosystem": "heron", "package": "libz", "version": "2.0.0", "day": 3,
    })
    assert y1.status == 200
    assert y1.json() == {"yank": {"ecosystem": "heron", "package": "libz", "version": "2.0", "day": 3}}
    assert client.request("GET", "/summary", token="tok-ops").json()["day"] == 3

    # Stale time beats unknown_release / already_yanked
    assert_error(
        client.request("POST", "/yanks", token="tok-feed", json_body={
            "ecosystem": "heron", "package": "libz", "version": "9.9", "day": 2,
        }),
        409, "stale_time",
    )

    # Already yanked with a new key (using original "2.0") -> 409 already_yanked
    assert_error(
        client.request("POST", "/yanks", token="tok-feed", json_body={
            "ecosystem": "heron", "package": "libz", "version": "2.0", "day": 4,
        }),
        409, "already_yanked",
    )
    # Re-releasing a yanked release -> 409 already_released
    assert_error(
        client.request("POST", "/releases", token="tok-feed", json_body={
            "ecosystem": "heron", "package": "libz", "version": "2.0", "day": 4,
        }),
        409, "already_released",
    )

    # Idempotency replay of y1 after day has advanced to 4
    y1_rep = client.request("POST", "/yanks", token="tok-feed", idempotency_key="yk-1", json_body={
        "ecosystem": "heron", "package": "libz", "version": "2.0.0", "day": 3,
    })
    assert y1_rep.status == 200 and y1_rep.json() == y1.json()
    assert_error(
        client.request("POST", "/yanks", token="tok-feed", idempotency_key="yk-1", json_body={
            "ecosystem": "heron", "package": "libz", "version": "2.1", "day": 4,
        }),
        409, "idempotency_key_reuse",
    )

    # Yank plain pkg-p 2.0.0 (now pkg-p has NO non-yanked closing release!)
    yp = client.request("POST", "/yanks", token="tok-feed", json_body={
        "package": "pkg-p", "version": "2.0.0", "day": 5,
    })
    assert yp.status == 200
    assert yp.json() == {"yank": {"ecosystem": "plain", "package": "pkg-p", "version": "2.0.0", "day": 5}}

    # Scan MAY still report yanked releases (heron libz 2.0, plain pkg-p 1.0.0 + heron libz 1.0 on d1)
    assert client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
        "day": 6,
        "packages": [
            {"ecosystem": "heron", "package": "libz", "version": "1.0"},
            {"package": "pkg-p", "version": "1.0.0"},
        ],
    }).status == 200
    assert client.request("POST", "/deployments/d3/scans", token="tok-scanner", json_body={
        "day": 6,
        "packages": [{"ecosystem": "heron", "package": "libz", "version": "2.0"}],
    }).status == 200

    # Plan on day 7 (7 mod 7 == 0: d1 [0,3], d3 [0,6]):
    # - d1 pkg-p only fixed by yanked 2.0.0 -> MUST NOT upgrade pkg-p!
    # - d1 heron libz: 2.0 is yanked, MUST upgrade to 2.1 (NOT 2.0)!
    plan = client.request("POST", "/plans", token="tok-ops", json_body={"day": 7, "slots": 2})
    assert plan.status == 201
    assert plan.json()["plan"]["upgrades"] == [
        {"deployment_id": "d1", "ecosystem": "heron", "package": "libz", "version": "2.1"},
    ]


def test_freezes_authorization_bounds_boundaries_and_plan_exclusion(
    client: ExposureClient, reset_state: dict,
) -> None:
    # Seed releases, advisory, and scans on d1 (t1, [0,3]), d2 (t1, [1,4]), d3 (t2, [0,6])
    assert client.request("POST", "/releases", token="tok-feed", json_body={"package": "libz", "version": "1.0.0", "day": 0}).status == 201
    assert client.request("POST", "/releases", token="tok-feed", json_body={"package": "libz", "version": "1.1.0", "day": 0}).status == 201
    assert client.request("POST", "/advisories", token="tok-feed", json_body={
        "advisory_id": "A1", "package": "libz",
        "ranges": [{"introduced": "1.0.0", "fixed": "1.1.0"}],
        "severity": 80, "likelihood": 100, "day": 0,
    }).status == 201
    for did in ["d1", "d2", "d3"]:
        assert client.request("POST", "/deployments/" + did + "/scans", token="tok-scanner", json_body={
            "day": 1, "packages": [{"package": "libz", "version": "1.0.0"}],
        }).status == 200

    # Validation bounds: from < day, until < from, bool-as-int, extra field -> 422
    for bad in [
        {"deployment_id": "d1", "from": 4, "until": 5, "day": 5},
        {"deployment_id": "d1", "from": 6, "until": 5, "day": 5},
        {"deployment_id": "d1", "from": True, "until": 5, "day": 1},
        {"deployment_id": "d1", "from": 5, "until": False, "day": 1},
        {"deployment_id": "d1", "from": 5, "until": 6, "day": 1, "extra": 1},
    ]:
        assert_error(client.request("POST", "/freezes", token="tok-ops", json_body=bad), 422, "validation_failed")

    # Unknown deployment or another team's deployment to team -> 404
    assert_error(
        client.request("POST", "/freezes", token="tok-ops", json_body={"deployment_id": "d-missing", "from": 5, "until": 6, "day": 2}),
        404, "not_found",
    )
    assert_error(
        client.request("POST", "/freezes", token="tok-t1", json_body={"deployment_id": "d3", "from": 5, "until": 6, "day": 2}),
        404, "not_found",
    )

    # Team t1 freezes own d1 for [7, 10] at day 5 (inclusive!)
    f1 = client.request("POST", "/freezes", token="tok-t1", idempotency_key="fr-1", json_body={
        "deployment_id": "d1", "from": 7, "until": 10, "day": 5,
    })
    assert f1.status == 201
    assert f1.json() == {"freeze": {"deployment_id": "d1", "from": 7, "until": 10, "day": 5}}

    # Precedence: 422 body and 409 stale_time beat body deployment_id 404
    assert_error(
        client.request("POST", "/freezes", token="tok-t1", json_body={"deployment_id": "d3", "from": 3, "until": 4, "day": 5}),
        422, "validation_failed",
    )
    assert_error(
        client.request("POST", "/freezes", token="tok-t1", json_body={"deployment_id": "d3", "from": 5, "until": 6, "day": 4}),
        409, "stale_time",
    )

    # Ops adds overlapping freeze on d1 [9, 14] -> d1 frozen on 7..14 inclusive
    assert client.request("POST", "/freezes", token="tok-ops", json_body={
        "deployment_id": "d1", "from": 9, "until": 14, "day": 5,
    }).status == 201

    # Day 6 (6 mod 7 == 6): d3 [0,6] not frozen -> d3 upgraded
    p6 = client.request("POST", "/plans", token="tok-ops", json_body={"day": 6, "slots": 5})
    assert p6.status == 201
    assert p6.json()["plan"]["upgrades"] == [
        {"deployment_id": "d3", "ecosystem": "plain", "package": "libz", "version": "1.1.0"},
    ]

    # Day 7 (7 mod 7 == 0): d1 [0,3] IS in window, d3 [0,6] IS in window, d1 is FROZEN on day 7 -> ONLY d3 upgraded!
    p7 = client.request("POST", "/plans", token="tok-ops", json_body={"day": 7, "slots": 5})
    assert p7.status == 201
    assert p7.json()["plan"]["upgrades"] == [
        {"deployment_id": "d3", "ecosystem": "plain", "package": "libz", "version": "1.1.0"},
    ]

    # Day 10 (10 mod 7 == 3): d1 [0,3] is in window, still frozen -> 0 upgrades
    p10 = client.request("POST", "/plans", token="tok-ops", json_body={"day": 10, "slots": 5})
    assert p10.status == 201
    assert p10.json()["plan"]["upgrades"] == []

    # Day 14 (14 mod 7 == 0): d1 still frozen at exact 'until' boundary -> only d3
    p14 = client.request("POST", "/plans", token="tok-ops", json_body={"day": 14, "slots": 5})
    assert p14.status == 201
    assert [u["deployment_id"] for u in p14.json()["plan"]["upgrades"]] == ["d3"]

    # Day 17 (17 mod 7 == 3): d1 no longer frozen -> d1 IS upgraded!
    p17 = client.request("POST", "/plans", token="tok-ops", json_body={"day": 17, "slots": 5})
    assert p17.status == 201
    assert p17.json()["plan"]["upgrades"] == [
        {"deployment_id": "d1", "ecosystem": "plain", "package": "libz", "version": "1.1.0"},
    ]

    # Replay f1 after day=17 -> returns original 201
    f1_rep = client.request("POST", "/freezes", token="tok-t1", idempotency_key="fr-1", json_body={
        "deployment_id": "d1", "from": 7, "until": 10, "day": 5,
    })
    assert f1_rep.status == 201 and f1_rep.json() == f1.json()
    assert_error(
        client.request("POST", "/freezes", token="tok-t1", idempotency_key="fr-1", json_body={
            "deployment_id": "d1", "from": 18, "until": 19, "day": 17,
        }),
        409, "idempotency_key_reuse",
    )

    # Freezes do not block scans or changes while frozen
    assert client.request("POST", "/freezes", token="tok-t1", json_body={"deployment_id": "d2", "from": 18, "until": 20, "day": 17}).status == 201
    assert client.request("POST", "/deployments/d2/changes", token="tok-ops", json_body={"day": 18, "criticality": 2}).status == 200
    assert client.request("POST", "/deployments/d2/scans", token="tok-scanner", json_body={"day": 18, "packages": []}).status == 200


def test_concurrent_yanks_and_freezes_idempotency(client: ExposureClient, reset_state: dict) -> None:
    assert client.request("POST", "/releases", token="tok-feed", json_body={
        "ecosystem": "wren", "package": "libz", "version": "1.0.0", "day": 0,
    }).status == 201

    def fire_yank(_i: int) -> tuple[int, dict]:
        r = client.request("POST", "/yanks", token="tok-feed", idempotency_key="conc-yank", json_body={
            "ecosystem": "wren", "package": "libz", "version": "1.0.0", "day": 1,
        })
        return r.status, r.json()

    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        y_res = list(pool.map(fire_yank, range(12)))
    assert all(c == 200 for c, _ in y_res)
    assert all(b == y_res[0][1] for _, b in y_res)

    def fire_freeze(_i: int) -> tuple[int, dict]:
        r = client.request("POST", "/freezes", token="tok-t1", idempotency_key="conc-freeze", json_body={
            "deployment_id": "d1", "from": 2, "until": 4, "day": 1,
        })
        return r.status, r.json()

    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        f_res = list(pool.map(fire_freeze, range(12)))
    assert all(c == 201 for c, _ in f_res)
    assert all(b == f_res[0][1] for _, b in f_res)


def _count_slots(upgrades: list[dict]) -> int:
    slots = 0
    shared: set[tuple[str, str, str]] = set()
    for u in upgrades:
        if u["ecosystem"] == "plain":
            slots += 1
        else:
            key = (u["ecosystem"], u["package"], u["version"])
            if key not in shared:
                shared.add(key)
                slots += 1
    return slots


def test_slot_sharing_and_multi_ecosystem_plan_rules(client: ExposureClient) -> None:
    """Verify wren/heron/crane slot sharing vs plain individual slots and Rule 3/4 completeness."""
    topo = {
        "teams": [{"team_id": "t1", "token": "tok-t1"}],
        "deployments": [
            {"deployment_id": f"d{i}", "team_id": "t1", "criticality": 3, "windows": [0]}
            for i in range(1, 6)
        ],
        "feed_token": "tok-feed",
        "scanner_token": "tok-scanner",
        "ops_token": "tok-ops",
    }
    assert client.request("POST", "/_test/reset", json_body=topo, timeout=10.0).status == 204

    # Releases: heron libz (1.0, 2.0, 2.1), crane libz (1.0, 2.0), plain libz (1.0.0, 2.0.0)
    rels = [
        ("heron", "libz", "1.0"), ("heron", "libz", "2.0"), ("heron", "libz", "2.1"),
        ("crane", "libz", "1.0"), ("crane", "libz", "2.0"),
        ("plain", "libz", "1.0.0"), ("plain", "libz", "2.0.0"),
    ]
    for eco, pkg, ver in rels:
        assert client.request("POST", "/releases", token="tok-feed", json_body={
            "ecosystem": eco, "package": pkg, "version": ver, "day": 0,
        }).status == 201

    # Advisories
    for aid, eco, fixed, sev in [
        ("A-H1", "heron", "2.0", 80),
        ("A-H2", "heron", "2.1", 80),
        ("A-C", "crane", "2.0", 70),
        ("A-P", "plain", "2.0.0", 60),
    ]:
        assert client.request("POST", "/advisories", token="tok-feed", json_body={
            "advisory_id": aid, "ecosystem": eco, "package": "libz",
            "ranges": [{"introduced": "1.0" if eco != "plain" else "1.0.0", "fixed": fixed}],
            "severity": sev, "likelihood": 100, "day": 0,
        }).status == 201

    # d1, d2, d3 run heron libz 1.0 (A-H1+A-H2 closed by 2.1; A-H1 alone closed by 2.0);
    # d1 also runs crane libz 1.0; d4 & d5 run plain libz 1.0.0
    for did in ["d1", "d2", "d3"]:
        pkgs = [{"ecosystem": "heron", "package": "libz", "version": "1.0"}]
        if did == "d1":
            pkgs.append({"ecosystem": "crane", "package": "libz", "version": "1.0"})
        assert client.request("POST", f"/deployments/{did}/scans", token="tok-scanner", json_body={
            "day": 0, "packages": pkgs,
        }).status == 200
    for did in ["d4", "d5"]:
        assert client.request("POST", f"/deployments/{did}/scans", token="tok-scanner", json_body={
            "day": 0, "packages": [{"ecosystem": "plain", "package": "libz", "version": "1.0.0"}],
        }).status == 200

    # With slots=1 on day 7 (7 mod 7 == 0):
    # - heron libz upgrades across d1,d2,d3 to the SAME version share 1 slot!
    # - plain libz cannot share slots, and crane libz is a separate ecosystem slot.
    p1 = client.request("POST", "/plans", token="tok-ops", json_body={"day": 7, "slots": 1})
    assert p1.status == 201
    up1 = p1.json()["plan"]["upgrades"]
    assert _count_slots(up1) == 1
    assert len(up1) >= 1

    # With slots=4 on day 14: 1 slot heron libz (up to 3 deps) + 1 slot crane libz (d1) + 2 slots plain libz (d4, d5) = 4 slots -> ALL 6 upgrades fit!
    p2 = client.request("POST", "/plans", token="tok-ops", json_body={"day": 14, "slots": 4})
    assert p2.status == 201
    up2 = p2.json()["plan"]["upgrades"]
    assert _count_slots(up2) <= 4
    assert len(up2) == 6
    # Verify at most 1 upgrade per (deployment_id, ecosystem, package), while d1 gets BOTH heron libz and crane libz
    keys2 = [(u["deployment_id"], u["ecosystem"], u["package"]) for u in up2]
    assert len(keys2) == len(set(keys2))
    assert ("d1", "heron", "libz") in keys2 and ("d1", "crane", "libz") in keys2


def test_yanks_freezes_precedence_refusal_replay_and_stage2_roundtrip(
    client: ExposureClient, reset_state: dict,
) -> None:
    """Verify 7-step precedence on POST /yanks & POST /freezes and Stage 2 export/import fidelity."""
    assert client.request("POST", "/releases", token="tok-feed", json_body={"ecosystem": "heron", "package": "libz", "version": "1.0", "day": 1}).status == 201
    assert client.request("POST", "/releases", token="tok-feed", json_body={"ecosystem": "heron", "package": "libz", "version": "2.0", "day": 1}).status == 201
    assert client.request("POST", "/advisories", token="tok-feed", json_body={
        "advisory_id": "A1", "ecosystem": "heron", "package": "libz",
        "ranges": [{"introduced": "1.0", "fixed": "2.0"}],
        "severity": 80, "likelihood": 100, "day": 1,
    }).status == 201
    assert client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
        "day": 2, "packages": [{"ecosystem": "heron", "package": "libz", "version": "0!1.0.0"}],
    }).status == 200

    # Step 4 (422) does NOT record Idempotency-Key on /yanks or /freezes
    assert_error(
        client.request("POST", "/yanks", token="tok-feed", idempotency_key="yk-step4", json_body={"ecosystem": "bad", "package": "libz", "version": "2.0", "day": 3}),
        422, "validation_failed",
    )
    assert client.request("POST", "/yanks", token="tok-feed", idempotency_key="yk-step4", json_body={"ecosystem": "heron", "package": "libz", "version": "2.0.0", "day": 3}).status == 200

    assert_error(
        client.request("POST", "/freezes", token="tok-t1", idempotency_key="fr-step4", json_body={"deployment_id": "d1", "from": 2, "until": 3, "day": 3}),
        422, "validation_failed",
    )
    assert client.request("POST", "/freezes", token="tok-t1", idempotency_key="fr-step4", json_body={"deployment_id": "d1", "from": 7, "until": 7, "day": 3}).status == 201

    # Step 7 refusals (unknown_release on /yanks, body deployment_id 404 on /freezes) DO record Idempotency-Key for replay
    y_ref = client.request("POST", "/yanks", token="tok-feed", idempotency_key="yk-step7", json_body={"ecosystem": "heron", "package": "libz", "version": "9.9", "day": 4})
    assert_error(y_ref, 409, "unknown_release")
    assert client.request("POST", "/releases", token="tok-feed", json_body={"ecosystem": "heron", "package": "libz", "version": "9.9", "day": 5}).status == 201
    y_rep = client.request("POST", "/yanks", token="tok-feed", idempotency_key="yk-step7", json_body={"ecosystem": "heron", "package": "libz", "version": "9.9", "day": 4})
    assert y_rep.status == 409 and y_rep.json() == y_ref.json()

    f_ref = client.request("POST", "/freezes", token="tok-t1", idempotency_key="fr-step7", json_body={"deployment_id": "d3", "from": 8, "until": 9, "day": 5})
    assert_error(f_ref, 404, "not_found")
    f_rep = client.request("POST", "/freezes", token="tok-t1", idempotency_key="fr-step7", json_body={"deployment_id": "d3", "from": 8, "until": 9, "day": 5})
    assert f_rep.status == 404 and f_rep.json() == f_ref.json()

    # Stage 2 export -> reset -> import roundtrip preserves non-plain scan text, yanks, freezes, and idempotency replays
    exported = client.request("GET", "/_test/export", timeout=10.0)
    assert exported.status == 200
    assert client.request("POST", "/_test/reset", json_body={
        "teams": [{"team_id": "tx", "token": "tx"}], "deployments": [],
        "feed_token": "fx", "scanner_token": "sx", "ops_token": "ox",
    }, timeout=10.0).status == 204
    assert client.request("POST", "/_test/import", raw_body=exported.raw, timeout=10.0).status == 204

    assert client.request("GET", "/deployments/d1", token="tok-t1").json()["deployment"]["packages"] == [
        {"ecosystem": "heron", "package": "libz", "version": "0!1.0.0"},
    ]
    assert_error(
        client.request("POST", "/yanks", token="tok-feed", json_body={"ecosystem": "heron", "package": "libz", "version": "2.0", "day": 6}),
        409, "already_yanked",
    )
    # Day 7 is frozen on d1 -> 0 upgrades; day 10 is unfrozen -> upgrades to non-yanked 9.9
    p7 = client.request("POST", "/plans", token="tok-ops", json_body={"day": 7, "slots": 5})
    assert p7.status == 201 and p7.json()["plan"]["upgrades"] == []
    p10 = client.request("POST", "/plans", token="tok-ops", json_body={"day": 10, "slots": 5})
    assert p10.status == 201 and p10.json()["plan"]["upgrades"] == [
        {"deployment_id": "d1", "ecosystem": "heron", "package": "libz", "version": "9.9"},
    ]
