"""Black-box tests for Stage 4 POST /acceptances, accepted_until, zero risk, Rule 4, and failed upgrades."""
from __future__ import annotations

import itertools
from typing import Any

from conftest import ExposureClient, assert_error
from test_co_upgrade_plans import cmp_versions, count_slots, in_range, _release_for, _rule3_deployment_ok


def verify_stage4_plan_rules(
    *,
    day: int,
    slots: int,
    plan_upgrades: list[dict[str, str]],
    deployments: dict[str, dict[str, Any]],
    releases: dict[tuple[str, str], list[dict]],
    yanked: set[tuple[str, str, str]],
    frozen_deps: set[str],
    open_exposures: list[dict[str, Any]],
    advisories: dict[str, dict[str, Any]],
    accepted_pairs_on_day: set[tuple[str, str]],
) -> None:
    """Black-box verifier for Stage 4 Rule 3 and Rule 4 (excluding exposures accepted on 'day')."""
    assert count_slots(plan_upgrades) <= slots
    seen_keys: set[tuple[str, str, str]] = set()
    by_dep: dict[str, dict[tuple[str, str], str]] = {}

    for u in plan_upgrades:
        did, eco, pkg, ver = u["deployment_id"], u["ecosystem"], u["package"], u["version"]
        assert (did, eco, pkg) not in seen_keys
        seen_keys.add((did, eco, pkg))
        dep = deployments[did]
        assert did not in frozen_deps
        assert (day % 7) in dep["windows"]
        running = {(p["ecosystem"], p["package"]): p["version"] for p in dep["packages"]}
        assert (eco, pkg) in running
        assert cmp_versions(eco, ver, running[(eco, pkg)]) > 0
        rel = _release_for(releases, eco, pkg, ver)
        assert rel["version"] == ver
        assert (eco, pkg, rel["version"]) not in yanked
        by_dep.setdefault(did, {})[(eco, pkg)] = ver

    for did, dep_ups in by_dep.items():
        running = {(p["ecosystem"], p["package"]): p["version"] for p in deployments[did]["packages"]}
        assert _rule3_deployment_ok(running, dep_ups, releases), f"Rule 3 violated on {did}: {dep_ups}"

    used = count_slots(plan_upgrades)
    if used < slots:
        open_shared = {(u["ecosystem"], u["package"], u["version"]) for u in plan_upgrades if u["ecosystem"] != "plain"}
        for did, dep in deployments.items():
            if did in frozen_deps or (day % 7) not in dep["windows"]:
                continue
            running = {(p["ecosystem"], p["package"]): p["version"] for p in dep["packages"]}
            existing_ups = by_dep.get(did, {})
            # Stage 4 Rule 4: exclude exposures accepted on 'day'
            dep_unaccepted_exps = [
                e for e in open_exposures
                if e["deployment_id"] == did
                and (e["deployment_id"], e["advisory_id"]) not in accepted_pairs_on_day
                and (
                    (e["ecosystem"], e["package"]) not in existing_ups
                    or any(in_range(e["ecosystem"], existing_ups[(e["ecosystem"], e["package"])], r) for r in advisories[e["advisory_id"]]["ranges"])
                )
            ]
            if not dep_unaccepted_exps:
                continue
            cand_lists: list[list[tuple[tuple[str, str], str]]] = []
            for (eco, pkg), cur_v in running.items():
                if (eco, pkg) in existing_ups:
                    continue
                opts = [
                    rel["version"] for rel in releases.get((eco, pkg), [])
                    if cmp_versions(eco, rel["version"], cur_v) > 0
                    and (eco, pkg, rel["version"]) not in yanked
                ]
                if opts:
                    cand_lists.append([((eco, pkg), v) for v in opts])
            for r_size in range(1, len(cand_lists) + 1):
                for pkg_group in itertools.combinations(cand_lists, r_size):
                    for combo in itertools.product(*pkg_group):
                        add_map = dict(combo)
                        add_slots = sum(
                            1 if (eco == "plain" or (eco, pkg, v) not in open_shared) else 0
                            for (eco, pkg), v in add_map.items()
                        )
                        if used + add_slots > slots:
                            continue
                        merged = dict(existing_ups)
                        merged.update(add_map)
                        if not _rule3_deployment_ok(running, merged, releases):
                            continue
                        closes_any = any(
                            (e["ecosystem"], e["package"]) in add_map
                            and not any(
                                in_range(e["ecosystem"], add_map[(e["ecosystem"], e["package"])], r)
                                for r in advisories[e["advisory_id"]]["ranges"]
                            )
                            for e in dep_unaccepted_exps
                        )
                        assert not closes_any, f"Stage 4 Rule 4 violated: {did} could add {add_map}"


