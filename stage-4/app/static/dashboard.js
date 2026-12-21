/* Exposure dashboard. Talks only to this service's own /summary and /exposures. */
(function () {
  'use strict';

  var PAGE_SIZE = 50;
  var $ = function (id) { return document.getElementById(id); };
  var els = {
    form: $('auth'), token: $('token'), refresh: document.querySelector('[data-testid="dashboard-refresh"]'),
    status: $('status'), error: $('error'), intro: $('intro'), fleet: $('fleet'),
    ecosystem: $('ecosystem'), note: $('note'), rows: $('rows'),
    day: $('s-day'), open: $('s-open'), overdue: $('s-overdue'), exploited: $('s-exploited'), risk: $('s-risk')
  };
  var requestId = 0;      // only the newest request may update the page
  var activeToken = null; // the token of the last request, reused when the filter changes

  function setText(el, value) { el.textContent = String(value); }

  function showError(message) {
    els.fleet.hidden = true;           // never leave fleet data on screen with a bad token
    els.intro.hidden = true;
    els.rows.textContent = '';
    els.status.textContent = '';
    els.error.textContent = message;
    els.error.hidden = false;
  }

  function showFleet() {
    els.error.hidden = true;
    els.error.textContent = '';
    els.intro.hidden = true;
    els.fleet.hidden = false;
  }

  function cell(row, label, text, testid, cls) {
    var span = document.createElement('span');
    span.className = 'cell' + (cls ? ' ' + cls : '');
    span.setAttribute('role', 'cell');
    span.setAttribute('data-label', label);
    if (testid) { span.setAttribute('data-testid', testid); }
    span.textContent = text;
    row.appendChild(span);
    return span;
  }

  function stateOf(exposure) {
    return exposure.exploited ? 'exploited' : (exposure.overdue ? 'overdue' : 'open');
  }

  function renderRows(exposures) {
    var frag = document.createDocumentFragment();
    exposures.forEach(function (x) {
      var id = 'exposure-' + x.deployment_id + '/' + x.advisory_id;
      var row = document.createElement('div');
      row.className = 'row';
      row.setAttribute('role', 'row');
      row.setAttribute('data-testid', id);
      cell(row, 'Deployment', x.deployment_id, null, 'cell-id');
      cell(row, 'Advisory', x.advisory_id, null, 'cell-id');
      cell(row, 'Package', x.ecosystem + ' ' + x.package, id + '-package');
      cell(row, 'Version', x.version, id + '-version', 'cell-version');
      cell(row, 'Brought in by', (x.via && x.via.length) ? x.via.join(', ') : 'none', null, 'cell-via');
      cell(row, 'Fix by (day)', x.fix_by, id + '-due', 'cell-due');
      cell(row, 'Accepted until (day)', x.accepted_until === null || x.accepted_until === undefined ? 'none' : x.accepted_until, null, 'cell-due');
      var state = stateOf(x);
      var badge = cell(row, 'State', state, id + '-state', 'badge');
      badge.setAttribute('data-state', state);
      frag.appendChild(row);
    });
    els.rows.textContent = '';
    els.rows.appendChild(frag);
  }

  function describeEmpty(ecosystem) {
    return ecosystem ? 'No open exposures in the ' + ecosystem + ' ecosystem.'
                     : 'No open exposures. Matching exposures will appear here.';
  }

  function render(summary, page, ecosystem) {
    setText(els.day, summary.day);
    setText(els.open, summary.open_exposures);
    setText(els.overdue, summary.overdue);
    setText(els.exploited, summary.exploited_open);
    setText(els.risk, summary.risk);

    renderRows(page.exposures);
    var empty = page.exposures.length === 0;
    els.rows.classList.toggle('is-empty', empty);
    els.rows.setAttribute('data-empty', describeEmpty(ecosystem));
    var scope = ecosystem ? ' in ' + ecosystem : '';
    if (empty) {
      els.note.textContent = '';
    } else {
      els.note.textContent = page.has_more
        ? 'Showing the first ' + PAGE_SIZE + ' exposures' + scope + '. Choose an ecosystem to narrow the list.'
        : 'Showing all ' + page.exposures.length + ' open exposures' + scope + '.';
    }
    els.status.textContent = 'Fleet updated.';
    showFleet();
  }

  function read(path, token) {
    return fetch(path, { headers: { Authorization: 'Bearer ' + token }, cache: 'no-store' })
      .then(function (res) {
        return res.status === 200 ? res.json().then(function (body) { return { status: 200, body: body }; })
                                  : { status: res.status };
      });
  }

  function load(token) {
    var mine = ++requestId;
    if (token === '') {
      showError('Enter the ops token, then choose Open.');
      return;
    }
    activeToken = token;
    var ecosystem = els.ecosystem.value;
    var query = '/exposures?limit=' + PAGE_SIZE + (ecosystem ? '&ecosystem=' + encodeURIComponent(ecosystem) : '');
    els.status.textContent = 'Loading the fleet\u2026';
    document.body.setAttribute('aria-busy', 'true');

    Promise.all([read('/summary', token), read(query, token)]).then(function (results) {
      if (mine !== requestId) { return; }
      var summary = results[0], page = results[1];
      if (summary.status === 401 || summary.status === 403 || page.status === 401) {
        showError('That token is not the ops token. Check it and try again.');
      } else if (summary.status !== 200 || page.status !== 200) {
        showError('The service answered with an error (status ' +
                  (summary.status !== 200 ? summary.status : page.status) + '). Try again in a moment.');
      } else {
        render(summary.body, page.body, ecosystem);
      }
    }, function () {
      if (mine !== requestId) { return; }
      showError('Could not reach the service. Check your connection, then choose Refresh.');
    }).then(function () {
      if (mine === requestId) { document.body.removeAttribute('aria-busy'); }
    });
  }

  els.form.addEventListener('submit', function (event) {
    event.preventDefault();
    load(els.token.value);
  });
  els.refresh.addEventListener('click', function () { load(els.token.value); });
  els.ecosystem.addEventListener('change', function () {
    load(els.token.value !== '' ? els.token.value : (activeToken || ''));
  });
})();
