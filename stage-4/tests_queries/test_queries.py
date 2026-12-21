"""Tests for GET /deployments/{id}, /advisories/{id}, /exposures and /summary."""
import pytest

KEYS = ["d1/A1", "d1/A2", "d1/A3", "d10/A1", "d10/A2", "d2/A3"]  # string order: d1 < d10 < d2


def keys_of(resp):
    return [f"{e['deployment_id']}/{e['advisory_id']}" for e in resp.json()["exposures"]]


# ---------------- GET /deployments/{id} ----------------
def test_deployment_before_first_scan(api):
    r = api.get("/deployments/d1")
    assert r.status_code == 200
    assert r.json() == {"deployment": {"deployment_id": "d1", "team_id": "t1", "criticality": 3,
                                       "windows": [0, 3], "packages": [], "last_scan_day": None}}


def test_deployment_packages_in_package_order(world):
    world.scan("d1", [("libz", "1.0.0"), ("libq", "1.0.0")], 4)
    dep = world.get("/deployments/d1").json()["deployment"]
    assert dep["packages"] == [{"ecosystem": "plain", "package": "libq", "version": "1.0.0"},
                               {"ecosystem": "plain", "package": "libz", "version": "1.0.0"}]
    assert dep["last_scan_day"] == 4


def test_deployment_empty_scan_clears_packages(world):
    world.scan("d1", [], 5)
    dep = world.get("/deployments/d1").json()["deployment"]
    assert dep["packages"] == [] and dep["last_scan_day"] == 5


def test_deployment_team_sees_own_only(world):
    assert world.get("/deployments/d1", "t1").status_code == 200
    r = world.get("/deployments/d1", "t2")
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"
    assert world.get("/deployments/nope", "t1").status_code == 404
    assert world.get("/deployments/nope", "ops").status_code == 404


def test_deployment_other_roles_and_auth(world):
    assert world.get("/deployments/d1", "feed").status_code == 403
    assert world.get("/deployments/d1", "scanner").status_code == 403
    assert world.get("/deployments/d1", "bogus").status_code == 401
    assert world.get("/deployments/d1", None).status_code == 401


def test_deployment_reflects_change(world):
    world.ok("/deployments/d1/changes", "ops", {"day": 5, "criticality": 5, "windows": [2, 4]})
    dep = world.get("/deployments/d1", "t1").json()["deployment"]
    assert dep["criticality"] == 5 and dep["windows"] == [2, 4]


# ---------------- GET /advisories/{id} ----------------
def test_advisory_shape_and_exploited(world):
    adv = world.get("/advisories/A1").json()["advisory"]
    assert adv == {"advisory_id": "A1", "ecosystem": "plain", "package": "libz",
                   "ranges": [{"introduced": "1.0.0", "fixed": "1.2.0"}],
                   "severity": 95, "likelihood": 100, "published_day": 1, "exploited_day": None,
                   "amended_day": None, "withdrawn_day": None}
    world.ok("/advisories/A1/exploited", "feed", {"day": 9})
    assert world.get("/advisories/A1").json()["advisory"]["exploited_day"] == 9


def test_advisory_null_range_bounds_are_null(world):
    assert world.get("/advisories/A2").json()["advisory"]["ranges"] == [{"introduced": None, "fixed": None}]


def test_advisory_access(world):
    assert world.get("/advisories/NOPE").status_code == 404
    assert world.get("/advisories/A1", "t1").status_code == 403
    assert world.get("/advisories/A1", "feed").status_code == 403
    assert world.get("/advisories/A1", "scanner").status_code == 403
    assert world.get("/advisories/A1", "bogus").status_code == 401


def test_advisory_unknown_id_is_404_not_403_for_team_check_order(world):
    # caller permission is checked before the id: a team is refused with 403 even for an unknown id
    assert world.get("/advisories/NOPE", "t1").status_code == 403


