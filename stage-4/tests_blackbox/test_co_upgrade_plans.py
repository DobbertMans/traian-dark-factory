"""Black-box tests for Stage 3 Rule 3/4 dependency-aware co-upgrade planning."""
from __future__ import annotations

import itertools
import re
import time
from typing import Any

from conftest import ExposureClient


# ---------------------------------------------------------------------------
# Pure black-box version comparator & Rule 3 / Rule 4 invariant verifier
# ---------------------------------------------------------------------------

_NUM_RE = r"(?:0|[1-9][0-9]{0,8})"
_PLAIN_RE = re.compile(rf"^({_NUM_RE})\.({_NUM_RE})\.({_NUM_RE})$")
_WREN_RE = re.compile(rf"^({_NUM_RE})\.({_NUM_RE})\.({_NUM_RE})(?:-([0-9A-Za-z.-]+))?(?:\+([0-9A-Za-z.-]+))?$")
_HERON_RE = re.compile(rf"^(?:({_NUM_RE})!)?({_NUM_RE}(?:\.{_NUM_RE}){{0,4}})(?:(a|b|rc|\.post|\.dev)({_NUM_RE}))?$")
_CRANE_RE = re.compile(r"^(?:([0-9]+):)?([0-9][0-9A-Za-z.+~]*)(?:-([0-9A-Za-z.+~]+))?$")


def _crane_part_key(part: str) -> tuple[tuple[int, Any], ...]:
    tokens: list[tuple[int, Any]] = []
    i = 0
    n = len(part)
    while i < n:
        # non-digit run
        nd_start = i
        while i < n and not part[i].isdigit():
            i += 1
        nd = part[nd_start:i]
        nd_mapped = tuple(
            -1 if ch == "~" else (200 if ch == "." else (201 if ch == "+" else ord(ch)))
            for ch in nd
        )
        tokens.append((0, nd_mapped))
        # digit run
        d_start = i
        while i < n and part[i].isdigit():
            i += 1
        d = part[d_start:i]
        tokens.append((1, int(d) if d else 0))
    return tuple(tokens)


def _cmp_crane_parts(a: str, b: str) -> int:
    ka = _crane_part_key(a)
    kb = _crane_part_key(b)
    # Compare alternating non-digit and digit runs with empty sentinel
    max_len = max(len(ka), len(kb))
    for idx in range(max_len):
        is_digit = idx % 2 == 1
        va = ka[idx][1] if idx < len(ka) else (0 if is_digit else ())
        vb = kb[idx][1] if idx < len(kb) else (0 if is_digit else ())
        if is_digit:
            if va != vb:
                return -1 if va < vb else 1
        else:
            # compare tuple char-by-char with end-of-run sentinel 0
            for j in range(max(len(va), len(vb))):
                ca = va[j] if j < len(va) else 0
                cb = vb[j] if j < len(vb) else 0
                if ca != cb:
                    return -1 if ca < cb else 1
    return 0


def _cmp_wren(a: str, b: str) -> int:
    ma, mb = _WREN_RE.match(a), _WREN_RE.match(b)
    assert ma and mb
    ta = (int(ma.group(1)), int(ma.group(2)), int(ma.group(3)))
    tb = (int(mb.group(1)), int(mb.group(2)), int(mb.group(3)))
    if ta != tb:
        return -1 if ta < tb else 1
    pa, pb = ma.group(4), mb.group(4)
    if pa is None and pb is None:
        return 0
    if pa is None:
        return 1
    if pb is None:
        return -1
    parts_a, parts_b = pa.split("."), pb.split(".")
    for ia, ib in zip(parts_a, parts_b):
        na, nb = ia.isdigit(), ib.isdigit()
        if na and nb:
            va, vb = int(ia), int(ib)
            if va != vb:
                return -1 if va < vb else 1
        elif na != nb:
            return 1 if na else -1  # numeric > alphanumeric
        else:
            if ia != ib:
                return -1 if ia < ib else 1
    if len(parts_a) != len(parts_b):
        return -1 if len(parts_a) < len(parts_b) else 1
    return 0


def _heron_key(v: str) -> tuple[Any, ...]:
    m = _HERON_RE.match(v)
    assert m
    epoch = int(m.group(1) or 0)
    comps = [int(x) for x in m.group(2).split(".")]
    comps.extend([0] * (5 - len(comps)))
    suf_map = {".dev": 0, "a": 1, "b": 2, "rc": 3, None: 4, ".post": 5}
    kind = suf_map[m.group(3)]
    snum = int(m.group(4) or 0)
    return (epoch, tuple(comps), kind, snum)