def test_acceptances_auth_validation_precedence_isolation_and_idempotency(
    client: ExposureClient, reset_state: dict,
) -> None:
    """Verify POST /acceptances RBAC, validation, 404 isolation, 409 not_exposed, and idempotency."""
    assert client.request("POST", "/releases", token="tok-feed", json_body={"package": "libz", "version": "1.0.0", "day": 1}).status == 201
    assert client.request("POST", "/releases", token="tok-feed", json_body={"package": "libz", "version": "2.0.0", "day": 1}).status == 201
    assert client.request("POST", "/advisories", token="tok-feed", json_body={
        "advisory_id": "A1", "package": "libz",
        "ranges": [{"introduced": "1.0.0", "fixed": "2.0.0"}],
        "severity": 80, "likelihood": 100, "day": 1,
    }).status == 201
    assert client.request("POST", "/advisories", token="tok-feed", json_body={
        "advisory_id": "A-OTHER", "package": "other-pkg",
        "ranges": [{"introduced": None, "fixed": None}],
        "severity": 50, "likelihood": 50, "day": 1,
    }).status == 201
    # Expose d1 (t1) and d3 (t2) to A1 on day 2
    assert client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
        "day": 2, "packages": [{"package": "libz", "version": "1.0.0"}],
    }).status == 200
    assert client.request("POST", "/deployments/d3/scans", token="tok-scanner", json_body={
        "day": 2, "packages": [{"package": "libz", "version": "1.0.0"}],
    }).status == 200

    # Validation errors -> 422
    bad_bodies = [
        {"deployment_id": "d1", "advisory_id": "A1", "until": 1, "day": 2},  # until < day
        {"deployment_id": "d1", "advisory_id": "A1", "until": 5, "day": -1},
        {"deployment_id": "d1", "advisory_id": "A1", "until": True, "day": 2},
        {"deployment_id": "d1", "advisory_id": "A1", "until": 5, "day": True},
        {"deployment_id": "d1", "advisory_id": "A1", "until": 5},
        {"deployment_id": "d1", "advisory_id": "A1", "until": 5, "day": 2, "extra": 1},
        {"deployment_id": "d 1", "advisory_id": "A1", "until": 5, "day": 2},
        {"deployment_id": "d1", "advisory_id": "A/1", "until": 5, "day": 2},
    ]
    for body in bad_bodies:
        assert_error(client.request("POST", "/acceptances", token="tok-ops", json_body=body), 422, "validation_failed")

    # Unknown deployment or foreign team's deployment -> 404 not_found (BEFORE 409 not_exposed!)
    assert_error(
        client.request("POST", "/acceptances", token="tok-ops", json_body={"deployment_id": "d-unknown", "advisory_id": "A-MISSING", "until": 5, "day": 2}),
        404, "not_found",
    )
    assert_error(
        client.request("POST", "/acceptances", token="tok-t1", json_body={"deployment_id": "d3", "advisory_id": "A1", "until": 5, "day": 2}),
        404, "not_found",
    )
    assert_error(
        client.request("POST", "/acceptances", token="tok-t1", json_body={"deployment_id": "d3", "advisory_id": "A-MISSING", "until": 5, "day": 2}),
        404, "not_found",
    )

    # Own/ops deployment with no open exposure (unknown adv, unexposed adv, or closed exposure) -> 409 not_exposed
    assert_error(
        client.request("POST", "/acceptances", token="tok-t1", json_body={"deployment_id": "d1", "advisory_id": "A-MISSING", "until": 5, "day": 2}),
        409, "not_exposed",
    )
    assert_error(
        client.request("POST", "/acceptances", token="tok-ops", json_body={"deployment_id": "d1", "advisory_id": "A-OTHER", "until": 5, "day": 2}),
        409, "not_exposed",
    )

    # Team accepts own deployment d1 with until == day (boundary) -> 201
    acc1 = client.request("POST", "/acceptances", token="tok-t1", idempotency_key="acc-t1", json_body={
        "deployment_id": "d1", "advisory_id": "A1", "until": 2, "day": 2,
    })
    assert acc1.status == 201
    assert acc1.json() == {"acceptance": {"deployment_id": "d1", "advisory_id": "A1", "from": 2, "until": 2}}

    # Ops accepts d3 until day 10 on day 4 -> 201, advances highest_day to 4
    acc3 = client.request("POST", "/acceptances", token="tok-ops", idempotency_key="acc-ops", json_body={
        "deployment_id": "d3", "advisory_id": "A1", "until": 10, "day": 4,
    })
    assert acc3.status == 201
    assert client.request("GET", "/summary", token="tok-ops").json()["day"] == 4

    # 409 stale_time beats 404/409 state errors; idempotency replay beats 409 stale_time (and survives token rotation!)
    assert_error(
        client.request("POST", "/acceptances", token="tok-t1", json_body={"deployment_id": "d3", "advisory_id": "A-MISSING", "until": 5, "day": 3}),
        409, "stale_time",
    )
    assert client.request("POST", "/tokens", token="tok-ops", json_body={"team_id": "t1", "token": "tok-t1-rot", "day": 5}).status == 200
    rep1 = client.request("POST", "/acceptances", token="tok-t1-rot", idempotency_key="acc-t1", json_body={
        "deployment_id": "d1", "advisory_id": "A1", "until": 2, "day": 2,
    })
    assert rep1.status == 201 and rep1.json() == acc1.json()
    assert_error(
        client.request("POST", "/acceptances", token="tok-t1-rot", idempotency_key="acc-t1", json_body={
            "deployment_id": "d1", "advisory_id": "A1", "until": 9, "day": 5,
        }),
        409, "idempotency_key_reuse",
    )


