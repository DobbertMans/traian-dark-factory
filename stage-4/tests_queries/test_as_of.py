"""Stage 3: `as_of` on GET /deployments/{id}, GET /exposures and GET /summary."""
import pytest

KEYS = ["d1/A1"]


@pytest.fixture
def history(api):
    """d1 over time (A1: libz [1.0.0, 1.2.0), severity 95, fix_by = opened + 7):

    day 0 releases | day 1 A1 published | day 2 scan 1.0.0 (A1 opens)
    day 5 change criticality 5, windows [1, 2] | day 6 A1 exploited
    day 8 scan 1.2.0 (A1 closes) | day 10 scan 1.0.0 (A1 opens again) | day 20 last request
    """
    api.release("libz", "1.0.0")
    api.release("libz", "1.2.0")
    api.advisory("A1", "libz", [{"introduced": "1.0.0", "fixed": "1.2.0"}], 95, 1)
    api.scan("d1", [("libz", "1.0.0")], 2)
    api.change("d1", 5, criticality=5, windows=[1, 2])
    api.exploit("A1", 6)
    api.scan("d1", [("libz", "1.2.0")], 8)
    api.scan("d1", [("libz", "1.0.0")], 10)
    api.release("libz", "1.3.0", day=20)
    return api


def exposures(api, as_of, who="ops", **params):
    r = api.get("/exposures", who, params={"as_of": as_of, **params})
    assert r.status_code == 200, r.text
    return r.json()["exposures"]


def summary(api, as_of):
    r = api.get("/summary", params={"as_of": as_of})
    assert r.status_code == 200, r.text
    return r.json()


# ---------------- exposures ----------------
@pytest.mark.parametrize("day", [0, 1])
def test_exposures_before_the_scan_are_empty(history, day):
    assert exposures(history, day) == []


@pytest.mark.parametrize("day", [2, 3, 4, 5])
def test_exposure_as_it_was_before_the_exploit(history, day):
    (exp,) = exposures(history, day)
    assert exp == {"deployment_id": "d1", "advisory_id": "A1", "ecosystem": "plain", "package": "libz",
                   "version": "1.0.0", "via": ["libz"], "opened_day": 2, "fix_by": 9,
                   "exploited": False, "overdue": False, "accepted_until": None}


@pytest.mark.parametrize("day", [6, 7])
def test_exposure_exploited_from_the_exploit_day(history, day):
    (exp,) = exposures(history, day)
    assert exp["exploited"] is True and exp["overdue"] is False


@pytest.mark.parametrize("day", [8, 9])
def test_exposure_closed_by_the_scan_is_absent_from_that_day(history, day):
    assert exposures(history, day) == []


def test_reopened_exposure_is_new_and_overdue_depends_on_as_of(history):
    (exp,) = exposures(history, 10)
    assert (exp["opened_day"], exp["fix_by"], exp["overdue"], exp["exploited"]) == (10, 17, False, True)
    assert exposures(history, 17)[0]["overdue"] is False  # day 17 is not greater than fix_by
    assert exposures(history, 18)[0]["overdue"] is True
    assert exposures(history, 20)[0]["overdue"] is True


def test_as_of_equal_to_highest_day_matches_the_present(history):
    assert history.get("/exposures", params={"as_of": 20}).json() == history.get("/exposures").json()
    assert history.get("/summary", params={"as_of": 20}).json() == history.get("/summary").json()
    assert history.get("/deployments/d1", params={"as_of": 20}).json() == history.get("/deployments/d1").json()


def test_exposure_before_its_advisory_is_not_shown_even_if_published_later(api):
    api.release("libz", "1.0.0")
    api.scan("d1", [("libz", "1.0.0")], 1)
    api.advisory("A1", "libz", [{"introduced": None, "fixed": None}], 50, 4)
    assert exposures(api, 3) == []
    (exp,) = exposures(api, 4)
    assert exp["opened_day"] == 4 and exp["fix_by"] == 94


def test_exposure_version_text_and_via_are_those_of_the_day(api):
    api.release("libz", "1.0", ecosystem="heron")
    api.release("api", "1.0", ecosystem="heron",
                requires=[{"package": "libz", "range": {"introduced": None, "fixed": None}}])
    api.advisory("A1", "libz", [{"introduced": None, "fixed": None}], 50, 1, ecosystem="heron")
    api.scan("d1", [("libz", "1.0", "heron")], 2)
    api.scan("d1", [("libz", "1.0.0", "heron"), ("api", "1.0", "heron")], 4)  # same version, other text
    (a,) = [e for e in exposures(api, 3) if e["package"] == "libz"]
    (b,) = [e for e in exposures(api, 4) if e["package"] == "libz"]
    assert (a["version"], a["via"], a["opened_day"]) == ("1.0", ["libz"], 2)
    assert (b["version"], b["via"], b["opened_day"]) == ("1.0.0", ["api"], 2)


def test_as_of_combines_with_filters_scope_and_paging(history):
    history.release("libq", "1.0.0", day=20)
    # present has more state, but the past is unchanged by later requests
    assert [e["advisory_id"] for e in exposures(history, 5, ecosystem="plain")] == ["A1"]
    assert exposures(history, 5, ecosystem="wren") == []
    assert exposures(history, 5, deployment_id="d1", limit=1, after="d0/A0")[0]["advisory_id"] == "A1"
    assert exposures(history, 5, after="d1/A1") == []
    assert exposures(history, 5, who="t1")[0]["deployment_id"] == "d1"
    assert exposures(history, 5, who="t2") == []
    r = history.get("/exposures", "t2", params={"as_of": 5, "deployment_id": "d1"})
    assert r.status_code == 404


