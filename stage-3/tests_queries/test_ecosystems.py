"""Stage 2: ecosystem fields and the GET /exposures?ecosystem= filter."""
import pytest

VERSIONS = {"plain": "1.0.0", "wren": "1.4.0-rc.2+exp.7", "heron": "1!0.3", "crane": "2:0.9~rc1-1"}
FIXED = {"plain": "9.0.0", "wren": "9.0.0", "heron": "2!0", "crane": "9:1"}


@pytest.fixture
def mixed(api):
    """d1 runs `libz` in every ecosystem; one advisory per ecosystem hits it."""
    for eco, version in VERSIONS.items():
        api.release("libz", version, ecosystem=eco)
    for eco in VERSIONS:
        api.advisory(f"A-{eco}", "libz", [{"introduced": None, "fixed": FIXED[eco]}], 50, 1, ecosystem=eco)
    api.scan("d1", [("libz", v, eco) for eco, v in VERSIONS.items()], 2)
    return api


def test_default_ecosystem_is_plain_in_every_record(api):
    api.release("libz", "1.0.0")
    api.advisory("A1", "libz", [{"introduced": None, "fixed": "2.0.0"}], 50, 1)
    api.scan("d1", [("libz", "1.0.0")], 2)
    assert api.get("/advisories/A1").json()["advisory"]["ecosystem"] == "plain"
    assert api.get("/deployments/d1").json()["deployment"]["packages"] == [
        {"ecosystem": "plain", "package": "libz", "version": "1.0.0"}]
    exp = api.get("/exposures").json()["exposures"]
    assert [(e["ecosystem"], e["package"], e["version"]) for e in exp] == [("plain", "libz", "1.0.0")]


def test_same_name_in_two_ecosystems_are_separate_packages(mixed):
    exps = mixed.get("/exposures").json()["exposures"]
    assert [(e["advisory_id"], e["ecosystem"]) for e in exps] == [
        ("A-crane", "crane"), ("A-heron", "heron"), ("A-plain", "plain"), ("A-wren", "wren")]


def test_deployment_packages_ordered_by_ecosystem_then_package(mixed):
    mixed.release("aaa", "1.0.0", day=2, ecosystem="wren")
    mixed.scan("d1", [("libz", v, e) for e, v in VERSIONS.items()] + [("aaa", "1.0.0", "wren")], 5)
    pkgs = mixed.get("/deployments/d1").json()["deployment"]["packages"]
    assert [(p["ecosystem"], p["package"]) for p in pkgs] == [
        ("crane", "libz"), ("heron", "libz"), ("plain", "libz"), ("wren", "aaa"), ("wren", "libz")]


def test_exposures_keep_version_text_as_scanned(mixed):
    by_eco = {e["ecosystem"]: e["version"] for e in mixed.get("/exposures").json()["exposures"]}
    assert by_eco == VERSIONS


@pytest.mark.parametrize("eco", ["plain", "wren", "heron", "crane"])
def test_ecosystem_filter(mixed, eco):
    exps = mixed.get("/exposures", params={"ecosystem": eco}).json()["exposures"]
    assert [e["advisory_id"] for e in exps] == [f"A-{eco}"]
    assert all(e["ecosystem"] == eco for e in exps)


def test_ecosystem_filter_with_no_matches(api):
    api.release("libz", "1.0.0")
    assert api.get("/exposures", params={"ecosystem": "wren"}).json() == {"exposures": [], "has_more": False}


@pytest.mark.parametrize("value", ["", "PLAIN", "Wren", "rust", "plain ", "null", "0"])
def test_ecosystem_filter_invalid_is_422(mixed, value):
    for who in ("ops", "t1"):
        r = mixed.get("/exposures", who, params={"ecosystem": value})
        assert r.status_code == 422 and r.json()["error"]["code"] == "validation_failed", (who, value)


def test_ecosystem_filter_combines_with_team_deployment_and_paging(mixed):
    r = mixed.get("/exposures", "t2", params={"ecosystem": "plain"})
    assert r.json() == {"exposures": [], "has_more": False}  # d1 belongs to t1
    r = mixed.get("/exposures", "t1", params={"ecosystem": "heron", "deployment_id": "d1", "limit": 1})
    assert [e["advisory_id"] for e in r.json()["exposures"]] == ["A-heron"] and r.json()["has_more"] is False
    r = mixed.get("/exposures", params={"limit": 2, "after": "d1/A-crane"})
    assert [e["advisory_id"] for e in r.json()["exposures"]] == ["A-heron", "A-plain"]
    assert r.json()["has_more"] is True


def test_filter_validation_runs_after_deployment_lookup(mixed):
    assert mixed.get("/exposures", params={"deployment_id": "nope", "ecosystem": "bad"}).status_code == 404


def test_summary_counts_every_ecosystem(mixed):
    s = mixed.get("/summary").json()
    assert s["open_exposures"] == 4
    assert s["risk"] == 4 * 3 * 50