def test_accepted_until_overlapping_overdue_suppression_and_zero_risk_weight(
    client: ExposureClient, reset_state: dict,
) -> None:
    """Verify accepted_until (max overlapping until), overdue=False, weight=0, expiry, and as_of/known."""
    assert client.request("POST", "/releases", token="tok-feed", json_body={"package": "libz", "version": "1.0.0", "day": 1}).status == 201
    assert client.request("POST", "/advisories", token="tok-feed", json_body={
        "advisory_id": "A1", "package": "libz",
        "ranges": [{"introduced": "1.0.0", "fixed": "2.0.0"}],
        "severity": 90, "likelihood": 200, "day": 1,  # fix_by = opened + 7
    }).status == 201
    assert client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
        "day": 2, "packages": [{"package": "libz", "version": "1.0.0"}],
    }).status == 200
    assert client.request("POST", "/advisories/A1/exploited", token="tok-feed", json_body={"day": 3}).status == 200

    # Initially accepted_until is None
    ex3 = client.request("GET", "/exposures", token="tok-ops").json()["exposures"][0]
    assert ex3["accepted_until"] is None and ex3["fix_by"] == 9

    # Day 5: accept [5, 12]; Day 6: overlapping acceptance [6, 10]; Day 8: overlapping acceptance [8, 15]
    assert client.request("POST", "/acceptances", token="tok-t1", json_body={"deployment_id": "d1", "advisory_id": "A1", "until": 12, "day": 5}).status == 201
    assert client.request("POST", "/acceptances", token="tok-t1", json_body={"deployment_id": "d1", "advisory_id": "A1", "until": 10, "day": 6}).status == 201
    assert client.request("POST", "/acceptances", token="tok-ops", json_body={"deployment_id": "d1", "advisory_id": "A1", "until": 15, "day": 8}).status == 201

    # Day 12 (> fix_by=9): accepted_until == 15 (max covering day 12), overdue == False, risk == 0, open_exposures == 1, exploited_open == 1
    assert client.request("POST", "/releases", token="tok-feed", json_body={"package": "bump", "version": "1.0.0", "day": 12}).status == 201
    ex12 = client.request("GET", "/exposures", token="tok-ops").json()["exposures"][0]
    assert ex12["accepted_until"] == 15 and ex12["overdue"] is False and ex12["exploited"] is True
    assert client.request("GET", "/summary", token="tok-ops").json() == {
        "day": 12, "open_exposures": 1, "overdue": 0, "exploited_open": 1, "risk": 0,
    }

    # Day 15 (until == 15, still accepted!): overdue=False, risk=0
    assert client.request("POST", "/releases", token="tok-feed", json_body={"package": "bump", "version": "1.0.1", "day": 15}).status == 201
    assert client.request("GET", "/exposures", token="tok-ops").json()["exposures"][0]["accepted_until"] == 15
    assert client.request("GET", "/summary", token="tok-ops").json()["risk"] == 0

    # Day 16 (until+1, expired!): accepted_until=None, overdue=True, risk = 3 * 90 * 10 * 5 = 13500
    assert client.request("POST", "/releases", token="tok-feed", json_body={"package": "bump", "version": "1.0.2", "day": 16}).status == 201
    ex16 = client.request("GET", "/exposures", token="tok-ops").json()["exposures"][0]
    assert ex16["accepted_until"] is None and ex16["overdue"] is True
    assert client.request("GET", "/summary", token="tok-ops").json() == {
        "day": 16, "open_exposures": 1, "overdue": 1, "exploited_open": 1, "risk": 13500,
    }

    # Historical as_of & known checks with acceptances:
    # - as_of=4 (< from=5): accepted_until=None, risk = 3*90*10 = 2700
    assert client.request("GET", "/exposures", token="tok-ops", query={"as_of": 4}).json()["exposures"][0]["accepted_until"] is None
    assert client.request("GET", "/summary", token="tok-ops", query={"as_of": 4}).json()["risk"] == 2700
    # - as_of=7, known=7 (before day-8 [8,15] acceptance!): accepted_until=12 (from [5,12] and [6,10]), overdue=False, risk=0
    assert client.request("GET", "/exposures", token="tok-ops", query={"as_of": 7, "known": 7}).json()["exposures"][0]["accepted_until"] == 12
    assert client.request("GET", "/summary", token="tok-ops", query={"as_of": 7, "known": 7}).json()["risk"] == 0
    # - as_of=10, known=16: accepted_until=15
    assert client.request("GET", "/exposures", token="tok-ops", query={"as_of": 10, "known": 16}).json()["exposures"][0]["accepted_until"] == 15


