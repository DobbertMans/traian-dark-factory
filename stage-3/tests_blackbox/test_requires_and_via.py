"""Black-box tests for Stage 3 release 'requires' and exposure 'via' reachability."""
from __future__ import annotations

from conftest import ExposureClient, assert_error


def test_release_requires_schema_validation_and_precedence(
    client: ExposureClient, reset_state: dict,
) -> None:
    # Omitted requires -> [] ; explicit requires: [] -> []
    r1 = client.request("POST", "/releases", token="tok-feed", json_body={
        "ecosystem": "wren", "package": "libz", "version": "1.0.0", "day": 1,
    })
    assert r1.status == 201
    assert r1.json() == {"release": {"ecosystem": "wren", "package": "libz", "version": "1.0.0", "day": 1, "requires": []}}

    r2 = client.request("POST", "/releases", token="tok-feed", json_body={
        "ecosystem": "wren", "package": "libz", "version": "1.2.0", "day": 1, "requires": [],
    })
    assert r2.status == 201
    assert r2.json()["release"]["requires"] == []

    # Target package need not have any release yet; original range strings preserved; up to 10 items allowed
    ten_reqs = [
        {"package": f"dep-{i:02d}", "range": {"introduced": "1.0.0+b1", "fixed": "2.0.0-rc1"}}
        for i in range(10)
    ]
    r_ten = client.request("POST", "/releases", token="tok-feed", json_body={
        "ecosystem": "wren", "package": "app", "version": "1.0.0", "day": 2, "requires": ten_reqs,
    })
    assert r_ten.status == 201
    assert r_ten.json()["release"]["requires"] == ten_reqs

    # Unbounded null range bounds allowed
    r_nulls = client.request("POST", "/releases", token="tok-feed", json_body={
        "ecosystem": "heron", "package": "app", "version": "1.0", "day": 2,
        "requires": [{"package": "unreleased-dep", "range": {"introduced": None, "fixed": None}}],
    })
    assert r_nulls.status == 201
    assert r_nulls.json()["release"]["requires"] == [
        {"package": "unreleased-dep", "range": {"introduced": None, "fixed": None}},
    ]

    # Validation failures -> 422 validation_failed
    eleven_reqs = [
        {"package": f"dep-{i:02d}", "range": {"introduced": None, "fixed": None}}
        for i in range(11)
    ]
    bad_requires_payloads = [
        # Non-list requires
        {"ecosystem": "wren", "package": "bad1", "version": "1.0.0", "day": 3, "requires": None},
        {"ecosystem": "wren", "package": "bad1", "version": "1.0.0", "day": 3, "requires": {}},
        {"ecosystem": "wren", "package": "bad1", "version": "1.0.0", "day": 3, "requires": "libz"},
        {"ecosystem": "wren", "package": "bad1", "version": "1.0.0", "day": 3, "requires": True},
        # > 10 items
        {"ecosystem": "wren", "package": "bad1", "version": "1.0.0", "day": 3, "requires": eleven_reqs},
        # Missing or extra item keys (including 'ecosystem')
        {"ecosystem": "wren", "package": "bad1", "version": "1.0.0", "day": 3, "requires": [{"package": "libz"}]},
        {"ecosystem": "wren", "package": "bad1", "version": "1.0.0", "day": 3, "requires": [
            {"package": "libz", "range": {"introduced": None, "fixed": None}, "ecosystem": "wren"},
        ]},
        {"ecosystem": "wren", "package": "bad1", "version": "1.0.0", "day": 3, "requires": [
            {"package": "libz", "range": {"introduced": None, "fixed": None, "extra": 1}},
        ]},
        # Invalid package name in requires
        {"ecosystem": "wren", "package": "bad1", "version": "1.0.0", "day": 3, "requires": [
            {"package": "BadPkg", "range": {"introduced": None, "fixed": None}},
        ]},
        # Self-requirement
        {"ecosystem": "wren", "package": "selfpkg", "version": "1.0.0", "day": 3, "requires": [
            {"package": "selfpkg", "range": {"introduced": "0.1.0", "fixed": "2.0.0"}},
        ]},
        # Duplicate package in same release requires
        {"ecosystem": "wren", "package": "duppkg", "version": "1.0.0", "day": 3, "requires": [
            {"package": "libz", "range": {"introduced": "1.0.0", "fixed": "2.0.0"}},
            {"package": "libz", "range": {"introduced": "2.0.0", "fixed": "3.0.0"}},
        ]},
        # Version syntax wrong for release's ecosystem (wren pre-release in plain; heron epoch '!' in crane)
        {"ecosystem": "plain", "package": "badp", "version": "1.0.0", "day": 3, "requires": [
            {"package": "libz", "range": {"introduced": "1.0.0-rc1", "fixed": "2.0.0"}},
        ]},
        {"ecosystem": "crane", "package": "badc", "version": "1.0", "day": 3, "requires": [
            {"package": "libz", "range": {"introduced": "1!1.0", "fixed": "2.0"}},
        ]},
        # > 64 chars version in requires range
        {"ecosystem": "wren", "package": "badlen", "version": "1.0.0", "day": 3, "requires": [
            {"package": "libz", "range": {"introduced": "1.0.0+" + ("a" * 59), "fixed": None}},
        ]},
        # Inverted or equivalent range bounds (introduced >= fixed)
        {"ecosystem": "heron", "package": "badeq", "version": "1.0", "day": 3, "requires": [
            {"package": "libz", "range": {"introduced": "2.0", "fixed": "2.0.0"}},
        ]},
        {"ecosystem": "wren", "package": "badeq", "version": "1.0.0", "day": 3, "requires": [
            {"package": "libz", "range": {"introduced": "1.0.0+a", "fixed": "1.0.0+b"}},
        ]},
        {"ecosystem": "crane", "package": "badinv", "version": "1.0", "day": 3, "requires": [
            {"package": "libz", "range": {"introduced": "1.0", "fixed": "1.0~rc1"}},
        ]},
    ]
    for body in bad_requires_payloads:
        assert_error(
            client.request("POST", "/releases", token="tok-feed", json_body=body),
            422, "validation_failed",
        )

    # Precedence: 422 on invalid requires beats 409 stale_time (day=0 < 2) and 409 already_released,
    # and step-4 422 does NOT record the Idempotency-Key.
    assert_error(
        client.request("POST", "/releases", token="tok-feed", idempotency_key="req-step4", json_body={
            "ecosystem": "wren", "package": "libz", "version": "1.0.0", "day": 0,
            "requires": [{"package": "libz", "range": {"introduced": None, "fixed": None}}],
        }),
        422, "validation_failed",
    )
    assert client.request("POST", "/releases", token="tok-feed", idempotency_key="req-step4", json_body={
        "ecosystem": "wren", "package": "libz", "version": "2.0.0", "day": 2,
    }).status == 201