def cmp_versions(eco: str, a: str, b: str) -> int:
    if eco == "plain":
        ma, mb = _PLAIN_RE.match(a), _PLAIN_RE.match(b)
        assert ma and mb
        ta = (int(ma.group(1)), int(ma.group(2)), int(ma.group(3)))
        tb = (int(mb.group(1)), int(mb.group(2)), int(mb.group(3)))
        return 0 if ta == tb else (-1 if ta < tb else 1)
    if eco == "wren":
        return _cmp_wren(a, b)
    if eco == "heron":
        ka, kb = _heron_key(a), _heron_key(b)
        return 0 if ka == kb else (-1 if ka < kb else 1)
    if eco == "crane":
        ma, mb = _CRANE_RE.match(a), _CRANE_RE.match(b)
        assert ma and mb
        ea, eb = int(ma.group(1) or 0), int(mb.group(1) or 0)
        if ea != eb:
            return -1 if ea < eb else 1
        uc = _cmp_crane_parts(ma.group(2), mb.group(2))
        if uc != 0:
            return uc
        return _cmp_crane_parts(ma.group(3) or "0", mb.group(3) or "0")
    raise AssertionError(f"Unknown ecosystem {eco}")


def in_range(eco: str, v: str, rng: dict[str, str | None]) -> bool:
    lo, hi = rng["introduced"], rng["fixed"]
    if lo is not None and cmp_versions(eco, v, lo) < 0:
        return False
    if hi is not None and cmp_versions(eco, v, hi) >= 0:
        return False
    return True


def count_slots(upgrades: list[dict[str, str]]) -> int:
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


def _release_for(releases: dict[tuple[str, str], list[dict]], eco: str, pkg: str, ver: str) -> dict:
    for rel in releases.get((eco, pkg), []):
        if cmp_versions(eco, rel["version"], ver) == 0:
            return rel
    raise AssertionError(f"No matching release for {(eco, pkg, ver)}")


def _rule3_deployment_ok(
    running: dict[tuple[str, str], str],
    dep_upgrades: dict[tuple[str, str], str],
    releases: dict[tuple[str, str], list[dict]],
) -> bool:
    """Check Stage 3 Rule 3: after carrying out dep_upgrades together, every req of/on upgraded holds."""
    after = dict(running)
    after.update(dep_upgrades)
    upgraded_keys = set(dep_upgrades.keys())
    for (eco, pkg), ver in after.items():
        rel = _release_for(releases, eco, pkg, ver)
        for req in rel["requires"]:
            target_key = (eco, req["package"])
            if (eco, pkg) in upgraded_keys or target_key in upgraded_keys:
                if target_key not in after:
                    return False
                if not in_range(eco, after[target_key], req["range"]):
                    return False
    return True


def verify_stage3_plan_rules(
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
) -> None:
    """Exhaustive (small-instance) black-box verifier for Stage 3 Rule 3 and Rule 4."""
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
        assert rel["version"] == ver  # must emit as released
        assert (eco, pkg, rel["version"]) not in yanked
        by_dep.setdefault(did, {})[(eco, pkg)] = ver

    for did, dep_ups in by_dep.items():
        running = {(p["ecosystem"], p["package"]): p["version"] for p in deployments[did]["packages"]}
        assert _rule3_deployment_ok(running, dep_ups, releases), f"Rule 3 violated on {did}: {dep_ups}"

    used = count_slots(plan_upgrades)
    if used < slots:
        # Rule 4: NO single-deployment addition allowed by Rule 3 can close a still-open exposure within slots
        open_shared = {(u["ecosystem"], u["package"], u["version"]) for u in plan_upgrades if u["ecosystem"] != "plain"}
        for did, dep in deployments.items():
            if did in frozen_deps or (day % 7) not in dep["windows"]:
                continue
            running = {(p["ecosystem"], p["package"]): p["version"] for p in dep["packages"]}
            existing_ups = by_dep.get(did, {})
            # Still-open exposures on did
            dep_open_exps = [
                e for e in open_exposures
                if e["deployment_id"] == did
                and (
                    (e["ecosystem"], e["package"]) not in existing_ups
                    or any(in_range(e["ecosystem"], existing_ups[(e["ecosystem"], e["package"])], r) for r in advisories[e["advisory_id"]]["ranges"])
                )
            ]
            if not dep_open_exps:
                continue
            # Candidate upgrades per non-upgraded package on did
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
            # Search small subsets of packages on did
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
                        # Does add_map close at least one still-open exposure on did?
                        closes_any = any(
                            (e["ecosystem"], e["package"]) in add_map
                            and not any(
                                in_range(e["ecosystem"], add_map[(e["ecosystem"], e["package"])], r)
                                for r in advisories[e["advisory_id"]]["ranges"]
                            )
                            for e in dep_open_exps
                        )
                        assert not closes_any, (
                            f"Rule 4 violated: {did} could add {add_map} within {slots} slots to close exposure"
                        )


