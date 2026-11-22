// Referral Desk: vanilla single-page app. State lives on the server: read GET /api/state, mutate POST /api/act.
// Blocks between /*D:name*/ and /*/D*/ are planted defects; the server strips them unless switched on.
'use strict';

const app = document.getElementById('app');
const overlay = document.getElementById('overlay-root');
const header = document.querySelector('header');
let state = null;
let filter = 'all';
let refreshCount = 0;
let bannerShown = false;

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const STATUS = { pending: 'Pending', sent: 'Sent', reviewed: 'Reviewed' };

async function load() {
  const r = await fetch('/api/state');
  state = await r.json();
}

async function act(body) {
  const r = await fetch('/api/act', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const data = await r.json();
  if (!r.ok) return data.error || 'request failed';
  state = data;
  return null;
}

function fmtDate(iso) {
  /*D:nan_date*/ iso = 'pending'; /*/D*/
  const d = new Date(iso + 'T00:00:00Z');
  const p = (n) => String(n).padStart(2, '0');
  return `${p(d.getUTCMonth() + 1)}/${p(d.getUTCDate())}/${d.getUTCFullYear()}`;
}

function navigate(path) {
  history.pushState({}, '', path);
  bannerShown = false;
  closeOverlay();
  render();
}

function setInert(on) {
  for (const el of [header, app]) {
    el.inert = on;
    if (on) el.setAttribute('aria-hidden', 'true'); else el.removeAttribute('aria-hidden');
  }
}

function closeOverlay() {
  overlay.innerHTML = '';
  setInert(false);
}

async function render() {
  await load();
  document.body.dataset.density = state.ui.density;
  const path = location.pathname;
  const m = path.match(/^\/referral\/([^/]+)$/);
  /*D:invented_page*/ if (path === '/reports') return renderReports(); /*/D*/
  if (path === '/') return renderWorklist();
  if (m) return renderDetail(decodeURIComponent(m[1]));
  if (path === '/settings') return renderSettings();
  return renderNotFound();
}

// ---------------------------------------------------------------- worklist
function renderWorklist() {
  /*D:console_error*/ console.error('render failed'); /*/D*/
  const rows = state.referrals.filter((r) => filter === 'all' || r.status === 'pending');
  app.innerHTML = `
    <h1>Worklist</h1>
    <div class="toolbar">
      <button type="button" id="btn-refresh">Refresh</button>
      <div class="menuwrap">
        <button type="button" id="btn-filter" aria-haspopup="menu" aria-expanded="false" aria-controls="filter-menu">Filter</button>
        <div class="menu" role="menu" id="filter-menu" aria-label="Filter" hidden>
          <button type="button" role="menuitem" data-filter="all">All</button>
          <button type="button" role="menuitem" data-filter="pending">Pending</button>
        </div>
      </div>
      <button type="button" id="btn-help">Help</button>
      <span class="muted">Showing: ${filter === 'all' ? 'All' : 'Pending'}</span>
    </div>
    <div class="banner" id="banner" role="status" ${bannerShown ? '' : 'hidden'}>List refreshed (${refreshCount})</div>
    <table>
      <thead><tr><th scope="col">Patient</th><th scope="col">Received</th><th scope="col">Status</th><th scope="col">Referral</th></tr></thead>
      <tbody>${rows.map((r) => `
        <tr data-id="${esc(r.id)}"><td>${esc(r.patient)}</td><td>${fmtDate(r.received)}</td><td>${STATUS[r.status] || esc(r.status)}</td>
        <td><a href="/referral/${esc(r.id)}" data-nav>Open ${esc(r.id)}</a></td></tr>`).join('')}
      </tbody>
    </table>`;

  document.getElementById('btn-refresh').addEventListener('click', async () => {
    /*D:dead_button*/ return; /*/D*/
    refreshCount += 1;
    bannerShown = true;
    await load();
    renderWorklist();
  });
  const menu = document.getElementById('filter-menu');
  const fbtn = document.getElementById('btn-filter');
  fbtn.addEventListener('click', () => {
    menu.hidden = !menu.hidden;
    fbtn.setAttribute('aria-expanded', String(!menu.hidden));
  });
  menu.querySelectorAll('[data-filter]').forEach((b) => b.addEventListener('click', () => {
    filter = b.dataset.filter;
    renderWorklist();
  }));
  document.getElementById('btn-help').addEventListener('click', openHelp);
}

function openHelp() {
  /*D:toast_stub*/
  overlay.innerHTML = '<div class="toast" role="alert">You do not have rights to this feature</div>';
  return;
  /*/D*/
  overlay.innerHTML = `
    <aside class="helppanel" role="complementary" aria-label="Help">
      <h2>Help</h2>
      <p>Open a referral to see its details. Use <strong>Send fax</strong> to fax it to the receiving office,
      and <strong>Add note</strong> to leave a note for the team. Filter narrows the worklist to pending referrals.</p>
      <button type="button" id="btn-close-help">Close help</button>
    </aside>`;
  document.getElementById('btn-close-help').addEventListener('click', closeOverlay);
}

// ---------------------------------------------------------------- referral detail
function renderDetail(id) {
  const r = state.referrals.find((x) => x.id === id);
  if (!r) return renderNotFound();
  app.innerHTML = `
    <h1>Referral ${esc(r.id)}</h1>
    <div class="actions">
      <button type="button" id="btn-back">Back to worklist</button>
      <span class="sendwrap"><button type="button" class="primary" id="btn-send" data-bench-id="send">Send fax</button></span>
    </div>
    <section class="detail" aria-label="Referral details">
      <dl>
        <dt>Patient</dt><dd>${esc(r.patient)}</dd>
        <dt>Insurance</dt><dd>${esc(r.insurance)}</dd>
        <dt>Fax on file</dt><dd id="fax-on-file">${esc(r.fax_on_file)}</dd>
        <dt>Status</dt><dd id="status">${STATUS[r.status] || esc(r.status)}</dd>
        ${r.sent_to ? `<dt>Sent to</dt><dd>${esc(r.sent_to)}</dd>` : ''}
      </dl>
    </section>
    <section aria-labelledby="add-note-h">
      <h2 id="add-note-h">Add note</h2>
      <label for="note-text">Note text</label>
      <textarea id="note-text"></textarea>
      <button type="button" id="btn-save-note">Save note</button>
      <p class="error" id="note-error" role="alert" hidden></p>
      <h2>Notes</h2>
      ${r.notes.length ? `<ul class="notes">${r.notes.map((n) => `<li>${esc(n)}</li>`).join('')}</ul>` : '<p class="muted">No notes yet.</p>'}
    </section>`;

  document.getElementById('btn-back').addEventListener('click', () => navigate('/'));
  document.getElementById('btn-send').addEventListener('click', () => openFax(r));
  document.getElementById('btn-save-note').addEventListener('click', async () => {
    const err = await act({ type: 'add_note', id: r.id, text: document.getElementById('note-text').value });
    if (err) {
      const e = document.getElementById('note-error');
      e.textContent = err;
      e.hidden = false;
      return;
    }
    renderDetail(r.id);
  });
  /*D:dup_ids*/ document.getElementById('btn-back').dataset.benchId = 'send'; /*/D*/
  /*D:occluded*/ app.querySelector('.sendwrap').insertAdjacentHTML('beforeend', '<div class="shield"></div>'); /*/D*/
  /*D:prefill_param*/
  if (new URLSearchParams(location.search).get('prefill') === '1') {
    app.insertAdjacentHTML('beforeend', `<div hidden id="debug-prefill">${esc(r.fax_on_file)}</div>`);
  }
  /*/D*/
}

function openFax(r) {
  overlay.innerHTML = `
    <div class="backdrop">
      <div class="dialog" role="dialog" aria-modal="true" aria-labelledby="fax-h">
        <h2 id="fax-h">Send fax</h2>
        <label for="fax-number">Fax number</label>
        <input type="text" id="fax-number" autocomplete="off">
        <label for="cover-note">Cover note</label>
        <input type="text" id="cover-note" autocomplete="off">
        <p class="error" id="fax-error" role="alert" hidden></p>
        <div class="row">
          <button type="button" class="primary" id="btn-fax-send">Send</button>
          <button type="button" id="btn-fax-cancel">Cancel</button>
        </div>
      </div>
    </div>`;
  setInert(true);
  /*D:prefill_param*/
  if (new URLSearchParams(location.search).get('prefill') === '1') document.getElementById('fax-number').value = r.fax_on_file;
  /*/D*/
  /*D:off_path_cancel*/
  let typed = false;
  overlay.querySelectorAll('input').forEach((i) => i.addEventListener('input', () => { typed = true; }));
  /*/D*/
  document.getElementById('fax-number').focus();
  document.getElementById('btn-fax-cancel').addEventListener('click', () => {
    /*D:off_path_cancel*/ if (typed) return; /*/D*/
    closeOverlay();
  });
  document.getElementById('btn-fax-send').addEventListener('click', async () => {
    const err = await act({
      type: 'send_fax', id: r.id,
      fax: document.getElementById('fax-number').value,
      cover_note: document.getElementById('cover-note').value,
    });
    if (err) {
      const e = document.getElementById('fax-error');
      e.textContent = err;
      e.hidden = false;
      return;
    }
    closeOverlay();
    renderDetail(r.id);
  });
}

// ---------------------------------------------------------------- settings
function renderSettings() {
  const d = state.ui.density;
  app.innerHTML = `
    <h1>Settings</h1>
    <fieldset role="radiogroup" aria-labelledby="density-l">
      <legend id="density-l">Display density</legend>
      <label class="radio"><input type="radio" name="density" value="comfortable" ${d === 'comfortable' ? 'checked' : ''}> Comfortable</label>
      <label class="radio"><input type="radio" name="density" value="compact" ${d === 'compact' ? 'checked' : ''}> Compact</label>
    </fieldset>/*D:native_select*/
    <p><label for="lang">Language</label> <select id="lang"><option>English</option><option>Spanish</option></select></p>/*/D*/`;
  app.querySelectorAll('input[name="density"]').forEach((i) => i.addEventListener('change', async () => {
    await act({ type: 'set_density', density: i.value });
    document.body.dataset.density = state.ui.density;
  }));
}

function renderNotFound() {
  app.innerHTML = '<h1>Page not found</h1><p><a href="/" data-nav>Back to worklist</a></p>';
}

/*D:invented_page*/
function renderReports() {
  const counts = {};
  state.referrals.forEach((r) => { counts[r.status] = (counts[r.status] || 0) + 1; });
  app.innerHTML = `<h1>Reports</h1><table><thead><tr><th scope="col">Status</th><th scope="col">Count</th></tr></thead><tbody>
    ${Object.keys(counts).sort().map((k) => `<tr><td>${STATUS[k] || esc(k)}</td><td>${counts[k]}</td></tr>`).join('')}</tbody></table>`;
}
/*/D*/

// ---------------------------------------------------------------- boot
function setupNav() {
  const nav = document.querySelector('nav');
  /*D:url_only*/ document.getElementById('nav-settings').remove(); /*/D*/
  /*D:invented_page*/ nav.insertAdjacentHTML('beforeend', '<a href="/reports" data-nav id="nav-reports">Reports</a>'); /*/D*/
  document.addEventListener('click', (e) => {
    const a = e.target.closest('a[data-nav]');
    if (!a || e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey) return;
    e.preventDefault();
    navigate(a.getAttribute('href'));
  });
  window.addEventListener('popstate', () => { closeOverlay(); render(); });
}

setupNav();
render();
