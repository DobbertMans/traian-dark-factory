"""Ops dashboard (owned by builder-ui after Stage 2 bootstrap). Bootstrap: minimal page."""

_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Exposure dashboard</title></head>
<body><main>
<label>Ops token <input data-testid="dashboard-token" id="tok" type="password"></label>
<button data-testid="dashboard-open" id="open">Open</button>
<button data-testid="dashboard-refresh" id="refresh">Refresh</button>
<p data-testid="dashboard-error" id="err" role="alert" hidden></p>
<section id="fleet" hidden>
<dl><dt>Day</dt><dd data-testid="summary-day" id="s-day"></dd>
<dt>Open</dt><dd data-testid="summary-open-exposures" id="s-open"></dd>
<dt>Overdue</dt><dd data-testid="summary-overdue" id="s-over"></dd>
<dt>Exploited open</dt><dd data-testid="summary-exploited-open" id="s-expl"></dd>
<dt>Risk</dt><dd data-testid="summary-risk" id="s-risk"></dd></dl>
<label>Ecosystem <select data-testid="exposures-ecosystem" id="eco">
<option value="">all</option><option value="plain">plain</option><option value="wren">wren</option>
<option value="heron">heron</option><option value="crane">crane</option></select></label>
<div data-testid="exposures" id="rows"></div></section></main>
<script>
let token = null;
const $ = id => document.getElementById(id);
function fail(msg) { $('fleet').hidden = true; $('rows').textContent = ''; $('err').textContent = msg; $('err').hidden = false; }
async function load() {
  const h = {Authorization: 'Bearer ' + token};
  const eco = $('eco').value;
  const s = await fetch('/summary', {headers: h});
  if (s.status !== 200) return fail('The token is not the ops token.');
  const q = '/exposures?limit=50' + (eco ? '&ecosystem=' + encodeURIComponent(eco) : '');
  const e = await fetch(q, {headers: h});
  if (e.status !== 200) return fail('Could not read exposures.');
  const sum = await s.json(), ex = (await e.json()).exposures;
  $('s-day').textContent = sum.day; $('s-open').textContent = sum.open_exposures;
  $('s-over').textContent = sum.overdue; $('s-expl').textContent = sum.exploited_open; $('s-risk').textContent = sum.risk;
  const rows = $('rows'); rows.textContent = '';
  for (const x of ex) {
    const id = 'exposure-' + x.deployment_id + '/' + x.advisory_id;
    const r = document.createElement('div'); r.dataset.testid = id;
    const cell = (suf, txt) => { const c = document.createElement('span'); c.dataset.testid = id + suf; c.textContent = txt; r.append(c, ' '); };
    cell('-package', x.ecosystem + ' ' + x.package); cell('-version', x.version); cell('-due', String(x.fix_by));
    cell('-state', x.exploited ? 'exploited' : x.overdue ? 'overdue' : 'open');
    rows.append(r);
  }
  $('err').hidden = true; $('fleet').hidden = false;
}
$('open').onclick = () => { token = $('tok').value; load(); };
$('refresh').onclick = () => { if (token !== null) load(); };
$('eco').onchange = () => { if (token !== null) load(); };
</script></body></html>"""


def render() -> str:
    return _PAGE
