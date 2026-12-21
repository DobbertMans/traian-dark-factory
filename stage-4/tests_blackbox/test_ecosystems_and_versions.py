"""Black-box tests for Stage 2 ecosystems, version grammars, equivalence, text preservation, and exposures filtering."""
from __future__ import annotations

import pytest

from conftest import ExposureClient, assert_error


def test_ecosystem_defaulting_validation_isolation_and_package_ordering(
    client: ExposureClient, reset_state: dict,
) -> None:
    # Invalid ecosystems rejected with 422 on releases, advisories, scans, yanks, and GET /exposures
    for bad_eco in ["", None, "PLAIN", "pip", "npm", 123, True, []]:
        assert_error(
            client.request("POST", "/releases", token="tok-feed", json_body={
                "ecosystem": bad_eco, "package": "libz", "version": "1.0.0", "day": 0,
            }),
            422, "validation_failed",
        )
        assert_error(
            client.request("POST", "/advisories", token="tok-feed", json_body={
                "advisory_id": "A-BAD", "ecosystem": bad_eco, "package": "libz",
                "ranges": [{"introduced": None, "fixed": None}],
                "severity": 50, "likelihood": 100, "day": 0,
            }),
            422, "validation_failed",
        )
        assert_error(
            client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
                "day": 0, "packages": [{"ecosystem": bad_eco, "package": "libz", "version": "1.0.0"}],
            }),
            422, "validation_failed",
        )
        assert_error(
            client.request("POST", "/yanks", token="tok-feed", json_body={
                "ecosystem": bad_eco, "package": "libz", "version": "1.0.0", "day": 0,
            }),
            422, "validation_failed",
        )

    for bad_q in ["", "PLAIN", "pip", "unknown"]:
        assert_error(
            client.request("GET", "/exposures", token="tok-ops", query={"ecosystem": bad_q}),
            422, "validation_failed",
        )

    # Release the same package name 'libz' across all 4 ecosystems (omitting ecosystem defaults to 'plain')
    r_plain = client.request("POST", "/releases", token="tok-feed", json_body={"package": "libz", "version": "1.0.0", "day": 1})
    assert r_plain.status == 201
    assert r_plain.json() == {"release": {"ecosystem": "plain", "package": "libz", "version": "1.0.0", "day": 1, "requires": []}}

    for eco, ver in [("wren", "1.0.0-rc.1"), ("heron", "2.0"), ("crane", "1.2-1")]:
        r = client.request("POST", "/releases", token="tok-feed", json_body={
            "ecosystem": eco, "package": "libz", "version": ver, "day": 1,
        })
        assert r.status == 201
        assert r.json() == {"release": {"ecosystem": eco, "package": "libz", "version": ver, "day": 1, "requires": []}}

    # Also release crane 'liba' to check (ecosystem, package) sorting
    assert client.request("POST", "/releases", token="tok-feed", json_body={
        "ecosystem": "crane", "package": "liba", "version": "1.0", "day": 1,
    }).status == 201

    # Advisory in heron does NOT affect wren/crane/plain libz
    a_heron = client.request("POST", "/advisories", token="tok-feed", json_body={
        "advisory_id": "ADV-H", "ecosystem": "heron", "package": "libz",
        "ranges": [{"introduced": "1.0", "fixed": "3.0"}],
        "severity": 80, "likelihood": 200, "day": 1,
    })
    assert a_heron.status == 201
    assert a_heron.json()["advisory"]["ecosystem"] == "heron"
    assert client.request("GET", "/advisories/ADV-H", token="tok-ops").json()["advisory"]["ecosystem"] == "heron"

    # Advisory omitting ecosystem defaults to plain
    a_plain = client.request("POST", "/advisories", token="tok-feed", json_body={
        "advisory_id": "ADV-P", "package": "libz",
        "ranges": [{"introduced": "1.0.0", "fixed": "2.0.0"}],
        "severity": 60, "likelihood": 100, "day": 1,
    })
    assert a_plain.status == 201
    assert a_plain.json()["advisory"]["ecosystem"] == "plain"

    # Duplicate (ecosystem, package) in scan -> 422
    assert_error(
        client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
            "day": 2,
            "packages": [
                {"package": "libz", "version": "1.0.0"},
                {"ecosystem": "plain", "package": "libz", "version": "1.0.0"},
            ],
        }),
        422, "validation_failed",
    )

    # Same package name in 4 ecosystems in a single scan is valid and sorted by (ecosystem, package):
    # crane liba < crane libz < heron libz < plain libz < wren libz
    sc = client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
        "day": 2,
        "packages": [
            {"ecosystem": "wren", "package": "libz", "version": "1.0.0-rc.1"},
            {"package": "libz", "version": "1.0.0"},
            {"ecosystem": "crane", "package": "libz", "version": "1.2-1"},
            {"ecosystem": "heron", "package": "libz", "version": "2.0"},
            {"ecosystem": "crane", "package": "liba", "version": "1.0"},
        ],
    })
    assert sc.status == 200
    assert sc.json()["deployment"]["packages"] == [
        {"ecosystem": "crane", "package": "liba", "version": "1.0"},
        {"ecosystem": "crane", "package": "libz", "version": "1.2-1"},
        {"ecosystem": "heron", "package": "libz", "version": "2.0"},
        {"ecosystem": "plain", "package": "libz", "version": "1.0.0"},
        {"ecosystem": "wren", "package": "libz", "version": "1.0.0-rc.1"},
    ]

    # GET /exposures?ecosystem=... filtering combined with deployment_id, limit, after, and team scoping
    all_exps = client.request("GET", "/exposures", token="tok-ops").json()["exposures"]
    assert [(e["advisory_id"], e["ecosystem"]) for e in all_exps] == [("ADV-H", "heron"), ("ADV-P", "plain")]
    heron_exps = client.request("GET", "/exposures", token="tok-ops", query={"ecosystem": "heron"}).json()
    assert [e["advisory_id"] for e in heron_exps["exposures"]] == ["ADV-H"]
    assert heron_exps["has_more"] is False
    wren_exps = client.request("GET", "/exposures", token="tok-ops", query={"ecosystem": "wren"}).json()
    assert wren_exps == {"exposures": [], "has_more": False}

    # Combined filters: team token + deployment_id + ecosystem + limit + after
    assert client.request("POST", "/advisories", token="tok-feed", json_body={
        "advisory_id": "ADV-H2", "ecosystem": "heron", "package": "libz",
        "ranges": [{"introduced": "1.0", "fixed": "3.0"}],
        "severity": 50, "likelihood": 100, "day": 2,
    }).status == 201
    assert client.request("POST", "/deployments/d3/scans", token="tok-scanner", json_body={
        "day": 2, "packages": [{"ecosystem": "heron", "package": "libz", "version": "2.0"}],
    }).status == 200
    p1 = client.request("GET", "/exposures", token="tok-t1", query={
        "deployment_id": "d1", "ecosystem": "heron", "limit": 1,
    })
    assert p1.status == 200
    assert [e["advisory_id"] for e in p1.json()["exposures"]] == ["ADV-H"]
    assert p1.json()["has_more"] is True
    p2 = client.request("GET", "/exposures", token="tok-t1", query={
        "deployment_id": "d1", "ecosystem": "heron", "limit": 1, "after": "d1/ADV-H",
    })
    assert p2.status == 200
    assert [e["advisory_id"] for e in p2.json()["exposures"]] == ["ADV-H2"]
    assert p2.json()["has_more"] is False
    assert_error(
        client.request("GET", "/exposures", token="tok-t1", query={"deployment_id": "d3", "ecosystem": "heron"}),
        404, "not_found",
    )


