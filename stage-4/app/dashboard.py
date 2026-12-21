"""Ops dashboard: ``GET /dashboard`` (no token needed; it only ships the page shell).

The page reads the fleet from the service's own ``/summary`` and ``/exposures`` endpoints
with the ops token the user types in, so no fleet data is embedded here. Everything it
loads (``/static/dashboard.css`` and ``/static/dashboard.js``) is served by this service.
"""
from __future__ import annotations

import hashlib
import os

_STATIC = os.path.join(os.path.dirname(__file__), "static")
_ECOSYSTEMS = (("", "All ecosystems"), ("plain", "plain"), ("wren", "wren"),
               ("heron", "heron"), ("crane", "crane"))

_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Exposure dashboard</title>
<link rel="icon" href="data:,">
<link rel="stylesheet" href="/static/dashboard.css?v=%(css)s">
</head>
<body>
<header class="app-header">
  <div class="wrap">
    <h1>Exposure dashboard</h1>
    <p class="muted">Which deployments are exposed to published advisories, and by when each must be fixed.</p>
  </div>
</header>
<main class="wrap">
  <form id="auth" class="panel auth" novalidate>
    <div class="field">
      <label for="token">Ops token</label>
      <input id="token" data-testid="dashboard-token" type="password" autocomplete="off" spellcheck="false" autocapitalize="off">
    </div>
    <div class="actions">
      <button type="submit" class="btn btn-primary" data-testid="dashboard-open">Open</button>
      <button type="button" class="btn" data-testid="dashboard-refresh">Refresh</button>
    </div>
  </form>

  <p id="status" class="status" role="status" aria-live="polite"></p>
  <p id="error" class="alert" role="alert" data-testid="dashboard-error" hidden></p>
  <p id="intro" class="empty">Enter the ops token and open the dashboard to see the fleet summary and the open exposures.</p>

  <div id="fleet" hidden>
    <section aria-labelledby="summary-title">
      <h2 id="summary-title">Fleet summary</h2>
      <dl class="summary">
        <div class="tile tile-risk"><dt>Risk (total weight)</dt><dd data-testid="summary-risk" id="s-risk"></dd></div>
        <div class="tile"><dt>Open exposures</dt><dd data-testid="summary-open-exposures" id="s-open"></dd></div>
        <div class="tile"><dt>Overdue</dt><dd data-testid="summary-overdue" id="s-overdue"></dd></div>
        <div class="tile"><dt>Exploited and open</dt><dd data-testid="summary-exploited-open" id="s-exploited"></dd></div>
        <div class="tile"><dt>Current day</dt><dd data-testid="summary-day" id="s-day"></dd></div>
      </dl>
    </section>

    <section aria-labelledby="exposures-title">
      <div class="section-head">
        <h2 id="exposures-title">Open exposures</h2>
        <div class="field field-inline">
          <label for="ecosystem">Ecosystem</label>
          <select id="ecosystem" data-testid="exposures-ecosystem">
%(options)s
          </select>
        </div>
      </div>
      <p id="note" class="muted note"></p>
      <div class="table" role="table" aria-label="Open exposures, ordered by deployment then advisory">
        <div class="table-head" role="rowgroup">
          <div class="row" role="row">
            <span role="columnheader">Deployment</span>
            <span role="columnheader">Advisory</span>
            <span role="columnheader">Package</span>
            <span role="columnheader">Version</span>
            <span role="columnheader">Brought in by</span>
            <span role="columnheader" class="num">Fix by (day)</span>
            <span role="columnheader" class="num">Accepted until</span>
            <span role="columnheader">State</span>
          </div>
        </div>
        <div id="rows" class="table-body" role="rowgroup" data-testid="exposures"></div>
      </div>
    </section>
  </div>
</main>
<script src="/static/dashboard.js?v=%(js)s"></script>
</body>
</html>
"""


def _digest(name: str) -> str:
    try:
        with open(os.path.join(_STATIC, name), "rb") as fh:
            return hashlib.sha1(fh.read()).hexdigest()[:10]
    except OSError:
        return "0"


def render() -> str:
    options = "\n".join(f'            <option value="{value}">{label}</option>' for value, label in _ECOSYSTEMS)
    return _PAGE % {"options": options, "css": _digest("dashboard.css"), "js": _digest("dashboard.js")}
