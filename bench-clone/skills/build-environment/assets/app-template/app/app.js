// Shell: router, state access and helpers shared by every screen. Screens register themselves with bench.screen(...)
// from app/screens/*.js (the server lists them, in name order: the first screen whose path matches wins); one file may
// hold several screens (a solo build gives each builder unit its own file, app/screens/g<k>.js). A page or tab shown
// for one record is one type routed with a parameter ('/patient/:id/orders'), so it opens for every record (see
// screens/item.js).
// Rules: state lives on the server (GET /api/state, POST /api/act); no Date.now / Math.random; every control has an
// accessible name.
'use strict';

const app = document.getElementById('app');
const screens = [];
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const bench = {
  esc,
  state: null,
  // path: '/orders/:id' -> params.id
  screen(def) { screens.push({ ...def, re: new RegExp('^' + def.path.replace(/:(\w+)/g, '(?<$1>[^/]+)') + '$') }); },
  // Read every reply, error or not: a reply left unread keeps its request open, and a check sees a request that never
  // finished after a scripted action.
  async act(body) {
    const r = await fetch('/api/act', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    const reply = await r.json().catch(() => null);
    if (r.ok) bench.state = reply; else bench.error = reply && reply.error;
    return r.ok;
  },
  navigate(path) { history.pushState({}, '', path); render(); },
};
window.bench = bench;

// A page shown records nothing: a page read is never saved state (a run that skips that page would end in another
// state and still pass every eval: a task no check can trust). A task proves a read by the decision it settles and a
// rubric naming the fact, never by a view flag. Opening a page, a tab or a dialog saves nothing.
async function render() {
  bench.state = await (await fetch('/api/state')).json();
  for (const s of screens) {
    const m = location.pathname.match(s.re);
    if (m) { document.title = s.title || document.title; return s.render(app, m.groups || {}); }
  }
  app.innerHTML = '<h1>Page not found</h1><p><a href="/" data-nav>Back to home</a></p>';
}

function load(src, tag) {
  return new Promise((ok, fail) => {
    const el = document.createElement(tag);
    if (tag === 'link') { el.rel = 'stylesheet'; el.href = src; } else { el.src = src; }
    el.onerror = fail;
    el.onload = ok;
    document.head.appendChild(el);
  });
}

document.addEventListener('click', (e) => {
  const a = e.target.closest('a[data-nav]');
  if (!a || e.button !== 0 || e.metaKey || e.ctrlKey) return;
  e.preventDefault();
  bench.navigate(a.getAttribute('href'));
});
window.addEventListener('popstate', render);

(async () => {
  const list = await (await fetch('/assets/screens.json')).json();  // [{id, css}]
  await Promise.all(list.filter((s) => s.css).map((s) => load(`/assets/screens/${s.id}.css`, 'link')));
  for (const s of list) await load(`/assets/screens/${s.id}.js`, 'script');
  render();
})();
