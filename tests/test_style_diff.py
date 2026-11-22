import json
import socket
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench-clone" / "skills" / "clone-from-videos" / "scripts"))
import style_diff as sd  # noqa: E402
from fonts import font  # noqa: E402


def label_image(fg, bg, size, text="Download", pad=12):
    f = font(size)
    l, t, r, b = f.getbbox(text)
    im = Image.new("RGB", (r - l + 2 * pad + 40, b - t + 2 * pad + 20), (255, 255, 255))
    d = ImageDraw.Draw(im)
    d.rectangle((20, 10, 20 + r - l + 2 * pad, 10 + b - t + 2 * pad), fill=bg)
    d.text((20 + pad - l, 10 + pad - t), text, font=f, fill=fg)
    return np.asarray(im), (20 + pad - 1, 10 + pad - 1, 20 + pad + r - l + 1, 10 + pad + b - t + 1)


@pytest.mark.parametrize("fg,bg", [((255, 255, 255), (26, 115, 232)), ((34, 34, 34), (255, 255, 255)),
                                   ((200, 40, 40), (245, 245, 245))])
def test_measure_reads_text_and_background_colour(fg, bg):
    arr, box = label_image(fg, bg, 16)
    m = sd.measure(arr, box)
    assert sd.delta_e(m["bg"], bg) < 3
    assert sd.delta_e(m["fg"], fg) < 12  # anti-aliasing pulls the median a little toward the fill


def test_measure_height_scales_with_font_size_and_ignores_an_underline():
    a = sd.measure(*label_image((0, 0, 0), (255, 255, 255), 12))
    arr, box = label_image((0, 0, 0), (255, 255, 255), 18)
    arr = arr.copy()
    arr[box[3]: box[3] + 2, box[0] - 4: box[2] + 4] = (30, 60, 200)  # a selected tab's rule under the text
    b = sd.measure(arr, (box[0], box[1], box[2], box[3] + 2))
    assert 1.3 < b["h"] / a["h"] < 1.7
    assert sd.measure(np.full((30, 80, 3), 250, np.uint8), (5, 5, 70, 25)) is None  # no ink: no text


def test_delta_e_endpoints():
    assert sd.delta_e((255, 255, 255), (0, 0, 0)) == pytest.approx(100, abs=0.5)
    assert sd.delta_e((26, 115, 232), (26, 115, 232)) == 0


L = lambda t, x, y, w=60, h=12: (t, (x, y, x + w, y + h))  # noqa: E731


@pytest.mark.parametrize("lines,want", [
    ([L("Medication", 10, 100), L("Dose", 200, 100), L("Route", 400, 100), L("Status", 600, 100),
      L("x1", 10, 130), L("x2", 200, 130), L("x3", 10, 160), L("x4", 400, 160)], 1),        # header + 2 rows
    ([L("Name:", 10, 100), L("Sex:", 200, 100), L("Age:", 400, 100),
      L("x1", 10, 130), L("x2", 200, 130), L("x3", 10, 160), L("x4", 200, 160)], 0),        # form labels
    ([L("Medication", 10, 100), L("Dose", 200, 100), L("Route", 400, 100)], 0),             # no rows under it
])
def test_tables_need_a_header_row_with_aligned_rows_under_it(lines, want):
    labels = {"Medication", "Dose", "Route", "Status", "Name:", "Sex:", "Age:"}
    assert len(sd.tables(lines, lambda t: t in labels)) == want


def test_match_lines_exact_then_inside_a_longer_line_else_missing():
    labels = [{"text": "Orders", "box": [10, 10, 60, 22]}, {"text": "Home Meds", "box": [100, 10, 170, 22]},
              {"text": "Close", "box": [300, 300, 340, 312]}]
    got, missing = sd.match_lines(labels, [("Orders", (12, 14, 62, 26)), ("Active Home Meds", (80, 14, 208, 26))])
    assert got[0]["box"] == (12, 14, 62, 26)
    assert got[1]["box"][0] == pytest.approx(80 + 128 / 16 * 7)  # cut at "home meds" by character share
    assert missing == [2]


