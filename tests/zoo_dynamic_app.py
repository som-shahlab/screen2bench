"""Zoo app for test_clean_dynamic.py: stdlib http.server, JSON state. Run alone as
`python3 zoo_dynamic_app.py --port N [--leak]` (how check_counterexamples starts extra replay servers)."""
from __future__ import annotations

import argparse
import copy
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

IDS = ['A1', 'A2', 'A3', 'A4', 'A5']
SEED = {'orders': [{'id': i, 'name': f'Order {i}', 'note': '', 'contact': '', 'phone': f'555-01{n:02d}', 'city': '',
                    'zip': '', 'qty': 0, 'priority': 'normal', 'shipping': 'ground', 'status': 'open', 'saved_at': None}
                   for n, i in enumerate(IDS, 1)],
        'screen': 'home', 'audit': [], 'activity': [], 'ship': 'ground'}

HOME = """<!doctype html><html><head><title>Orders</title></head><body><h1>Orders</h1>
<a href="/archive">Archive</a>
<table><tbody>{rows}</tbody></table>
<script>
document.querySelectorAll('button.del').forEach((b) => b.addEventListener('click', () =>
  fetch('/api/delete', {{method: 'POST', body: JSON.stringify({{id: b.dataset.id}})}}).then(() => location.reload())));
document.querySelectorAll('button.hold').forEach((b) => b.addEventListener('click', () =>
  fetch('/api/hold', {{method: 'POST', body: JSON.stringify({{id: b.dataset.id}})}}).then(() => location.reload())));
</script></body></html>"""
ROW = '<tr><td>{name}</td><td>{status}</td><td><a href="/order/{id}">Open</a></td><td><button class="del" data-id="{id}">Delete</button> <button class="hold" data-id="{id}">Hold</button></td></tr>'

DETAIL = """<!doctype html><html><head><title>{id}</title></head><body><h1>{name}</h1><a href="/">Back</a>
<div role="form" aria-label="Order {id}">
<label for="note">Note</label><input id="note" value="{note}">
<label for="contact">Contact</label><input id="contact" value="{contact}">
<label for="phone">Phone</label><input id="phone" value="{phone}">
<label for="city">City</label><input id="city" value="{city}">
<label for="zip">Zip</label><input id="zip" value="{zip}">
<label for="qty">Qty</label><input id="qty" value="{qty}">
<label for="pr">Priority</label><select id="pr"><option value="low">Low</option><option value="normal">Normal</option><option value="high">High</option></select>
<fieldset><legend>Shipping</legend><label><input type="radio" name="ship" value="ground">Ground</label><label><input type="radio" name="ship" value="air">Air</label></fieldset>
<button id="save">Save</button><button id="approve">Approve</button><button id="reject">Reject</button><button id="done">Done</button></div><p id="msg"></p>
<script>
pr.value = '{priority}'; document.querySelector('input[value={shipping}]').checked = true;
const post = (u, o) => fetch(u, {{method: 'POST', body: JSON.stringify(Object.assign({{id: '{id}'}}, o))}});
save.addEventListener('click', () => post('/api/save', {{note: note.value, contact: contact.value, phone: phone.value, city: city.value,
  zip: zip.value, qty: parseInt(qty.value, 10) || 0, priority: pr.value, shipping: document.querySelector('input[name=ship]:checked').value}}).then(() => {{ msg.textContent = 'Saved'; }}));
approve.addEventListener('click', () => post('/api/approve', {{}}).then(() => {{ msg.textContent = 'Approved'; }}));
reject.addEventListener('click', () => post('/api/reject', {{}}).then(() => {{ msg.textContent = 'Rejected'; }}));
done.addEventListener('click', () => post('/api/screen', {{screen: 'done'}}).then(() => {{ msg.textContent = 'Done'; }}));
</script></body></html>"""


