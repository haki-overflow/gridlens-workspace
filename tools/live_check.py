"""Live mode in a real browser: the dots are drawn, they move, and the
diagram keeps its frame rate (the v3.0 gate: at least 55 fps on case30 and
case118, fitted to the window, in headless Chromium). Cases stop at IEEE 118.

Needs the workspace running (./run_workspace.sh). CHROME and URL as in
walkthrough.py. Run from the repository root: python tools/live_check.py
"""
import os
import sys

from playwright.sync_api import sync_playwright

URL = os.environ.get("URL", "http://localhost:8000")
CHROME = os.environ.get("CHROME", "/opt/pw-browsers/chromium-1194/chrome-linux/chrome")
GATE = {"case30": (30, 55), "case118": (118, 55)}   # buses, frames per second
FPS = """() => new Promise(ok => { let n = 0; const t0 = performance.now();
  const f = t => { n++; t - t0 < 3000 ? requestAnimationFrame(f) : ok(n * 1000 / (t - t0)); };
  requestAnimationFrame(f); })"""
SNAP = "() => document.querySelector('.flow-dots').toDataURL()"
INK = """() => { const c = document.querySelector('.flow-dots');
  const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
  for (let i = 3; i < d.length; i += 4) if (d[i]) return true; return false; }"""


def main():
    bad = []
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=CHROME)
        pg = b.new_page(viewport={"width": 1366, "height": 768})
        pg.on("console", lambda m: bad.append(m.text) if m.type == "error" else None)
        pg.on("pageerror", lambda e: bad.append(str(e)))
        pg.goto(URL)
        pg.wait_for_selector(".start-card")
        for name, (buses, gate) in GATE.items():
            pg.set_input_files("input[type=file]", f"tests/data/{name}.m")
            pg.wait_for_function("n => document.querySelectorAll('.bus-label').length === n",
                                 arg=buses, timeout=180000)   # laid out and drawn
            pg.wait_for_function(INK, timeout=30000)   # no Run pressed: live mode solved it
            pg.keyboard.press("Control+0")              # the whole network on screen
            pg.wait_for_timeout(1500)
            a = pg.evaluate(SNAP)
            pg.wait_for_timeout(200)
            moving = a != pg.evaluate(SNAP)
            fps = pg.evaluate(FPS)
            ok = moving and fps >= gate
            print(f"{'ok' if ok else 'FAIL'} {name}: dots {'move' if moving else 'stand still'}, "
                  f"{fps:.0f} fps (gate {gate})")
            if not ok:
                bad.append(f"{name}: live gate")
        b.close()
    print("problems:", bad or "none")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
