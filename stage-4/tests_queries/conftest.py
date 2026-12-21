"""Fixtures for the read/query module tests (in-process app, fresh database per test)."""
import itertools
import os
import pathlib
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

TOKENS = {"feed": "F", "scanner": "S", "ops": "O", "t1": "T1", "t2": "T2"}

RESET = {
    "teams": [{"team_id": "t1", "token": "T1"}, {"team_id": "t2", "token": "T2"}],
    "deployments": [
        {"deployment_id": "d1", "team_id": "t1", "criticality": 3, "windows": [0, 3]},
        {"deployment_id": "d10", "team_id": "t1", "criticality": 2, "windows": [1]},
        {"deployment_id": "d2", "team_id": "t2", "criticality": 1, "windows": [1, 6]},
    ],
    "feed_token": "F", "scanner_token": "S", "ops_token": "O",
}


class Api:
    """Thin helper over TestClient: bearer auth and unique idempotency keys."""

    def __init__(self, client):
        self.client = client
        self._keys = itertools.count()

    def get(self, path, who="ops", params=None):
        headers = {"Authorization": f"Bearer {TOKENS.get(who, who)}"} if who else {}
        return self.client.get(path, headers=headers, params=params)

    def post(self, path, who, body):
        headers = {"Authorization": f"Bearer {TOKENS[who]}",
                   "Idempotency-Key": f"k{next(self._keys)}"}
        return self.client.post(path, json=body, headers=headers)

    def ok(self, path, who, body):
        r = self.post(path, who, body)
        assert r.status_code in (200, 201), r.text
        return r.json()

    def release(self, package, version, day=0, ecosystem=None, requires=None):
        body = {"package": package, "version": version, "day": day}
        if ecosystem:
            body["ecosystem"] = ecosystem
        if requires is not None:
            body["requires"] = requires
        return self.ok("/releases", "feed", body)

    def advisory(self, advisory_id, package, ranges, severity, day, likelihood=100, ecosystem=None):
        body = {"advisory_id": advisory_id, "package": package, "ranges": ranges,
                "severity": severity, "likelihood": likelihood, "day": day}
        if ecosystem:
            body["ecosystem"] = ecosystem
        return self.ok("/advisories", "feed", body)

    def exploit(self, advisory_id, day, since=None):
        body = {"day": day} if since is None else {"day": day, "since": since}
        return self.ok(f"/advisories/{advisory_id}/exploited", "feed", body)

    def amend(self, advisory_id, day, **fields):
        return self.ok(f"/advisories/{advisory_id}/amendments", "feed", {"day": day, **fields})

    def withdraw(self, advisory_id, day):
        return self.ok(f"/advisories/{advisory_id}/withdrawal", "feed", {"day": day})

    def accept(self, deployment_id, advisory_id, until, day, who="ops"):
        return self.ok("/acceptances", who, {"deployment_id": deployment_id, "advisory_id": advisory_id,
                                             "until": until, "day": day})

    def change(self, deployment_id, day, **fields):
        return self.ok(f"/deployments/{deployment_id}/changes", "ops", {"day": day, **fields})

    def scan(self, deployment_id, packages, day):
        """packages: (package, version) or (package, version, ecosystem) tuples."""
        entries = []
        for p in packages:
            entry = {"package": p[0], "version": p[1]}
            if len(p) > 2:
                entry["ecosystem"] = p[2]
            entries.append(entry)
        return self.ok(f"/deployments/{deployment_id}/scans", "scanner", {"day": day, "packages": entries})


@pytest.fixture
def api(tmp_path):
    os.environ["DATA_DIR"] = str(tmp_path)
    from app import main
    main.store = None
    with TestClient(main.app) as client:
        assert client.post("/_test/reset", json=RESET).status_code == 204
        yield Api(client)
    if main.store is not None:
        main.store.db.close()
        main.store = None


@pytest.fixture
def world(api):
    """Three deployments, three advisories, six open exposures (max day 3).

    A1 libz [1.0.0, 1.2.0) severity 95 -> fix_by = opened + 7
    A2 libz [any]          severity 80 -> fix_by = opened + 30
    A3 libq [1.0.0, ...)   severity 20 -> fix_by = opened + 180
    """
    api.release("libz", "1.0.0")
    api.release("libz", "1.2.0")
    api.release("libq", "1.0.0")
    api.advisory("A1", "libz", [{"introduced": "1.0.0", "fixed": "1.2.0"}], 95, 1)
    api.advisory("A2", "libz", [{"introduced": None, "fixed": None}], 80, 1)
    api.advisory("A3", "libq", [{"introduced": "1.0.0", "fixed": None}], 20, 1)
    api.scan("d1", [("libz", "1.0.0"), ("libq", "1.0.0")], 2)
    api.scan("d10", [("libz", "1.0.0")], 2)
    api.scan("d2", [("libq", "1.0.0")], 3)
    return api