# ---------------------------------------------------------------------------
# Stage 3 Co-Upgrade Tests
# ---------------------------------------------------------------------------

def test_spec_api_worker_libz_co_upgrade_example(client: ExposureClient, reset_state: dict) -> None:
    """Verify the exact Stage 3 spec example: api + worker + libz simultaneous co-upgrade vs slots=2."""
    rels = [
        ("wren", "libz", "1.0.0", []),
        ("wren", "libz", "1.1.0", []),
        ("wren", "libz", "2.0.0", []),
        ("wren", "api", "1.0.0", [{"package": "libz", "range": {"introduced": None, "fixed": "1.1.0"}}]),
        ("wren", "api", "2.0.0", [{"package": "libz", "range": {"introduced": "1.1.0", "fixed": None}}]),
        ("wren", "worker", "1.0.0", [{"package": "libz", "range": {"introduced": None, "fixed": "1.1.0"}}]),
        ("wren", "worker", "2.0.0", [{"package": "libz", "range": {"introduced": "1.1.0", "fixed": "2.0.0"}}]),
    ]
    for eco, pkg, ver, reqs in rels:
        assert client.request("POST", "/releases", token="tok-feed", json_body={
            "ecosystem": eco, "package": pkg, "version": ver, "day": 0, "requires": reqs,
        }).status == 201

    assert client.request("POST", "/advisories", token="tok-feed", json_body={
        "advisory_id": "A-LIBZ", "ecosystem": "wren", "package": "libz",
        "ranges": [{"introduced": None, "fixed": "1.1.0"}],
        "severity": 90, "likelihood": 500, "day": 0,
    }).status == 201

    # d1 windows [0, 3]
    assert client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
        "day": 0,
        "packages": [
            {"ecosystem": "wren", "package": "libz", "version": "1.0.0"},
            {"ecosystem": "wren", "package": "api", "version": "1.0.0"},
            {"ecosystem": "wren", "package": "worker", "version": "1.0.0"},
        ],
    }).status == 200

    # With slots=2 on day 0: NO 1- or 2-upgrade set satisfies Rule 3 -> 0 upgrades
    p2 = client.request("POST", "/plans", token="tok-ops", json_body={"day": 0, "slots": 2})
    assert p2.status == 201
    assert p2.json()["plan"]["upgrades"] == []

    # With slots=3 on day 3: MUST co-upgrade api->2.0.0, worker->2.0.0, libz->1.1.0 (NOT libz 2.0.0!)
    p3 = client.request("POST", "/plans", token="tok-ops", json_body={"day": 3, "slots": 3})
    assert p3.status == 201
    ups = p3.json()["plan"]["upgrades"]
    got = {(u["deployment_id"], u["ecosystem"], u["package"]): u["version"] for u in ups}
    assert got == {
        ("d1", "wren", "api"): "2.0.0",
        ("d1", "wren", "worker"): "2.0.0",
        ("d1", "wren", "libz"): "1.1.0",
    }