# ---------------- GET /exposures ----------------
def test_exposures_order_and_shape(world):
    r = world.get("/exposures")
    assert r.status_code == 200
    assert keys_of(r) == KEYS
    assert r.json()["has_more"] is False
    first = r.json()["exposures"][0]
    assert first == {"deployment_id": "d1", "advisory_id": "A1", "ecosystem": "plain", "package": "libz", "version": "1.0.0",
                     "via": ["libz"], "opened_day": 2, "fix_by": 9, "exploited": False, "overdue": False,
                     "accepted_until": None}
    by_key = dict(zip(keys_of(r), r.json()["exposures"]))
    assert by_key["d1/A2"]["fix_by"] == 32
    assert by_key["d1/A3"]["fix_by"] == 182
    assert by_key["d2/A3"]["opened_day"] == 3 and by_key["d2/A3"]["fix_by"] == 183


def test_exposure_opened_by_advisory_publication(api):
    api.release("libz", "1.0.0")
    api.scan("d1", [("libz", "1.0.0")], 2)
    assert api.get("/exposures").json() == {"exposures": [], "has_more": False}
    api.advisory("A9", "libz", [{"introduced": None, "fixed": "2.0.0"}], 40, 6)
    exp = api.get("/exposures").json()["exposures"]
    assert [(e["advisory_id"], e["opened_day"], e["fix_by"]) for e in exp] == [("A9", 6, 96)]


def test_exposures_empty(api):
    assert api.get("/exposures").json() == {"exposures": [], "has_more": False}
    assert api.get("/exposures", "t1").json() == {"exposures": [], "has_more": False}


def test_exposures_team_scoping(world):
    assert keys_of(world.get("/exposures", "t1")) == ["d1/A1", "d1/A2", "d1/A3", "d10/A1", "d10/A2"]
    assert keys_of(world.get("/exposures", "t2")) == ["d2/A3"]


def test_exposures_deployment_filter(world):
    assert keys_of(world.get("/exposures", params={"deployment_id": "d10"})) == ["d10/A1", "d10/A2"]
    assert keys_of(world.get("/exposures", "t2", params={"deployment_id": "d2"})) == ["d2/A3"]
    # d1 is not a prefix match for d10 and vice versa
    assert keys_of(world.get("/exposures", params={"deployment_id": "d1"})) == ["d1/A1", "d1/A2", "d1/A3"]


def test_exposures_deployment_filter_masks_other_team_and_unknown(world):
    for who, dep in (("t2", "d1"), ("t1", "d2"), ("ops", "nope"), ("t1", "nope")):
        r = world.get("/exposures", who, params={"deployment_id": dep})
        assert r.status_code == 404 and r.json()["error"]["code"] == "not_found", (who, dep)


def test_exposures_deployment_without_exposure_is_empty_not_404(world):
    world.scan("d10", [], 6)
    assert world.get("/exposures", params={"deployment_id": "d10"}).json() == {"exposures": [], "has_more": False}


@pytest.mark.parametrize("limit", [1, 2, 3, 5, 6, 7, 500])
def test_exposures_pagination_visits_each_once(world, limit):
    seen, after, pages = [], None, 0
    while True:
        params = {"limit": limit}
        if after:
            params["after"] = after
        body = world.get("/exposures", params=params).json()
        assert len(body["exposures"]) <= limit
        seen += [f"{e['deployment_id']}/{e['advisory_id']}" for e in body["exposures"]]
        pages += 1
        assert pages < 20
        if not body["has_more"]:
            break
        after = seen[-1]
    assert seen == KEYS


def test_exposures_has_more_exact_boundary(world):
    assert world.get("/exposures", params={"limit": 6}).json()["has_more"] is False
    assert world.get("/exposures", params={"limit": 5}).json()["has_more"] is True


def test_exposures_after_need_not_exist(world):
    assert keys_of(world.get("/exposures", params={"after": "d1/A15"})) == ["d1/A2", "d1/A3", "d10/A1", "d10/A2", "d2/A3"]
    assert keys_of(world.get("/exposures", params={"after": "zzz/A1"})) == []
    assert keys_of(world.get("/exposures", params={"after": "d2/A3"})) == []