@pytest.mark.parametrize(
    "ecosystem,ordered_versions",
    [
        (
            "plain",
            ["0.0.0", "0.0.1", "0.9.9", "1.0.0", "1.9.0", "1.10.0", "999999999.0.1"],
        ),
        (
            "wren",
            [
                "0.9.0",
                "1.0.0-0a",
                "1.0.0-A",
                "1.0.0-a",
                "1.0.0-alpha",
                "1.0.0-alpha.1",
                "1.0.0-1",
                "1.0.0-2",
                "1.0.0-10",
                "1.0.0",
                "1.0.1+build.1",
            ],
        ),
        (
            "heron",
            [
                "0.1",
                "2.0.dev0",
                "2.0.dev1",
                "2.0a0",
                "2.0a2",
                "2.0a10",
                "2.0b1",
                "2.0rc1",
                "2.0",
                "2.0.post0",
                "2.0.post1",
                "2.0.1",
                "1!0.0",
                "1!0.1.dev0",
            ],
        ),
        (
            "crane",
            [
                "0~a",
                "1.0~~",
                "1.0~",
                "1.0~rc1",
                "1.0",
                "1.0-1",
                "1.0-2",
                "1.0A",
                "1.0a",
                "1.0.1",
                "1.0+dfsg",
                "1.2",
                "1.10",
                "1:0.1",
            ],
        ),
    ],
)
def test_ecosystem_version_ordering_via_advisory_ranges_and_scans(
    client: ExposureClient, reset_state: dict, ecosystem: str, ordered_versions: list[str],
) -> None:
    """Verify strict total ordering across adjacent versions using advisory range validation and matching."""
    pkg = f"ord-{ecosystem}"
    for v in ordered_versions:
        r = client.request("POST", "/releases", token="tok-feed", json_body={
            "ecosystem": ecosystem, "package": pkg, "version": v, "day": 0,
        })
        assert r.status == 201, f"Failed releasing {ecosystem} {v}: {r.text}"

    # Every adjacent pair (lo, hi) must satisfy lo < hi (valid range, while reversed (hi, lo) -> 422)
    for idx in range(len(ordered_versions) - 1):
        lo, hi = ordered_versions[idx], ordered_versions[idx + 1]
        assert_error(
            client.request("POST", "/advisories", token="tok-feed", json_body={
                "advisory_id": f"BAD-{ecosystem}-{idx}", "ecosystem": ecosystem, "package": pkg,
                "ranges": [{"introduced": hi, "fixed": lo}],
                "severity": 50, "likelihood": 100, "day": 0,
            }),
            422, "validation_failed",
        )
        ok = client.request("POST", "/advisories", token="tok-feed", json_body={
            "advisory_id": f"OK-{ecosystem}-{idx}", "ecosystem": ecosystem, "package": pkg,
            "ranges": [{"introduced": lo, "fixed": hi}],
            "severity": 50, "likelihood": 100, "day": 0,
        })
        assert ok.status == 201, f"Expected {lo} < {hi} in {ecosystem}: {ok.text}"

    # Scanning version[k] must expose ONLY OK-{ecosystem}-{k} (since v[k] >= v[k] and v[k] < v[k+1])
    for idx, ver in enumerate(ordered_versions):
        assert client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
            "day": idx + 1, "packages": [{"ecosystem": ecosystem, "package": pkg, "version": ver}],
        }).status == 200
        exps = client.request("GET", "/exposures", token="tok-ops", query={"deployment_id": "d1"}).json()["exposures"]
        expected = [f"OK-{ecosystem}-{idx}"] if idx < len(ordered_versions) - 1 else []
        assert [e["advisory_id"] for e in exps] == expected, f"{ecosystem} {ver} matched {exps}"