def test_as_of_pagination_has_more(api):
    api.release("libz", "1.0.0")
    for i in range(3):
        api.advisory(f"A{i}", "libz", [{"introduced": None, "fixed": None}], 50, 1)
    api.scan("d1", [("libz", "1.0.0")], 2)
    api.scan("d1", [], 3)
    page = api.get("/exposures", params={"as_of": 2, "limit": 2}).json()
    assert [e["advisory_id"] for e in page["exposures"]] == ["A0", "A1"] and page["has_more"] is True
    page = api.get("/exposures", params={"as_of": 2, "limit": 2, "after": "d1/A1"}).json()
    assert [e["advisory_id"] for e in page["exposures"]] == ["A2"] and page["has_more"] is False


# ---------------- summary ----------------
def test_summary_as_of_each_day(history):
    # weight = criticality x severity (x10 exploited) (x5 overdue)
    assert summary(history, 0) == {"day": 0, "open_exposures": 0, "overdue": 0, "exploited_open": 0, "risk": 0}
    assert summary(history, 4) == {"day": 4, "open_exposures": 1, "overdue": 0, "exploited_open": 0, "risk": 285}
    assert summary(history, 5)["risk"] == 475            # criticality 5 from day 5
    assert summary(history, 6)["risk"] == 4750 and summary(history, 6)["exploited_open"] == 1
    assert summary(history, 8) == {"day": 8, "open_exposures": 0, "overdue": 0, "exploited_open": 0, "risk": 0}
    assert summary(history, 10)["risk"] == 4750
    s18 = summary(history, 18)
    assert (s18["open_exposures"], s18["overdue"], s18["exploited_open"], s18["risk"]) == (1, 1, 1, 23750)
    assert summary(history, 20)["day"] == 20


def test_summary_as_of_uses_criticality_of_that_day(history):
    assert summary(history, 4)["risk"] == 3 * 95
    assert summary(history, 5)["risk"] == 5 * 95


# ---------------- deployments ----------------
def test_deployment_as_of_before_any_scan(history):
    dep = history.get("/deployments/d1", params={"as_of": 1}).json()["deployment"]
    assert dep == {"deployment_id": "d1", "team_id": "t1", "criticality": 3, "windows": [0, 3],
                   "packages": [], "last_scan_day": None}


def test_deployment_as_of_follows_scans_and_changes(history):
    def at(day):
        return history.get("/deployments/d1", params={"as_of": day}).json()["deployment"]
    assert (at(2)["packages"][0]["version"], at(2)["last_scan_day"], at(2)["criticality"]) == ("1.0.0", 2, 3)
    assert (at(4)["windows"], at(4)["last_scan_day"]) == ([0, 3], 2)
    assert (at(5)["windows"], at(5)["criticality"]) == ([1, 2], 5)
    assert (at(9)["packages"][0]["version"], at(9)["last_scan_day"]) == ("1.2.0", 8)
    assert (at(10)["packages"][0]["version"], at(10)["last_scan_day"]) == ("1.0.0", 10)
    assert at(15)["last_scan_day"] == 10


def test_deployment_as_of_access_rules(history):
    assert history.get("/deployments/d1", "t1", params={"as_of": 3}).status_code == 200
    assert history.get("/deployments/d1", "t2", params={"as_of": 3}).status_code == 404
    assert history.get("/deployments/zzz", params={"as_of": 99}).status_code == 404  # id before as_of
    assert history.get("/deployments/d1", "feed", params={"as_of": 3}).status_code == 403


# ---------------- validation ----------------
@pytest.mark.parametrize("value", ["21", "100", "-1", "abc", "", "1.5", " 3", "3 ", "+3", "1e1", "²", "null", "true"])
def test_invalid_as_of_is_422_everywhere(history, value):
    for path in ("/exposures", "/summary", "/deployments/d1"):
        r = history.get(path, params={"as_of": value})
        assert r.status_code == 422 and r.json()["error"]["code"] == "validation_failed", (path, value)


def test_as_of_boundaries(history):
    for path in ("/exposures", "/summary", "/deployments/d1"):
        assert history.get(path, params={"as_of": 0}).status_code == 200
        assert history.get(path, params={"as_of": 20}).status_code == 200
        assert history.get(path, params={"as_of": 21}).status_code == 422


def test_as_of_does_not_move_the_clock_or_state(history):
    before = history.get("/summary").json()
    history.get("/exposures", params={"as_of": 3})
    history.get("/summary", params={"as_of": 3})
    assert history.get("/summary").json() == before
    assert history.post("/releases", "feed", {"package": "libx", "version": "1.0.0", "day": 19}).status_code == 409


def test_summary_as_of_access(history):
    assert history.get("/summary", "t1", params={"as_of": 3}).status_code == 403
    assert history.get("/summary", "bogus", params={"as_of": 3}).status_code == 401
    assert history.get("/summary", "t1", params={"as_of": "bad"}).status_code == 403  # caller before value


def test_bad_limit_or_after_wins_over_as_of(history):
    for params in ({"limit": 0, "as_of": 99}, {"after": "bad", "as_of": 99}, {"limit": "x", "after": "y", "as_of": "z"}):
        r = history.get("/exposures", params=params)
        assert r.status_code == 422
    assert history.get("/exposures", params={"as_of": 99, "limit": 5}).status_code == 422


def test_past_survives_restart(history):
    from app import main
    want = [exposures(history, d) for d in (3, 7, 9, 12)]
    main.store.db.close()
    main.store = None
    assert [exposures(history, d) for d in (3, 7, 9, 12)] == want
    assert summary(history, 7)["risk"] == 4750