def test_stage4_plans_rule4_accepted_exclusion_expiry_co_upgrades_and_failed_upgrades(
    client: ExposureClient, reset_state: dict,
) -> None:
    """Verify Rule 4 excludes accepted exposures on plan day, re-includes on expiry, co-upgrades, and failed upgrades."""
    rels = [
        ("wren", "libz", "1.0.0", []),
        ("wren", "libz", "1.1.0", []),
        ("wren", "api", "1.0.0", [{"package": "libz", "range": {"introduced": None, "fixed": "1.1.0"}}]),
        ("wren", "api", "2.0.0", [{"package": "libz", "range": {"introduced": "1.1.0", "fixed": None}}]),
        ("plain", "libx", "1.0.0", []),
        ("plain", "libx", "2.0.0", []),
    ]
    for eco, pkg, ver, reqs in rels:
        assert client.request("POST", "/releases", token="tok-feed", json_body={
            "ecosystem": eco, "package": pkg, "version": ver, "day": 1, "requires": reqs,
        }).status == 201

    assert client.request("POST", "/advisories", token="tok-feed", json_body={
        "advisory_id": "A-LIBZ", "ecosystem": "wren", "package": "libz",
        "ranges": [{"introduced": None, "fixed": "1.1.0"}],
        "severity": 90, "likelihood": 500, "day": 1,
    }).status == 201
    assert client.request("POST", "/advisories", token="tok-feed", json_body={
        "advisory_id": "A-LIBX-ACC", "package": "libx",
        "ranges": [{"introduced": "1.0.0", "fixed": "2.0.0"}],
        "severity": 90, "likelihood": 500, "day": 1,
    }).status == 201
    assert client.request("POST", "/advisories", token="tok-feed", json_body={
        "advisory_id": "A-LIBX-OPEN", "package": "libx",
        "ranges": [{"introduced": "1.0.0", "fixed": "2.0.0"}],
        "severity": 70, "likelihood": 200, "day": 1,
    }).status == 201

    # d1 (windows [0,3]): runs wren api 1.0.0 + libz 1.0.0 AND plain libx 1.0.0
    # d3 (windows [0,6]): runs plain libx 1.0.0
    assert client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
        "day": 2,
        "packages": [
            {"ecosystem": "wren", "package": "libz", "version": "1.0.0"},
            {"ecosystem": "wren", "package": "api", "version": "1.0.0"},
            {"ecosystem": "plain", "package": "libx", "version": "1.0.0"},
        ],
    }).status == 200
    assert client.request("POST", "/deployments/d3/scans", token="tok-scanner", json_body={
        "day": 2,
        "packages": [{"ecosystem": "plain", "package": "libx", "version": "1.0.0"}],
    }).status == 200

    # Accept A-LIBZ on d1 [2..7] and A-LIBX-ACC on d3 [2..7] and A-LIBX-OPEN on d3 [2..7]
    # Also accept A-LIBX-ACC on d1 [2..7], leaving A-LIBX-OPEN UNACCEPTED on d1!
    for dep, aid in [("d1", "A-LIBZ"), ("d1", "A-LIBX-ACC"), ("d3", "A-LIBX-ACC"), ("d3", "A-LIBX-OPEN")]:
        assert client.request("POST", "/acceptances", token="tok-ops", json_body={
            "deployment_id": dep, "advisory_id": aid, "until": 7, "day": 2,
        }).status == 201

    # Day 3 (mod 7 == 3 in d1 windows): ONLY (d1, A-LIBX-OPEN) is unaccepted!
    # With slots=5: d1 libx MUST be upgraded to 2.0.0 (Rule 4 counts A-LIBX-OPEN), while A-LIBZ need NOT be upgraded!
    p3 = client.request("POST", "/plans", token="tok-ops", json_body={"day": 3, "slots": 5})
    assert p3.status == 201
    ups3 = p3.json()["plan"]["upgrades"]
    assert {"deployment_id": "d1", "ecosystem": "plain", "package": "libx", "version": "2.0.0"} in ups3

    # Build state snapshot for black-box verifier
    rel_map = {
        ("wren", "libz"): [{"version": "1.0.0", "requires": []}, {"version": "1.1.0", "requires": []}],
        ("wren", "api"): [
            {"version": "1.0.0", "requires": [{"package": "libz", "range": {"introduced": None, "fixed": "1.1.0"}}]},
            {"version": "2.0.0", "requires": [{"package": "libz", "range": {"introduced": "1.1.0", "fixed": None}}]},
        ],
        ("plain", "libx"): [{"version": "1.0.0", "requires": []}, {"version": "2.0.0", "requires": []}],
    }
    adv_map = {
        aid: client.request("GET", f"/advisories/{aid}", token="tok-ops").json()["advisory"]
        for aid in ["A-LIBZ", "A-LIBX-ACC", "A-LIBX-OPEN"]
    }
    dep_map = {did: client.request("GET", f"/deployments/{did}", token="tok-ops").json()["deployment"] for did in ["d1", "d2", "d3"]}
    exps_now = client.request("GET", "/exposures", token="tok-ops").json()["exposures"]
    verify_stage4_plan_rules(
        day=3, slots=5, plan_upgrades=ups3, deployments=dep_map, releases=rel_map,
        yanked=set(), frozen_deps=set(), open_exposures=exps_now, advisories=adv_map,
        accepted_pairs_on_day={("d1", "A-LIBZ"), ("d1", "A-LIBX-ACC"), ("d3", "A-LIBX-ACC"), ("d3", "A-LIBX-OPEN")},
    )

    # Failed team upgrade: d1 does NOT carry out day-3 upgrade (stays on libx 1.0.0).
    # Accept A-LIBX-OPEN on d1 [4..7] too. Now on day 7 (in window for d1 & d3), ALL exposures are accepted!
    assert client.request("POST", "/acceptances", token="tok-ops", json_body={
        "deployment_id": "d1", "advisory_id": "A-LIBX-OPEN", "until": 7, "day": 4,
    }).status == 201
    p7 = client.request("POST", "/plans", token="tok-ops", json_body={"day": 7, "slots": 5})
    assert p7.status == 201
    ups7 = p7.json()["plan"]["upgrades"]
    # Verify Stage 4 Rule 4 & Rule 3 (all accepted on day 7 -> fewer than slots / [] is valid!)
    verify_stage4_plan_rules(
        day=7, slots=5, plan_upgrades=ups7, deployments=dep_map, releases=rel_map,
        yanked=set(), frozen_deps=set(), open_exposures=exps_now, advisories=adv_map,
        accepted_pairs_on_day={("d1", "A-LIBZ"), ("d1", "A-LIBX-ACC"), ("d1", "A-LIBX-OPEN"), ("d3", "A-LIBX-ACC"), ("d3", "A-LIBX-OPEN")},
    )

    # On day 10 (10 mod 7 == 3 in d1 windows, after until=7 expired!):
    # d1's failed upgrade on libx AND A-LIBZ co-upgrade (api+libz = 2 slots + libx = 1 slot = 3 slots) MUST now be planned!
    p10 = client.request("POST", "/plans", token="tok-ops", json_body={"day": 10, "slots": 3})
    assert p10.status == 201
    ups10 = p10.json()["plan"]["upgrades"]
    got10 = {(u["deployment_id"], u["ecosystem"], u["package"]): u["version"] for u in ups10}
    assert got10 == {
        ("d1", "wren", "api"): "2.0.0",
        ("d1", "wren", "libz"): "1.1.0",
        ("d1", "plain", "libx"): "2.0.0",
    }
    verify_stage4_plan_rules(
        day=10, slots=3, plan_upgrades=ups10, deployments=dep_map, releases=rel_map,
        yanked=set(), frozen_deps=set(), open_exposures=exps_now, advisories=adv_map,
        accepted_pairs_on_day=set(),
    )