def test_version_syntax_rejections_and_64_char_limit(client: ExposureClient, reset_state: dict) -> None:
    # Exact 64-char valid versions vs 65-char invalid versions
    wren_64 = "1.0.0+" + ("a" * 58)
    wren_65 = "1.0.0+" + ("a" * 59)
    assert len(wren_64) == 64 and len(wren_65) == 65
    assert client.request("POST", "/releases", token="tok-feed", json_body={"ecosystem": "wren", "package": "p1", "version": wren_64, "day": 0}).status == 201
    assert_error(
        client.request("POST", "/releases", token="tok-feed", json_body={"ecosystem": "wren", "package": "p1", "version": wren_65, "day": 0}),
        422, "validation_failed",
    )

    crane_64 = "1." + ("a" * 62)
    crane_65 = "1." + ("a" * 63)
    assert len(crane_64) == 64 and len(crane_65) == 65
    assert client.request("POST", "/releases", token="tok-feed", json_body={"ecosystem": "crane", "package": "p2", "version": crane_64, "day": 0}).status == 201
    assert_error(
        client.request("POST", "/releases", token="tok-feed", json_body={"ecosystem": "crane", "package": "p2", "version": crane_65, "day": 0}),
        422, "validation_failed",
    )

    # Valid special cases in wren & crane
    assert client.request("POST", "/releases", token="tok-feed", json_body={"ecosystem": "wren", "package": "p3", "version": "1.0.0-01a+001.9999999999", "day": 0}).status == 201
    assert client.request("POST", "/releases", token="tok-feed", json_body={"ecosystem": "crane", "package": "p4", "version": "1.002-003", "day": 0}).status == 201
    assert client.request("POST", "/releases", token="tok-feed", json_body={"ecosystem": "crane", "package": "p5", "version": "1.123456789", "day": 0}).status == 201

    invalid_by_eco = {
        "plain": ["1.0", "01.0.0", "1.0.0-rc1", "1.0.0+1", "1.0.0.0", "1000000000.0.0", "²"],
        "wren": [
            "1.0", "01.0.0", "1.0.0-", "1.0.0+", "1.0.0-+", "1.0.0-a..b", "1.0.0+a..b",
            "1.0.0-01", "1.0.0-1000000000", "1.0.0-a_b", "1.0.0+a_b", "1.0.0+a+b",
        ],
        "heron": [
            "", "1.2.3.4.5.6", "01!1.0", "1!", "1!a1", "2.0a", "2.0.dev", "2.0.post",
            "2.0RC1", "2.0-rc1", "2.0.a1", "2.0a1.post1", "2.0.post1.dev0", "2.0a01",
            "2.0+1", "01.0", "1000000000.0",
        ],
        "crane": [
            "", "a1.0", "~1.0", "+1.0", ".1.0", "01:1.0", "1:", "1.0-", "1.0-1-2",
            "1:2:3", "1.1234567890", "1.0-1234567890", "1.0_1", "1000000000:1.0",
        ],
    }
    for eco, bad_list in invalid_by_eco.items():
        for bad_ver in bad_list:
            assert_error(
                client.request("POST", "/releases", token="tok-feed", json_body={
                    "ecosystem": eco, "package": "badpkg", "version": bad_ver, "day": 0,
                }),
                422, "validation_failed",
            )