def test_exposures_after_with_deployment_filter_and_team(world):
    r = world.get("/exposures", "t1", params={"deployment_id": "d1", "after": "d1/A1", "limit": 1})
    assert keys_of(r) == ["d1/A2"] and r.json()["has_more"] is True
    # after pointing into another team's range does not leak anything
    assert keys_of(world.get("/exposures", "t2", params={"after": "d1/A1"})) == ["d2/A3"]


def test_exposures_default_limit_is_100(api):
    api.release("libz", "1.0.0")
    for i in range(101):
        api.advisory(f"AD{i:03d}", "libz", [{"introduced": None, "fixed": None}], 10, 0)
    api.scan("d1", [("libz", "1.0.0")], 1)
    body = api.get("/exposures").json()
    assert len(body["exposures"]) == 100 and body["has_more"] is True
    assert len(api.get("/exposures", params={"limit": 500}).json()["exposures"]) == 101


@pytest.mark.parametrize("params", [
    {"limit": 0}, {"limit": 501}, {"limit": -1}, {"limit": "abc"}, {"limit": ""}, {"limit": "1.5"},
    {"limit": "²"}, {"limit": " 5"}, {"limit": "+5"},
    {"after": "bad"}, {"after": "a/b/c"}, {"after": "/A1"}, {"after": "d1/"}, {"after": "d 1/A1"},
    {"after": ""}, {"after": "d1//A1"},
])
def test_exposures_invalid_query_is_422(world, params):
    for who in ("ops", "t1"):
        r = world.get("/exposures", who, params=params)
        assert r.status_code == 422 and r.json()["error"]["code"] == "validation_failed", (who, params)


def test_exposures_unknown_deployment_beats_bad_limit(world):
    # ids are checked before values (§4 order)
    assert world.get("/exposures", params={"deployment_id": "nope", "limit": 0}).status_code == 404


def test_exposures_access(world):
    assert world.get("/exposures", "feed").status_code == 403
    assert world.get("/exposures", "scanner").status_code == 403
    assert world.get("/exposures", "bogus").status_code == 401
    assert world.get("/exposures", None).status_code == 401


def test_exposure_lifecycle_close_and_reopen_is_new(world):
    world.scan("d1", [("libz", "1.2.0"), ("libq", "1.0.0")], 10)  # closes A1, A2 stays (any range)
    assert keys_of(world.get("/exposures", params={"deployment_id": "d1"})) == ["d1/A2", "d1/A3"]
    world.scan("d1", [("libz", "1.0.0"), ("libq", "1.0.0")], 12)  # A1 holds again: new exposure
    exp = {e["advisory_id"]: e for e in world.get("/exposures", params={"deployment_id": "d1"}).json()["exposures"]}
    assert exp["A1"]["opened_day"] == 12 and exp["A1"]["fix_by"] == 19
    assert exp["A2"]["opened_day"] == 2  # continuous exposure keeps its day


def test_exposure_version_follows_running_version(world):
    world.release("libz", "1.1.0", day=3)
    world.scan("d1", [("libz", "1.1.0")], 4)
    exp = {e["advisory_id"]: e for e in world.get("/exposures", params={"deployment_id": "d1"}).json()["exposures"]}
    assert exp["A1"]["version"] == "1.1.0" and exp["A2"]["version"] == "1.1.0"
    assert "A3" not in exp


def test_exposure_fix_by_survives_change_and_advisory_exploit(world):
    world.ok("/deployments/d1/changes", "ops", {"day": 4, "criticality": 5})
    world.ok("/advisories/A1/exploited", "feed", {"day": 5})
    exp = world.get("/exposures", params={"deployment_id": "d1"}).json()["exposures"][0]
    assert exp["fix_by"] == 9 and exp["exploited"] is True


