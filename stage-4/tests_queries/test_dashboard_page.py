"""GET /dashboard: served unauthenticated, self-contained, and exposing the required test ids."""
import re

REQUIRED = ["dashboard-token", "dashboard-open", "dashboard-refresh", "dashboard-error",
            "summary-day", "summary-open-exposures", "summary-overdue", "summary-exploited-open",
            "summary-risk", "exposures-ecosystem", "exposures"]


def test_dashboard_needs_no_token_and_is_html(api):
    r = api.client.get("/dashboard")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")


def test_dashboard_has_every_required_testid(api):
    html = api.client.get("/dashboard").text
    for testid in REQUIRED:
        assert f'data-testid="{testid}"' in html, testid


def test_dashboard_select_options(api):
    html = api.client.get("/dashboard").text
    select = re.search(r"<select[^>]*>(.*?)</select>", html, re.S).group(1)
    assert re.findall(r'<option value="([^"]*)"', select) == ["", "plain", "wren", "heron", "crane"]


def test_dashboard_fleet_is_hidden_and_error_absent_initially(api):
    html = api.client.get("/dashboard").text
    assert re.search(r'<div id="fleet" hidden>', html)
    assert re.search(r'data-testid="dashboard-error"[^>]*hidden', html)
    for testid in REQUIRED[4:]:
        assert f'data-testid="{testid}"' in html.split('id="fleet"', 1)[1]


def test_dashboard_embeds_no_fleet_data_and_no_external_hosts(world):
    html = world.client.get("/dashboard").text
    assert "A1" not in html and "d10" not in html
    assert not re.findall(r'(?:src|href)="(?:https?:)?//', html)
    for path in re.findall(r'(?:src|href)="(/static/[^"]+)"', html):
        r = world.client.get(path)
        assert r.status_code == 200, path
        assert not re.search(r"https?://", r.text), path  # assets reference no other host
    assert 'rel="icon"' in html  # no /favicon.ico request


def test_dashboard_assets_are_served(api):
    assert api.client.get("/static/dashboard.css").status_code == 200
    js = api.client.get("/static/dashboard.js")
    assert js.status_code == 200 and "javascript" in js.headers["content-type"]