def test_version_equivalence_and_original_text_preservation(client: ExposureClient, reset_state: dict) -> None:
    """Equivalent versions match across releases, ranges, scans, yanks, and plans while keeping original text."""
    # Release canonical-different forms, verify equivalent duplicate -> 409 already_released
    cases = [
        ("wren", "pkg-w", "1.4.0+exp.1", "1.4.0+exp.2", "1.4.0", "2.0.0+b1"),
        ("heron", "pkg-h", "2.0", "2.0.0.0", "0!2.0.0", "2.1"),
        ("crane", "pkg-c", "1.2", "0:1.02-00", "1.2-0", "1.3"),
    ]
    for eco, pkg, rel_v, eq_dup, scan_v, fix_v in cases:
        r1 = client.request("POST", "/releases", token="tok-feed", json_body={
            "ecosystem": eco, "package": pkg, "version": rel_v, "day": 1,
        })
        assert r1.status == 201
        assert r1.json()["release"]["version"] == rel_v

        assert_error(
            client.request("POST", "/releases", token="tok-feed", json_body={
                "ecosystem": eco, "package": pkg, "version": eq_dup, "day": 1,
            }),
            409, "already_released",
        )

        # Equivalent range bounds introduced == fixed must fail 422
        assert_error(
            client.request("POST", "/advisories", token="tok-feed", json_body={
                "advisory_id": f"EQ-BAD-{eco}", "ecosystem": eco, "package": pkg,
                "ranges": [{"introduced": rel_v, "fixed": eq_dup}],
                "severity": 50, "likelihood": 100, "day": 1,
            }),
            422, "validation_failed",
        )

        # Release fix_v and publish advisory with range [rel_v, fix_v)
        assert client.request("POST", "/releases", token="tok-feed", json_body={
            "ecosystem": eco, "package": pkg, "version": fix_v, "day": 1,
        }).status == 201
        assert client.request("POST", "/advisories", token="tok-feed", json_body={
            "advisory_id": f"EQ-OK-{eco}", "ecosystem": eco, "package": pkg,
            "ranges": [{"introduced": eq_dup, "fixed": fix_v}],
            "severity": 70, "likelihood": 200, "day": 1,
        }).status == 201

    # Additional crane equivalence: 1.2a == 1.2a0
    assert client.request("POST", "/releases", token="tok-feed", json_body={
        "ecosystem": "crane", "package": "pkg-c2", "version": "1.2a", "day": 1,
    }).status == 201
    assert_error(
        client.request("POST", "/releases", token="tok-feed", json_body={
            "ecosystem": "crane", "package": "pkg-c2", "version": "1.2a0", "day": 1,
        }),
        409, "already_released",
    )

    # Scan using alternate equivalent text (scan_v) -> accepted and stored as scan_v!
    sc = client.request("POST", "/deployments/d1/scans", token="tok-scanner", json_body={
        "day": 3,
        "packages": [
            {"ecosystem": eco, "package": pkg, "version": scan_v}
            for eco, pkg, _, _, scan_v, _ in cases
        ],
    })
    assert sc.status == 200
    dep_pkgs = {(p["ecosystem"], p["package"]): p["version"] for p in sc.json()["deployment"]["packages"]}
    exps = {(e["ecosystem"], e["package"]): e["version"] for e in client.request("GET", "/exposures", token="tok-ops").json()["exposures"]}
    for eco, pkg, _, _, scan_v, _ in cases:
        assert dep_pkgs[(eco, pkg)] == scan_v
        assert exps[(eco, pkg)] == scan_v

    # Plan on day 3 (d1 in window [0,3]) must upgrade to fix_v (as released), NOT rel_v (equivalent to running scan_v)
    plan = client.request("POST", "/plans", token="tok-ops", json_body={"day": 3, "slots": 5})
    assert plan.status == 201
    ups = {(u["ecosystem"], u["package"]): u["version"] for u in plan.json()["plan"]["upgrades"]}
    assert ups == {
        ("wren", "pkg-w"): "2.0.0+b1",
        ("heron", "pkg-h"): "2.1",
        ("crane", "pkg-c"): "1.3",
    }

    # Yank using equivalent text (eq_dup) -> returns released text (rel_v)!
    for eco, pkg, rel_v, eq_dup, _, _ in cases:
        yk = client.request("POST", "/yanks", token="tok-feed", json_body={
            "ecosystem": eco, "package": pkg, "version": eq_dup, "day": 3,
        })
        assert yk.status == 200
        assert yk.json() == {"yank": {"ecosystem": eco, "package": pkg, "version": rel_v, "day": 3}}