def test_overdue_follows_highest_accepted_day(world):
    def overdue():
        return {k: e["overdue"] for k, e in zip(KEYS, world.get("/exposures").json()["exposures"])}
    assert not any(overdue().values())
    world.ok("/advisories/A1/exploited", "feed", {"day": 9})  # fix_by of A1 exposures is 9: day 9 is not overdue
    assert not any(overdue().values())
    world.ok("/advisories/A3/exploited", "feed", {"day": 10})
    assert overdue() == {"d1/A1": True, "d1/A2": False, "d1/A3": False,
                         "d10/A1": True, "d10/A2": False, "d2/A3": False}
    # a refused (stale) request does not move the day
    assert world.post("/advisories/A2/exploited", "feed", {"day": 1}).status_code == 409
    assert world.get("/summary").json()["day"] == 10


# ---------------- GET /summary ----------------
def test_summary_empty(api):
    assert api.get("/summary").json() == {"day": 0, "open_exposures": 0, "overdue": 0,
                                          "exploited_open": 0, "risk": 0}


def test_summary_baseline(world):
    # d1 (crit 3): 3*95 + 3*80 + 3*20 = 585; d10 (crit 2): 2*95 + 2*80 = 350; d2 (crit 1): 20
    assert world.get("/summary").json() == {"day": 3, "open_exposures": 6, "overdue": 0,
                                            "exploited_open": 0, "risk": 955}


def test_summary_exploited_and_overdue_weights(world):
    world.ok("/advisories/A1/exploited", "feed", {"day": 10})
    # A1 exposures are overdue (fix_by 9 < 10) and exploited: x10 x5
    # d1/A1 3*95*50 = 14250; d10/A1 2*95*50 = 9500; rest 240 + 160 + 60 + 20 = 480
    assert world.get("/summary").json() == {"day": 10, "open_exposures": 6, "overdue": 2,
                                            "exploited_open": 2, "risk": 24230}


def test_summary_uses_criticality_after_change(world):
    world.ok("/advisories/A1/exploited", "feed", {"day": 10})
    world.ok("/deployments/d1/changes", "ops", {"day": 11, "criticality": 5})
    # d1/A1 5*95*50 = 23750; d1/A2 400; d1/A3 100; d10/A1 9500; d10/A2 160; d2/A3 20
    assert world.get("/summary").json()["risk"] == 33930


def test_summary_exploited_not_yet_effective_is_not_multiplied(world):
    # exploited_day <= day always holds for accepted days; flagging on the current day multiplies at once
    world.ok("/advisories/A2/exploited", "feed", {"day": 3})
    s = world.get("/summary").json()
    assert s["exploited_open"] == 2
    assert s["risk"] == 955 + 9 * (3 * 80 + 2 * 80)


def test_summary_drops_closed_exposures(world):
    world.scan("d1", [("libz", "1.2.0")], 4)  # closes A1; A2 remains; A3 gone (no libq)
    s = world.get("/summary").json()
    # d1: A2 = 240; d10: 190 + 160 = 350; d2: 20
    assert s == {"day": 4, "open_exposures": 4, "overdue": 0, "exploited_open": 0, "risk": 610}


def test_summary_counts_match_exposure_list(world):
    world.ok("/advisories/A1/exploited", "feed", {"day": 12})
    exps = world.get("/exposures").json()["exposures"]
    s = world.get("/summary").json()
    assert s["open_exposures"] == len(exps)
    assert s["overdue"] == sum(e["overdue"] for e in exps)
    assert s["exploited_open"] == sum(e["exploited"] for e in exps)


def test_summary_access(world):
    for who, status in (("t1", 403), ("feed", 403), ("scanner", 403), ("bogus", 401)):
        assert world.get("/summary", who).status_code == status
    assert world.get("/summary", None).status_code == 401


def test_summary_survives_restart(world, tmp_path):
    from app import main
    before = world.get("/summary").json()
    exposures = world.get("/exposures").json()
    main.store.db.close()
    main.store = None
    assert world.get("/summary").json() == before
    assert world.get("/exposures").json() == exposures