# ---------------------------------------------------------------- the whole check, on a served page
RECORDED = """<body style="margin:0;font-family:Helvetica,Arial,sans-serif">
<h1 style="color:#c0392b;font-size:22px;margin:8px">Orders</h1>
<button style="background:#1a73e8;color:#fff;border:0;padding:8px 14px;font-size:14px;margin:8px">Download</button>
<table style="margin:8px;font-size:14px;text-align:left;width:700px" cellpadding="6"><tr><th>Medication</th><th>Dose</th><th>Route</th>
<th>Status</th></tr><tr><td>Aaaa</td><td>b</td><td>c</td><td>d</td></tr><tr><td>Eeee</td><td>f</td><td>g</td>
<td>h</td></tr><tr><td>Iiii</td><td>j</td><td>k</td><td>l</td></tr></table></body>"""
VARIANTS = {
    "same": (RECORDED, None),
    "button colour": (RECORDED.replace("#1a73e8", "#3d7a5e"), "'Download' (button): background"),
    "heading colour": (RECORDED.replace("#c0392b", "#1d3f4d"), "'Orders' (h1): text"),
    "heading size": (RECORDED.replace("font-size:22px", "font-size:13px"), "px in the recording vs 13px here"),
    "empty table": (RECORDED[:RECORDED.index("<table")] + '<div style="margin:8px">No home medications</div></body>',
                    "table missing: the recording shows a table with columns Medication, Dose, Route, Status"),
}
SERVER = """import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
page = open(sys.argv[2], 'rb').read()
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        self.send_response(200); self.send_header('Content-Type', 'text/html'); self.end_headers(); self.wfile.write(page)
    def do_POST(self):
        self.send_response(200); self.send_header('Content-Type', 'application/json'); self.end_headers()
        self.wfile.write(b'{"ok": true}')
ThreadingHTTPServer(('127.0.0.1', int(sys.argv[1])), H).serve_forever()
"""


def recorded_project(root: Path) -> None:
    """A project whose screen s001's key frame is RECORDED as rendered (jpeg, as prep extracts), with its OCR lines
    (prep's cache) and checklist taken from the page's own text boxes."""
    from playwright.sync_api import sync_playwright
    (root / "clone" / "trace").mkdir(parents=True)
    (root / "clone" / "trace" / "screens.md").write_text("# Screens\ns001 | / | the page\n")
    (root / "clone" / "config.json").write_text(json.dumps({"viewport": [1280, 720]}))
    fr = root / "clone" / "frames" / "S1"
    fr.mkdir(parents=True)
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        p = b.new_page(viewport={"width": 1280, "height": 720})
        p.set_content(RECORDED)
        p.screenshot(path=str(root / "rec.png"))
        boxes = p.evaluate("""() => [...document.querySelectorAll('h1,button,th,td')].map(e => {
            const r = document.createRange(); r.selectNodeContents(e); const q = r.getBoundingClientRect();
            return [e.innerText, q.left, q.top, q.right, q.bottom]; })""")
        b.close()
    # 4:4:4: with 4:2:0 chroma a 1 px white stroke on blue reads cyan (#caf7ff on Linux fonts, #e4ffff on macOS),
    # so the label colour would test the platform's stroke width, not the sampler
    Image.open(root / "rec.png").convert("RGB").save(fr / "S1_t00001.jpg", quality=92, subsampling=0)
    (fr / "ocr_words.json").write_text(json.dumps({"version": 1, "engine": "vision", "frames": {"S1_t00001": boxes}}))
    pk = root / "clone" / "private" / "packets" / "s001"
    pk.mkdir(parents=True)
    (pk / "packet.json").write_text(json.dumps({
        "id": "s001", "key_frames": [{"frame": "S1/S1_t00001", "path": "clone/frames/S1/S1_t00001.jpg"}], "states": [],
        "checklist": [{"text": t, "box": [x0, y0, x1, y1], "frame": "S1/S1_t00001", "kind": "ui"}
                      for t, x0, y0, x1, y1 in boxes]}))