def test_bidirectional_rule3_broken_edges_yanks_freezes_and_chains(client: ExposureClient, reset_state: dict) -> None:
    """Verify Rule 3 bidirectional checks, transitive chains, pre-existing broken edges, yanks, and freezes."""
    rels = [
        # Transitive chain on d1: top -> mid -> leaf
        ("plain", "leaf", "1.0.0", []),
        ("plain", "leaf", "2.0.0", []),
        ("plain", "mid", "1.0.0", [{"package": "leaf", "range": {"introduced": "1.0.0", "fixed": "2.0.0"}}]),
        ("plain", "mid", "2.0.0", [{"package": "leaf", "range": {"introduced": "2.0.0", "fixed": None}}]),
        ("plain", "top", "1.0.0", [{"package": "mid", "range": {"introduced": "1.0.0", "fixed": "2.0.0"}}]),
        ("plain", "top", "2.0.0", [{"package": "mid", "range": {"introduced": "2.0.0", "fixed": None}}]),
        # Package whose newer release requires an uninstalled package -> cannot upgrade!
        ("plain", "missing-req-app", "1.0.0", []),
        ("plain", "missing-req-app", "2.0.0", [{"package": "ghost-lib", "range": {"introduced": None, "fixed": None}}]),
        # Pre-existing broken edge between untouched packages (broken-a -> broken-b)
        ("plain", "broken-b", "2.0.0", []),
        ("plain", "broken-a", "1.0.0", [{"package": "broken-b", "range": {"introduced": "1.0.0", "fixed": "2.0.0"}}]),
        # Unrelated exposed package on same deployment -> MUST still be upgradable!
        ("plain", "ok-pkg", "1.0.0", []),
        ("plain", "ok-pkg", "2.0.0", []),
    ]
    for eco, pkg, ver, reqs in rels:
        assert client.request("POST", "/releases", token="tok-feed", json_body={
            "ecosystem": eco, "package": pkg, "version": ver, "day": 0, "requires": reqs,
        }).status == 201

    for aid, pkg, sev in [("A-LEAF", "leaf", 90), ("A-MISS", "missing-req-app", 80), ("A-OK", "ok-pkg", 70)]:
        assert client.request("POST", "/advisories", token="tok-feed", json_body={
            "advisory_id": aid, "package": pkg,
            "ranges": [{"introduced": "1.0.0", "fixed": "2.0.0"}],
            "severity": sev, "likelihood": 100, "day": 0,
        }).status == 201

    # d1 (windows [0,3]) runs chain + missing-req-app + broken-a/b + ok-pkg
    assert client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
        "day": 0,
        "packages": [
            {"package": "leaf", "version": "1.0.0"},
            {"package": "mid", "version": "1.0.0"},
            {"package": "top", "version": "1.0.0"},
            {"package": "missing-req-app", "version": "1.0.0"},
            {"package": "broken-a", "version": "1.0.0"},
            {"package": "broken-b", "version": "2.0.0"},
            {"package": "ok-pkg", "version": "1.0.0"},
        ],
    }).status == 200

    # Day 0 with slots=2: chain needs 3 slots, missing-req-app impossible -> only ok-pkg (1 slot)!
    p0 = client.request("POST", "/plans", token="tok-ops", json_body={"day": 0, "slots": 2})
    assert p0.status == 201
    assert p0.json()["plan"]["upgrades"] == [
        {"deployment_id": "d1", "ecosystem": "plain", "package": "ok-pkg", "version": "2.0.0"},
    ]

    # Yank top 2.0.0 on day 1 -> now chain cannot co-upgrade on day 3!
    assert client.request("POST", "/yanks", token="tok-feed", json_body={
        "package": "top", "version": "2.0.0", "day": 1,
    }).status == 200
    p3 = client.request("POST", "/plans", token="tok-ops", json_body={"day": 3, "slots": 5})
    assert p3.status == 201
    assert p3.json()["plan"]["upgrades"] == [
        {"deployment_id": "d1", "ecosystem": "plain", "package": "ok-pkg", "version": "2.0.0"},
    ]

    # Release top 2.1.0 (un-yanked, requires mid >= 2.0.0) on day 4, freeze d1 on day 7, then check day 7 vs day 10
    assert client.request("POST", "/releases", token="tok-feed", json_body={
        "package": "top", "version": "2.1.0", "day": 4,
        "requires": [{"package": "mid", "range": {"introduced": "2.0.0", "fixed": None}}],
    }).status == 201
    assert client.request("POST", "/freezes", token="tok-ops", json_body={
        "deployment_id": "d1", "from": 7, "until": 7, "day": 4,
    }).status == 201

    p7 = client.request("POST", "/plans", token="tok-ops", json_body={"day": 7, "slots": 5})
    assert p7.status == 201 and p7.json()["plan"]["upgrades"] == []

    p10 = client.request("POST", "/plans", token="tok-ops", json_body={"day": 10, "slots": 5})
    assert p10.status == 201
    got10 = {u["package"]: u["version"] for u in p10.json()["plan"]["upgrades"]}
    assert got10 == {"leaf": "2.0.0", "mid": "2.0.0", "top": "2.1.0", "ok-pkg": "2.0.0"}


