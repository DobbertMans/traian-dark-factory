"""Stage 3: `via` on exposures (top-level packages that reach the exposed package)."""
import pytest


def req(package, introduced=None, fixed=None):
    return {"package": package, "range": {"introduced": introduced, "fixed": fixed}}


def via_of(api, package, deployment_id="d1", **params):
    exps = api.get("/exposures", params={"deployment_id": deployment_id, **params}).json()["exposures"]
    return {e["package"]: e["via"] for e in exps}[package]


def expose_all(api, packages, ecosystem="wren"):
    """One advisory per package, covering every version, so every package has an exposure."""
    for p in packages:
        api.advisory(f"A-{p}", p, [{"introduced": None, "fixed": None}], 50, 1, ecosystem=ecosystem)


def test_top_level_package_is_reached_via_itself(api):
    api.release("libz", "1.0.0", ecosystem="wren")
    expose_all(api, ["libz"])
    api.scan("d1", [("libz", "1.0.0", "wren")], 2)
    assert via_of(api, "libz") == ["libz"]


def test_via_lists_every_top_level_in_package_order_without_repeats(api):
    api.release("libz", "1.0.0", ecosystem="wren")
    api.release("worker", "1.0.0", ecosystem="wren", requires=[req("libz", "1.0.0", "2.0.0")])
    api.release("api", "1.0.0", ecosystem="wren", requires=[req("libz", "1.0.0", "2.0.0")])
    api.release("tool", "1.0.0", ecosystem="wren")
    expose_all(api, ["libz", "api"])
    api.scan("d1", [(p, "1.0.0", "wren") for p in ("worker", "libz", "tool", "api")], 2)
    assert via_of(api, "libz") == ["api", "worker"]
    assert via_of(api, "api") == ["api"]


def test_via_follows_chains_and_diamonds_once(api):
    api.release("libz", "1.0.0", ecosystem="wren")
    api.release("api", "1.0.0", ecosystem="wren", requires=[req("libz")])
    api.release("worker", "1.0.0", ecosystem="wren", requires=[req("libz")])
    api.release("app", "1.0.0", ecosystem="wren", requires=[req("api"), req("worker")])
    expose_all(api, ["libz", "api"])
    api.scan("d1", [(p, "1.0.0", "wren") for p in ("libz", "api", "worker", "app")], 2)
    assert via_of(api, "libz") == ["app"]
    assert via_of(api, "api") == ["app"]


def test_requirement_that_does_not_hold_still_links_packages(api):
    api.release("libz", "3.0.0", ecosystem="wren")
    api.release("api", "1.0.0", ecosystem="wren", requires=[req("libz", "1.0.0", "2.0.0")])
    expose_all(api, ["libz"])
    api.scan("d1", [("libz", "3.0.0", "wren"), ("api", "1.0.0", "wren")], 2)
    assert via_of(api, "libz") == ["api"]


def test_requirement_on_package_the_deployment_does_not_run_is_ignored(api):
    api.release("libz", "1.0.0", ecosystem="wren")
    api.release("api", "1.0.0", ecosystem="wren", requires=[req("missing")])
    expose_all(api, ["libz", "api"])
    api.scan("d1", [("libz", "1.0.0", "wren"), ("api", "1.0.0", "wren")], 2)
    assert via_of(api, "libz") == ["libz"] and via_of(api, "api") == ["api"]


def test_requirement_of_the_version_running_is_what_counts(api):
    api.release("libz", "1.0.0", ecosystem="wren")
    api.release("api", "1.0.0", ecosystem="wren")
    api.release("api", "2.0.0", ecosystem="wren", requires=[req("libz")])
    expose_all(api, ["libz"])
    api.scan("d1", [("libz", "1.0.0", "wren"), ("api", "1.0.0", "wren")], 2)
    assert via_of(api, "libz") == ["libz"]
    api.scan("d1", [("libz", "1.0.0", "wren"), ("api", "2.0.0", "wren")], 3)
    assert via_of(api, "libz") == ["api"]


def test_cycle_has_no_top_level_so_via_is_empty(api):
    api.release("a", "1.0.0", ecosystem="wren", requires=[req("b")])
    api.release("b", "1.0.0", ecosystem="wren", requires=[req("a")])
    expose_all(api, ["a", "b"])
    api.scan("d1", [("a", "1.0.0", "wren"), ("b", "1.0.0", "wren")], 2)
    assert via_of(api, "a") == [] and via_of(api, "b") == []


def test_requirements_stay_inside_their_ecosystem(api):
    api.release("libz", "1.0.0", ecosystem="wren")
    api.release("libz", "1.0.0", ecosystem="crane")
    api.release("api", "1.0.0", ecosystem="wren", requires=[req("libz")])
    expose_all(api, ["libz"], ecosystem="crane")
    api.scan("d1", [("libz", "1.0.0", "crane"), ("api", "1.0.0", "wren")], 2)
    assert via_of(api, "libz") == ["libz"]  # api needs wren libz, which d1 does not run


def test_via_is_present_when_empty_of_requirements(api):
    api.release("libz", "1.0.0")
    api.advisory("A1", "libz", [{"introduced": None, "fixed": None}], 50, 1)
    api.scan("d1", [("libz", "1.0.0")], 2)
    exp = api.get("/exposures").json()["exposures"][0]
    assert exp["via"] == ["libz"]