@pytest.mark.parametrize("variant", list(VARIANTS))
def test_style_diff_flags_each_planted_difference_and_passes_the_recorded_page(tmp_path, variant, capsys):
    pytest.importorskip("playwright.sync_api")
    recorded_project(tmp_path)
    html, want = VARIANTS[variant]
    (tmp_path / "page.html").write_text(html)
    (tmp_path / "server.py").write_text(SERVER)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen([sys.executable, str(tmp_path / "server.py"), str(port), str(tmp_path / "page.html")])
    try:
        for _ in range(100):
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.05)
        rc = sd.main([str(tmp_path), "--base-url", f"http://127.0.0.1:{port}"])
        out = capsys.readouterr().out
        brief_rc = sd.main([str(tmp_path), "--base-url", f"http://127.0.0.1:{port}", "--brief"])
        brief = capsys.readouterr().out
    finally:
        proc.terminate()
        proc.wait(5)
    if want is None:
        assert rc == 0 and "RESULT: GREEN" in out and brief_rc == 0 and "WARN" not in brief, out + brief
    else:
        assert rc == 1 and want in out, out
        # quick_check's view: only a missing table blocks; a label mismatch is a ranked WARN naming the element
        if variant == "empty table":
            assert brief_rc == 1 and "RED s001" in brief, brief
        else:
            assert brief_rc == 0 and "WARN s001" in brief and want in brief, brief
    res = json.loads((tmp_path / "clone" / "private" / "style_diff.json").read_text())
    assert res["screens"][0]["score"] is not None


def test_frame_tokens_report_each_recorded_label_colour_and_font_size(tmp_path):
    pytest.importorskip("playwright.sync_api")
    recorded_project(tmp_path)
    rows = {r["label"]: r for r in sd.frame_tokens(tmp_path)["s001"]}
    hx = lambda h: tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))  # noqa: E731
    assert sd.delta_e(hx(rows["Download"]["background"]), (26, 115, 232)) < 10
    assert sd.delta_e(hx(rows["Download"]["text"]), (255, 255, 255)) < 10
    assert sd.delta_e(hx(rows["Orders"]["text"]), (192, 57, 43)) < 20
    assert abs(rows["Orders"]["font_px"] - 22) <= 3 and abs(rows["Medication"]["font_px"] - 14) <= 2


def test_report_lists_every_mismatch_and_every_missing_label(monkeypatch):
    """Every mismatch and label is listed: the per-screen report once had 6 mismatches (--top) and 12 missing labels at most."""
    rows = [{"text": f"Label {k}", "impact": 1.0 + k, "penalty": 0.5, "rec": {}} for k in range(9)]
    rows += [{"text": f"Gone {k}", "missing": True} for k in range(15)]
    seen = []
    monkeypatch.setattr(sd, "describe", lambda r: seen.append(r["text"]) or r["text"])
    out = sd.report({"id": "s001", "route": "/x", "rows": rows, "tables": [], "score": 0.5})
    assert len(seen) == 9, out
    assert out[-1] == "  missing (15): " + " · ".join(f"Gone {k}" for k in range(15)), out


def _rows(pairs):
    return [{"rec": {"c": list(r)}, "clone": {"c": list(c)}} for r, c in pairs]


@pytest.mark.parametrize("pairs,want", [
    ([((100, y), (100, y + 80)) for y in (100, 200, 300, 400)], ["80 px lower"]),          # a band above is taller
    ([((100, y), (60, y)) for y in (100, 200, 300)], ["40 px further left"]),
    ([((100, y), (100, y + 6)) for y in (100, 200, 300)], []),                             # a few px: detail
    ([((100, 100), (100, 100)), ((100, 200), (100, 200)), ((100, 300), (100, 380)),
      ((100, 400), (100, 480)), ((100, 500), (100, 500))], []),                           # no common move
    ([((100, y), (100, 100 + (y - 100) * 1.1)) for y in (100, 250, 400, 550)], ["10% taller"]),
    ([((100, 100), (100, 180)), ((100, 200), (100, 280))], []),                            # too few labels
])
def test_layout_lines_name_a_whole_screen_move_and_a_span_change(pairs, want):
    got = sd.layout_lines(_rows(pairs))
    assert len(got) == len(want) and all(w in g for w, g in zip(want, got)), got