def test_co_upgrade_slot_sharing_and_exhaustive_rule3_rule4_verifier(client: ExposureClient) -> None:
    """Verify slot-sharing + co-upgrades across deployments and exhaustive Rule 3 & Rule 4 audit."""
    topo = {
        "teams": [{"team_id": "t1", "token": "tok-t1"}],
        "deployments": [
            {"deployment_id": "d1", "team_id": "t1", "criticality": 5, "windows": [0]},
            {"deployment_id": "d2", "team_id": "t1", "criticality": 4, "windows": [0]},
            {"deployment_id": "d3", "team_id": "t1", "criticality": 3, "windows": [0]},
        ],
        "feed_token": "tok-feed",
        "scanner_token": "tok-scanner",
        "ops_token": "tok-ops",
    }
    assert client.request("POST", "/_test/reset", json_body=topo, timeout=10.0).status == 204

    # Both d1 and d2 run heron libz 1.0 (exposed); d1 has api 1.0, d2 has worker 1.0.
    # Upgrading heron libz->2.0 shares 1 slot across d1 and d2, so d1+d2 co-upgrades fit in 3 slots total!
    # d3 runs crane solo 1.0 (exposed).
    rel_specs = [
        ("heron", "libz", "1.0", []),
        ("heron", "libz", "2.0", []),
        ("heron", "api", "1.0", [{"package": "libz", "range": {"introduced": None, "fixed": "2.0"}}]),
        ("heron", "api", "2.0", [{"package": "libz", "range": {"introduced": "2.0", "fixed": None}}]),
        ("heron", "worker", "1.0", [{"package": "libz", "range": {"introduced": None, "fixed": "2.0"}}]),
        ("heron", "worker", "2.0", [{"package": "libz", "range": {"introduced": "2.0", "fixed": None}}]),
        ("crane", "solo", "1.0", []),
        ("crane", "solo", "2.0", []),
    ]
    releases_map: dict[tuple[str, str], list[dict]] = {}
    for eco, pkg, ver, reqs in rel_specs:
        r = client.request("POST", "/releases", token="tok-feed", json_body={
            "ecosystem": eco, "package": pkg, "version": ver, "day": 0, "requires": reqs,
        })
        assert r.status == 201
        releases_map.setdefault((eco, pkg), []).append(r.json()["release"])

    advisories_map: dict[str, dict] = {}
    for aid, eco, pkg, sev in [
        ("A-H", "heron", "libz", 90),
        ("A-C", "crane", "solo", 60),
    ]:
        a = client.request("POST", "/advisories", token="tok-feed", json_body={
            "advisory_id": aid, "ecosystem": eco, "package": pkg,
            "ranges": [{"introduced": "1.0", "fixed": "2.0"}],
            "severity": sev, "likelihood": 200, "day": 0,
        })
        assert a.status == 201
        advisories_map[aid] = a.json()["advisory"]

    scans = {
        "d1": [{"ecosystem": "heron", "package": "libz", "version": "1.0"}, {"ecosystem": "heron", "package": "api", "version": "1.0"}],
        "d2": [{"ecosystem": "heron", "package": "libz", "version": "1.0"}, {"ecosystem": "heron", "package": "worker", "version": "1.0"}],
        "d3": [{"ecosystem": "crane", "package": "solo", "version": "1.0"}],
    }
    for did, pkgs in scans.items():
        assert client.request("POST", f"/deployments/{did}/scans", token="tok-scanner", json_body={"day": 0, "packages": pkgs}).status == 200

    deps_map = {
        did: client.request("GET", f"/deployments/{did}", token="tok-ops").json()["deployment"]
        for did in ["d1", "d2", "d3"]
    }
    open_exps = client.request("GET", "/exposures", token="tok-ops").json()["exposures"]

    # Day 0 with slots=3: must verify Rule 3 & Rule 4 (and check latency << 1s)
    t0 = time.monotonic()
    p0 = client.request("POST", "/plans", token="tok-ops", json_body={"day": 0, "slots": 3})
    assert p0.status == 201
    assert (time.monotonic() - t0) <= 1.0
    verify_stage3_plan_rules(
        day=0, slots=3, plan_upgrades=p0.json()["plan"]["upgrades"],
        deployments=deps_map, releases=releases_map, yanked=set(),
        frozen_deps=set(), open_exposures=open_exps, advisories=advisories_map,
    )

    # Day 7 with slots=4: ALL 5 upgrades (d1 api+libz, d2 worker+libz, d3 solo) fit in 4 slots via shared heron libz 2.0!
    p7 = client.request("POST", "/plans", token="tok-ops", json_body={"day": 7, "slots": 4})
    assert p7.status == 201
    ups7 = p7.json()["plan"]["upgrades"]
    verify_stage3_plan_rules(
        day=7, slots=4, plan_upgrades=ups7,
        deployments=deps_map, releases=releases_map, yanked=set(),
        frozen_deps=set(), open_exposures=open_exps, advisories=advisories_map,
    )
    assert len(ups7) == 5 and count_slots(ups7) == 4