# a page with a disabled third choice: a variant that picks it cannot be performed (V4 "could not be run")
SHIP = """<!doctype html><html><head><title>Ship</title></head><body><h1>Shipping</h1>
<div role="form" aria-label="Ship">
<fieldset><legend>Method</legend><label><input type="radio" name="m" value="ground" {ground}>Ground</label>
<label><input type="radio" name="m" value="air" {air}>Air</label><label><input type="radio" name="m" value="freight" disabled>Freight</label></fieldset>
<button id="save">Save</button></div><p id="msg"></p>
<script>save.addEventListener('click', () => fetch('/api/ship', {{method: 'POST', body: JSON.stringify({{ship: document.querySelector('input[name=m]:checked').value}})}}).then(() => {{ msg.textContent = 'Saved'; }}));</script>
</body></html>"""


def make_server(leak: bool = False, port: int = 0, drop: frozenset = frozenset(), rev: bool = False):
    """drop: the 1-based counts of /api/save calls (since start, across resets) answered ok but not written. rev: each
    save also sets the order's rev_id to a counter (a generated id)."""
    st = {'s': copy.deepcopy(SEED), 'saves': 0}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype='application/json'):
            data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _rec(self, i):
            return next((o for o in st['s']['orders'] if o['id'] == i), None)

        def do_GET(self):
            s = st['s']
            if self.path == '/__bench/state':
                return self._send(200, s)
            if self.path == '/__bench/health':
                return self._send(200, {'ok': True})
            if self.path == '/':
                return self._send(200, HOME.format(rows=''.join(ROW.format(**o) for o in s['orders'])), 'text/html')
            if self.path == '/archive':
                s['activity'].append('viewed archive')
                return self._send(200, '<!doctype html><body><h1>Archive</h1><a href="/">Back</a></body>', 'text/html')
            if self.path == '/ship':
                return self._send(200, SHIP.format(**{k: 'checked' if s['ship'] == k else '' for k in ('ground', 'air')}), 'text/html')
            m = re.fullmatch(r'/order/(\w+)', self.path)
            if m and self._rec(m.group(1)):
                return self._send(200, DETAIL.format(**self._rec(m.group(1))), 'text/html')
            self._send(404, {'error': 'not found'})

        def do_POST(self):
            n = int(self.headers.get('Content-Length') or 0)
            body = json.loads(self.rfile.read(n) or b'{}') if n else {}
            s = st['s']
            if self.path == '/__bench/reset':
                audit = s['audit'] if leak else []
                st['s'] = copy.deepcopy(SEED)
                st['s']['audit'] = audit
                return self._send(200, {'ok': True})
            if self.path == '/__bench/clock':
                return self._send(200, {'ok': True})
            rec = self._rec(body.get('id'))
            if self.path == '/api/delete':
                s['orders'] = [o for o in s['orders'] if o['id'] != body.get('id')]
            elif self.path == '/api/save' and rec:
                st['saves'] += 1
                if st['saves'] in drop:
                    return self._send(200, {'ok': True})
                if rev:
                    rec['rev_id'] = f"r-{st['saves']}"
                rec.update({k: v for k, v in body.items() if k != 'id'}, saved_at=f'{time.time():.6f}')
            elif self.path == '/api/approve' and rec:
                rec['status'] = 'approved'
            elif self.path == '/api/reject' and rec:
                rec['status'] = 'rejected'
            elif self.path == '/api/hold' and rec:
                rec['status'] = 'held'
            elif self.path == '/api/ship':
                s['ship'] = body.get('ship')
            elif self.path == '/api/screen':
                s['screen'] = body.get('screen')
            else:
                return self._send(404, {'error': 'not found'})
            s['audit'].append(self.path)
            self._send(200, {'ok': True})

    srv = ThreadingHTTPServer(('127.0.0.1', port), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def url(srv):
    return f'http://127.0.0.1:{srv.server_address[1]}'



if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', type=int, required=True)
    ap.add_argument('--leak', action='store_true')
    a = ap.parse_args()
    make_server(a.leak, a.port)
    threading.Event().wait()
