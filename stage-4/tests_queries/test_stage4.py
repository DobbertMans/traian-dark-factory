"""Stage 4 reads: amendments, withdrawals, late exploits, late scans, `known`, accepted risk."""
import pytest


def exps(api, who="ops", **params):
    r = api.get("/exposures", who, params=params)
    assert r.status_code == 200, r.text
    return r.json()["exposures"]


def summary(api, **params):
    r = api.get("/summary", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def one(api, **params):
    (e,) = exps(api, **params)
    return e


@pytest.fixture
def base(api):
    """libz 1.0.0 / 1.2.0; advisory A1 covers [1.0.0, 1.2.0), severity 50 (fix_by = opened + 90)."""
    api.release("libz", "1.0.0")
    api.release("libz", "1.2.0")
    api.advisory("A1", "libz", [{"introduced": "1.0.0", "fixed": "1.2.0"}], 50, 1)
    return api


# ---------------- advisory record ----------------
def test_advisory_record_after_amendment_and_withdrawal(base):
    adv = base.amend("A1", 3, severity=95)["advisory"]
    assert (adv["severity"], adv["amended_day"], adv["withdrawn_day"]) == (95, 3, None)
    assert adv["ranges"] == [{"introduced": "1.0.0", "fixed": "1.2.0"}]
    base.amend("A1", 4, ranges=[{"introduced": None, "fixed": "1.1.0"}])
    adv = base.get("/advisories/A1").json()["advisory"]
    assert (adv["severity"], adv["amended_day"]) == (95, 4)
    assert adv["ranges"] == [{"introduced": None, "fixed": "1.1.0"}]
    adv = base.withdraw("A1", 6)["advisory"]
    assert (adv["amended_day"], adv["withdrawn_day"]) == (4, 6)
    assert base.get("/advisories/A1").json()["advisory"]["withdrawn_day"] == 6


# ---------------- dynamic fix_by ----------------
def test_fix_by_follows_the_severity_of_the_day_read(base):
    base.scan("d1", [("libz", "1.0.0")], 2)
    assert one(base)["fix_by"] == 92
    base.amend("A1", 5, severity=95)                 # now a 7-day SLA
    cur = one(base)
    assert (cur["opened_day"], cur["fix_by"]) == (2, 9)
    assert one(base, as_of=4)["fix_by"] == 92        # severity 50 on day 4
    assert one(base, as_of=5)["fix_by"] == 9
    assert one(base, as_of=5)["overdue"] is False    # day 5 <= 9


def test_amendment_can_make_an_exposure_overdue_at_once(base):
    base.scan("d1", [("libz", "1.0.0")], 2)
    base.release("libz", "1.3.0", day=20)
    assert one(base)["overdue"] is False             # fix_by 92, day 20
    base.amend("A1", 21, severity=95)                # fix_by 9 < 21
    e = one(base)
    assert (e["fix_by"], e["overdue"]) == (9, True)
    assert summary(base)["overdue"] == 1
    assert one(base, as_of=20)["overdue"] is False


def test_severity_amendment_changes_summary_weights(base):
    base.scan("d1", [("libz", "1.0.0")], 2)           # criticality 3
    assert summary(base)["risk"] == 3 * 50
    base.amend("A1", 3, severity=80)
    assert summary(base)["risk"] == 3 * 80
    assert summary(base, as_of=2)["risk"] == 3 * 50
    assert summary(base, as_of=3)["risk"] == 3 * 80


# ---------------- amendments of ranges / withdrawal ----------------
def test_range_amendment_closes_and_opens_exposures_at_its_day(base):
    base.scan("d1", [("libz", "1.0.0")], 2)
    base.scan("d10", [("libz", "1.2.0")], 2)          # not covered at first
    base.amend("A1", 4, ranges=[{"introduced": "1.1.0", "fixed": None}])
    assert [e["deployment_id"] for e in exps(base)] == ["d10"]
    assert one(base)["opened_day"] == 4
    assert [e["deployment_id"] for e in exps(base, as_of=3)] == ["d1"]
    assert [e["deployment_id"] for e in exps(base, as_of=4)] == ["d10"]


def test_withdrawal_removes_exposures_from_its_day(base):
    base.scan("d1", [("libz", "1.0.0")], 2)
    base.withdraw("A1", 5)
    assert exps(base) == [] and summary(base)["open_exposures"] == 0
    assert len(exps(base, as_of=4)) == 1
    assert exps(base, as_of=5) == []
    assert summary(base, as_of=4)["open_exposures"] == 1


def test_scan_after_withdrawal_opens_nothing(base):
    base.withdraw("A1", 3)
    base.scan("d1", [("libz", "1.0.0")], 4)
    assert exps(base) == []


def test_exposure_before_publication_is_not_shown_for_as_of_before_it(base):
    base.advisory("A2", "libz", [{"introduced": None, "fixed": None}], 50, 3)
    base.scan("d1", [("libz", "1.0.0")], 4)
    assert {e["advisory_id"] for e in exps(base)} == {"A1", "A2"}
    assert {e["advisory_id"] for e in exps(base, as_of=3)} == set()


# ---------------- exploits found late ----------------
def test_exploit_since_is_the_exploited_day(base):
    base.scan("d1", [("libz", "1.0.0")], 2)
    base.release("libz", "1.3.0", day=10)
    adv = base.exploit("A1", 10, since=4)["advisory"]
    assert adv["exploited_day"] == 4
    assert one(base)["exploited"] is True
    assert one(base, as_of=3)["exploited"] is False
    assert one(base, as_of=4)["exploited"] is True    # as known now: since day 4
    assert summary(base, as_of=3)["exploited_open"] == 0
    assert summary(base, as_of=4)["risk"] == 3 * 50 * 10
    assert summary(base, as_of=3)["risk"] == 3 * 50


def test_exploit_since_visible_only_to_reads_that_knew_it(base):
    base.scan("d1", [("libz", "1.0.0")], 2)
    base.release("libz", "1.3.0", day=10)
    base.exploit("A1", 10, since=4)
    assert one(base, as_of=4, known=9)["exploited"] is False  # flag accepted at day 10: unknown at day 9
    assert one(base, as_of=4, known=10)["exploited"] is True


# ---------------- late scans ----------------
def test_late_scan_before_a_later_scan_only_changes_the_gap(base):
    base.scan("d1", [("libz", "1.2.0")], 2)           # not exposed
    base.scan("d1", [("libz", "1.2.0")], 8)
    base.scan("d1", [("libz", "1.0.0")], 4)           # late: runs 1.0.0 from day 4 until the day-8 scan
    dep = base.get("/deployments/d1").json()["deployment"]
    assert dep["packages"] == [{"ecosystem": "plain", "package": "libz", "version": "1.2.0"}]
    assert dep["last_scan_day"] == 8                  # highest scan day, not the latest request
    assert exps(base) == []                           # closed again at day 8
    assert [e["opened_day"] for e in exps(base, as_of=5)] == [4]
    assert exps(base, as_of=3) == [] and exps(base, as_of=8) == []
    assert base.get("/deployments/d1", params={"as_of": 5}).json()["deployment"]["last_scan_day"] == 4


def test_late_scan_with_no_later_scan_defines_the_present(base):
    base.release("libz", "1.3.0", day=9)
    base.scan("d1", [("libz", "1.2.0")], 3)
    base.scan("d1", [("libz", "1.0.0")], 2)           # earlier day, but a later scan exists (day 3)
    assert exps(base) == []
    assert one(base, as_of=2)["opened_day"] == 2
    assert exps(base, as_of=3) == []


def test_late_scan_moves_opened_day_and_fix_by(base):
    base.scan("d1", [("libz", "1.0.0")], 8)
    assert one(base)["opened_day"] == 8
    base.scan("d1", [("libz", "1.0.0")], 5)           # same package earlier: first moment 5 is a "last scan" now
    # the day-8 scan is the later one and says the same thing, so the exposure runs from day 5
    e = one(base)
    assert (e["opened_day"], e["fix_by"]) == (5, 95)
    assert one(base, as_of=5)["opened_day"] == 5


def test_late_scan_window_is_fourteen_days(base):
    base.release("libz", "1.3.0", day=20)
    assert base.post("/deployments/d1/scans", "scanner", {"day": 5, "packages": []}).status_code == 409
    assert base.post("/deployments/d1/scans", "scanner", {"day": 6, "packages": []}).status_code == 200
    assert base.get("/summary").json()["day"] == 20      # a late scan never lowers the clock


# ---------------- known ----------------
@pytest.fixture
def late(base):
    """Exposure opens day 2 and closes at day 5; a late scan (accepted after day 5) closes it on day 2."""
    base.scan("d1", [("libz", "1.0.0")], 2)
    base.scan("d1", [("libz", "1.2.0")], 5)
    base.scan("d1", [("libz", "1.2.0")], 2)           # late: day 2, accepted after the day-5 scan
    return base


def test_known_excludes_requests_after_the_first_later_day(late):
    assert exps(late, as_of=2) == []                              # as known now
    assert len(exps(late, as_of=2, known=2)) == 1                 # day-5 scan and late scan not yet seen
    assert len(exps(late, as_of=2, known=4)) == 1
    assert exps(late, as_of=2, known=5) == []                     # everything accepted by day 5 incl. the late scan
    assert [e["opened_day"] for e in exps(late, as_of=3, known=3)] == [2]
    assert exps(late, as_of=5, known=5) == []


def test_known_equal_to_highest_day_matches_no_known(late):
    for as_of in (0, 2, 4, 5):
        assert exps(late, as_of=as_of, known=5) == exps(late, as_of=as_of)
        assert summary(late, as_of=as_of, known=5) == summary(late, as_of=as_of)


def test_summary_with_known(late):
    assert summary(late, as_of=2, known=3) == {"day": 2, "open_exposures": 1, "overdue": 0,
                                               "exploited_open": 0, "risk": 150}
    assert summary(late, as_of=2, known=5)["open_exposures"] == 0


def test_known_hides_later_amendments(base):
    base.scan("d1", [("libz", "1.0.0")], 2)
    base.amend("A1", 6, severity=95)
    base.release("libz", "1.3.0", day=9)
    assert one(base, as_of=6, known=6)["fix_by"] == 2 + 7
    assert one(base, as_of=5, known=5)["fix_by"] == 2 + 90


def test_known_with_a_withdrawal_and_with_changes(base):
    base.scan("d1", [("libz", "1.0.0")], 2)
    base.withdraw("A1", 4)
    base.change("d1", 5, criticality=5)
    assert exps(base, as_of=3, known=3) != []
    assert exps(base, as_of=4) == []
    assert exps(base, as_of=3, known=3)[0]["advisory_id"] == "A1"
    assert summary(base, as_of=3, known=3)["risk"] == 150


def test_known_validation(late):
    for params in ({"known": 5}, {"as_of": 3, "known": 2}, {"as_of": 3, "known": 6}, {"as_of": 3, "known": ""},
                   {"as_of": 3, "known": "x"}, {"as_of": 3, "known": "-1"}, {"as_of": 3, "known": "3.0"},
                   {"as_of": 3, "known": "03"}, {"as_of": 3, "known": "true"}):
        for path in ("/exposures", "/summary"):
            r = late.get(path, params=params)
            assert r.status_code == 422 and r.json()["error"]["code"] == "validation_failed", (path, params)


def test_known_boundaries_are_valid(late):
    for path in ("/exposures", "/summary"):
        assert late.get(path, params={"as_of": 3, "known": 3}).status_code == 200
        assert late.get(path, params={"as_of": 3, "known": 5}).status_code == 200
        assert late.get(path, params={"as_of": 5, "known": 5}).status_code == 200


def test_known_is_checked_after_as_of_and_after_limit_and_after(late):
    assert late.get("/exposures", params={"as_of": 9, "known": 3}).status_code == 422
    assert late.get("/exposures", params={"as_of": "bad", "known": "bad"}).status_code == 422
    assert late.get("/exposures", params={"as_of": 3, "known": 9, "limit": 0}).status_code == 422
    assert late.get("/exposures", "t2", params={"as_of": 3, "known": 9, "deployment_id": "d1"}).status_code == 404
    assert late.get("/summary", "t1", params={"as_of": 3, "known": 9}).status_code == 403


def test_known_combines_with_filters_scope_and_paging(late):
    late.scan("d10", [("libz", "1.0.0")], 5)
    assert [e["deployment_id"] for e in exps(late, as_of=5, known=5)] == ["d10"]
    assert [e["deployment_id"] for e in exps(late, "t1", as_of=2, known=3)] == ["d1"]
    assert exps(late, "t2", as_of=2, known=3) == []
    assert exps(late, as_of=2, known=3, ecosystem="wren") == []
    assert exps(late, as_of=2, known=3, after="d1/A1") == []


# ---------------- accepted risk ----------------
@pytest.fixture
def exposed(base):
    base.advisory("A2", "libz", [{"introduced": None, "fixed": None}], 95, 1)
    base.scan("d1", [("libz", "1.0.0")], 2)           # A1 fix_by 92, A2 fix_by 9 (criticality 3)
    return base


def test_acceptance_sets_accepted_until_and_zero_weight(exposed):
    assert summary(exposed)["risk"] == 3 * 50 + 3 * 95
    exposed.accept("d1", "A2", 30, 3)
    by_id = {e["advisory_id"]: e for e in exps(exposed)}
    assert by_id["A2"]["accepted_until"] == 30 and by_id["A1"]["accepted_until"] is None
    s = summary(exposed)
    assert s["risk"] == 3 * 50 and s["open_exposures"] == 2


def test_accepted_exposure_is_not_overdue_and_not_counted_overdue(exposed):
    exposed.release("libz", "1.3.0", day=12)           # A2 fix_by 9: overdue at day 12
    assert {e["advisory_id"]: e["overdue"] for e in exps(exposed)} == {"A1": False, "A2": True}
    assert summary(exposed)["overdue"] == 1
    assert summary(exposed)["risk"] == 3 * 50 + 3 * 95 * 5
    exposed.accept("d1", "A2", 20, 12)
    assert {e["advisory_id"]: e["overdue"] for e in exps(exposed)} == {"A1": False, "A2": False}
    assert summary(exposed)["overdue"] == 0
    assert summary(exposed)["risk"] == 3 * 50
    assert summary(exposed)["open_exposures"] == 2  # still open


def test_acceptance_interval_is_inclusive_and_read_by_day(exposed):
    exposed.accept("d1", "A2", 15, 5)
    exposed.release("libz", "1.3.0", day=16)
    for as_of, want in ((4, None), (5, 15), (15, 15), (16, None)):
        e = {x["advisory_id"]: x for x in exps(exposed, as_of=as_of)}["A2"]
        assert e["accepted_until"] == want, as_of
        accepted_weight = 0 if want else 3 * 95 * (5 if as_of > 9 else 1)
        assert summary(exposed, as_of=as_of)["risk"] == 3 * 50 + accepted_weight, as_of
    assert {x["advisory_id"]: x["accepted_until"] for x in exps(exposed)}["A2"] is None   # day 16 > until


def test_overlapping_acceptances_report_the_highest_until(exposed):
    exposed.accept("d1", "A2", 20, 4)
    exposed.accept("d1", "A2", 40, 6)
    exposed.accept("d1", "A2", 10, 6)
    assert {x["advisory_id"]: x["accepted_until"] for x in exps(exposed, as_of=6)}["A2"] == 40
    assert {x["advisory_id"]: x["accepted_until"] for x in exps(exposed, as_of=5)}["A2"] == 20
    # an acceptance that ended no longer covers the day read
    exposed.release("libz", "1.3.0", day=25)
    assert {x["advisory_id"]: x["accepted_until"] for x in exps(exposed, as_of=25)}["A2"] == 40


def test_acceptance_after_overdue_returns_weight_after_it_ends(exposed):
    exposed.release("libz", "1.3.0", day=12)
    exposed.accept("d1", "A2", 14, 12)
    exposed.release("libz", "1.4.0", day=15)
    e = {x["advisory_id"]: x for x in exps(exposed)}["A2"]
    assert (e["accepted_until"], e["overdue"]) == (None, True)
    assert summary(exposed)["risk"] == 3 * 50 + 3 * 95 * 5


def test_acceptance_with_known_and_as_of(exposed):
    exposed.release("libz", "1.3.0", day=12)
    exposed.accept("d1", "A2", 20, 12)
    exposed.release("libz", "1.4.0", day=13)
    e = {x["advisory_id"]: x for x in exps(exposed, as_of=12, known=12)}["A2"]
    assert e["accepted_until"] == 20
    e = {x["advisory_id"]: x for x in exps(exposed, as_of=11, known=11)}["A2"]
    assert e["accepted_until"] is None and e["overdue"] is True
    assert summary(exposed, as_of=11, known=11)["risk"] == 3 * 50 + 3 * 95 * 5
    assert summary(exposed, as_of=12, known=12)["risk"] == 3 * 50


def test_acceptance_team_scope_on_reads(exposed):
    exposed.accept("d1", "A1", 30, 3, who="t1")
    assert {x["advisory_id"]: x["accepted_until"] for x in exps(exposed, "t1")}["A1"] == 30
    assert exps(exposed, "t2") == []


def test_withdrawn_advisory_acceptance_does_not_resurrect_exposure(exposed):
    exposed.accept("d1", "A2", 30, 3)
    exposed.withdraw("A2", 4)
    assert [e["advisory_id"] for e in exps(exposed)] == ["A1"]


def test_stage4_state_survives_restart(exposed):
    from app import main
    exposed.accept("d1", "A2", 30, 3)
    exposed.amend("A1", 5, severity=95)
    exposed.scan("d1", [("libz", "1.0.0")], 2)
    want = (exps(exposed), summary(exposed), exps(exposed, as_of=3, known=4), summary(exposed, as_of=2))
    main.store.db.close()
    main.store = None
    assert (exps(exposed), summary(exposed), exps(exposed, as_of=3, known=4), summary(exposed, as_of=2)) == want