def test_via_reachability_top_level_diamonds_cycles_equivalence_and_ecosystems(
    client: ExposureClient, reset_state: dict,
) -> None:
    """Verify top-level reachability 'via' on GET /exposures across DAGs, cycles, unmet ranges, and ecosystems."""
    # Graph in wren:
    #   api (top) -> mid -> libz
    #   worker (top) -> mid -> libz, worker -> libz
    #   solo (top)
    #   cyc-a <-> cyc-b (pure cycle, no incoming top-level)
    #   root (top) -> c1 <-> c2 (cycle fed by root)
    #   broken-caller (top) -> miss -> unreached-via-miss (miss not scanned -> broken edge)
    #   unmet-caller (top) -> unmet-lib [1.0.0, 2.0.0) (scanned at 3.0.0 -> still required!)
    rels = [
        ("wren", "libz", "1.0.0", []),
        ("wren", "mid", "1.0.0", [{"package": "libz", "range": {"introduced": "1.0.0", "fixed": "2.0.0"}}]),
        ("wren", "api", "1.0.0", [{"package": "mid", "range": {"introduced": "1.0.0", "fixed": None}}]),
        ("wren", "worker", "1.0.0", [
            {"package": "mid", "range": {"introduced": "1.0.0", "fixed": None}},
            {"package": "libz", "range": {"introduced": "1.0.0", "fixed": None}},
        ]),
        ("wren", "solo", "1.0.0", []),
        ("wren", "cyc-a", "1.0.0", [{"package": "cyc-b", "range": {"introduced": None, "fixed": None}}]),
        ("wren", "cyc-b", "1.0.0", [{"package": "cyc-a", "range": {"introduced": None, "fixed": None}}]),
        ("wren", "c1", "1.0.0", [{"package": "c2", "range": {"introduced": None, "fixed": None}}]),
        ("wren", "c2", "1.0.0", [{"package": "c1", "range": {"introduced": None, "fixed": None}}]),
        ("wren", "root", "1.0.0", [{"package": "c1", "range": {"introduced": None, "fixed": None}}]),
        ("wren", "broken-caller", "1.0.0", [{"package": "miss", "range": {"introduced": None, "fixed": None}}]),
        ("wren", "miss", "1.0.0", [{"package": "leaf-after-miss", "range": {"introduced": None, "fixed": None}}]),
        ("wren", "leaf-after-miss", "1.0.0", []),
        ("wren", "unmet-lib", "3.0.0", []),
        ("wren", "unmet-caller", "1.0.0", [{"package": "unmet-lib", "range": {"introduced": "1.0.0", "fixed": "2.0.0"}}]),
        # heron: equivalence test + cross-ecosystem isolation with package name 'libz'
        ("heron", "h-app", "2.0", [{"package": "libz", "range": {"introduced": "1.0", "fixed": None}}]),
        ("heron", "libz", "1.0", []),
        ("crane", "libz", "1.0", []),
    ]
    for eco, pkg, ver, reqs in rels:
        assert client.request("POST", "/releases", token="tok-feed", json_body={
            "ecosystem": eco, "package": pkg, "version": ver, "day": 0, "requires": reqs,
        }).status == 201

    # Advisories on packages we want to inspect 'via' for
    adv_targets = [
        ("A-LIBZ", "wren", "libz"),
        ("A-MID", "wren", "mid"),
        ("A-SOLO", "wren", "solo"),
        ("A-CYCA", "wren", "cyc-a"),
        ("A-CYCB", "wren", "cyc-b"),
        ("A-C2", "wren", "c2"),
        ("A-LEAF", "wren", "leaf-after-miss"),
        ("A-UNMET", "wren", "unmet-lib"),
        ("A-HLIBZ", "heron", "libz"),
        ("A-CLIBZ", "crane", "libz"),
    ]
    for aid, eco, pkg in adv_targets:
        assert client.request("POST", "/advisories", token="tok-feed", json_body={
            "advisory_id": aid, "ecosystem": eco, "package": pkg,
            "ranges": [{"introduced": None, "fixed": None}],
            "severity": 50, "likelihood": 100, "day": 0,
        }).status == 201

    # Scan d1 with everything except 'miss'; scan h-app with equivalent spelling '0!2.0.0'
    scan_pkgs = [
        {"ecosystem": "wren", "package": "libz", "version": "1.0.0"},
        {"ecosystem": "wren", "package": "mid", "version": "1.0.0"},
        {"ecosystem": "wren", "package": "api", "version": "1.0.0"},
        {"ecosystem": "wren", "package": "worker", "version": "1.0.0"},
        {"ecosystem": "wren", "package": "solo", "version": "1.0.0"},
        {"ecosystem": "wren", "package": "cyc-a", "version": "1.0.0"},
        {"ecosystem": "wren", "package": "cyc-b", "version": "1.0.0"},
        {"ecosystem": "wren", "package": "c1", "version": "1.0.0"},
        {"ecosystem": "wren", "package": "c2", "version": "1.0.0"},
        {"ecosystem": "wren", "package": "root", "version": "1.0.0"},
        {"ecosystem": "wren", "package": "broken-caller", "version": "1.0.0"},
        {"ecosystem": "wren", "package": "leaf-after-miss", "version": "1.0.0"},
        {"ecosystem": "wren", "package": "unmet-lib", "version": "3.0.0"},
        {"ecosystem": "wren", "package": "unmet-caller", "version": "1.0.0"},
        {"ecosystem": "heron", "package": "h-app", "version": "0!2.0.0"},
        {"ecosystem": "heron", "package": "libz", "version": "1.0"},
        {"ecosystem": "crane", "package": "libz", "version": "1.0"},
    ]
    assert client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
        "day": 1, "packages": scan_pkgs,
    }).status == 200

    exps = {e["advisory_id"]: e for e in client.request("GET", "/exposures", token="tok-t1", query={"deployment_id": "d1"}).json()["exposures"]}
    assert exps["A-LIBZ"]["via"] == ["api", "worker"]      # deduplicated & sorted
    assert exps["A-MID"]["via"] == ["api", "worker"]
    assert exps["A-SOLO"]["via"] == ["solo"]               # self when top-level
    assert exps["A-CYCA"]["via"] == []                     # pure cycle -> empty
    assert exps["A-CYCB"]["via"] == []
    assert exps["A-C2"]["via"] == ["root"]                 # cycle reachable from root
    assert exps["A-LEAF"]["via"] == ["leaf-after-miss"]    # missing 'miss' breaks edge from broken-caller
    assert exps["A-UNMET"]["via"] == ["unmet-caller"]      # unmet range still makes edge for 'requires' / 'via'
    assert exps["A-HLIBZ"]["via"] == ["h-app"]             # equivalent heron release 2.0 == 0!2.0.0
    assert exps["A-CLIBZ"]["via"] == ["libz"]              # crane libz unaffected by wren/heron

    # Dynamic update: on day 2, remove 'api' and 'worker', keep 'mid' and 'libz' -> now 'mid' is top-level!
    # Also note A-LIBZ stays open (same opened_day=1, fix_by=91) while its 'via' dynamically updates!
    assert client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
        "day": 2,
        "packages": [
            {"ecosystem": "wren", "package": "libz", "version": "1.0.0"},
            {"ecosystem": "wren", "package": "mid", "version": "1.0.0"},
        ],
    }).status == 200
    exps2 = {e["advisory_id"]: e for e in client.request("GET", "/exposures", token="tok-t1").json()["exposures"]}
    assert set(exps2.keys()) == {"A-LIBZ", "A-MID"}
    assert exps2["A-LIBZ"]["opened_day"] == 1
    assert exps2["A-LIBZ"]["fix_by"] == 91
    assert exps2["A-LIBZ"]["via"] == ["mid"]
    assert exps2["A-MID"]["via"] == ["mid"]
