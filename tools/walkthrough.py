"""Walk the workspace like a first-time user.

1. Tour: example -> Run -> every view and sub-tab.
2. Draw: "New case" (draw on the diagram) -> add 2 buses with the Bus tool -> draw a line
   between them (the warning chip says the network is disconnected) -> a line
   from the Slack bus -> a load -> Run (F5) -> SOLVED. Then Network > Data
   tables: change Pd, Run again and check the result changed. Zoom the
   diagram with the mouse wheel and check the labels keep their pixel size.
3. Textbook: File > New case in actual units (MW, kV, ohm), fill the tables by
   pasting Saadat Example 6.7 (3 buses at 230 kV), Run, check the book's
   answer (V2 = 0.98 - j0.06, V3 = 1.0 - j0.05), then the fault levels.
4. Live mode: case30 opens solved with no Run (Solution LIVE, flow dots, the
   one overloaded branch glows); Pause and Live toggles; on case118 a load
   slider reaches the diagram within 100 ms per step and a whole drag is one
   undo step.
5. Trip + cascade: on case30 a click on a breaker opens the line and the
   overload relays act one after the other on the diagram (Pause holds them),
   ending with dark buses and lost load; Replay; Close all breakers and Undo;
   the breaker button in Properties; with reduced motion the end state is
   there at once.
6. The 24 h day: on case30 Day opens the bar under the diagram at 19:00 (the
   case as entered, with its overload marked in red on the chart); the Solar
   tool puts panels on a bus; at 12:00 the load is lighter and the solar feeds
   in; Play runs the clock and Pause holds it; a Day profile cell changes the
   load of that hour (one undo step); Day off returns to the case as entered.
7. Tap changers and banks: on case30 branch 27-30 becomes a transformer whose
   tap changer holds bus 30 at 1.0 pu (Properties): the tap steps down, bus 30
   comes inside the band and the diagram draws the arrow and the tap; the
   Capacitor tool puts a switched bank on bus 26, which steps itself in; Undo
   takes both back; Run holds them where live mode left them.
8. Excel: File > Save as Excel on case30 and File > Excel template download
   workbooks; opening the template gives the 5-bus demo, opening the saved
   one gives case30 back, solved live.
9. Short circuit: on case30 the Fault tool puts a three-phase short circuit on
   bus 8: the bolt, the chip with Ik'', ip, Ib and Sk'', the share of its
   voltage every bus keeps and the kA in the branches, red dots running; the
   chip's fault type gives a line-to-earth fault; it stays with Live off; a
   grid connection in Data tables raises the current and leaves Run's results
   fresh; Clear; the IEC 60909 tab lists every bus without a Run.
10. Motor starting: on case30 (after Run) the Motor tool puts a 5 MW motor on
   bus 26 and starts it: the chip plays Before, then Starting (bus 26 0.796 pu,
   18.1 % dip, too deep), the label is red; Before / Running; Live off keeps
   it; a star-delta starter (Properties) makes it start; Run's results stay
   fresh; Data tables > Motors has the row; Clear, and Delete takes the motor.
11. Harmonics: on case30 (after Run) the Converter tool draws bus 26's load
   through a 6-pulse converter: the chip names the worst THD against its
   IEEE 519 limit, bus 26's label is red, amps on the branches; the 5th alone;
   Live off keeps it; 12-pulse (Properties) lowers it; Run's results stay
   fresh; Results opens Power quality > Harmonics with the table, the spectrum
   and the frequency scan; Data tables > Converters has the row; Clear, and
   Delete takes the converter but leaves the load.
12. DC link: on case30 the DC link tool, dragged from bus 2 to bus 30, adds a
   10 MW classic (LCC) link: the diagram labels it, Properties show 10 MW
   taken, 9.95 delivered, the MVAr both ends draw, the firing angle and taps;
   bus 30's voltage moves; VSC draws no MVAr; the breaker switches it off;
   Run lists it under Solve > Results; Data tables > Branches has the row.

Needs the workspace running (./run_workspace.sh). Fails on a console error,
a page that scrolls, or a step that does not happen. CHROME env var
overrides the browser path, URL the address.
"""
import json
import os
import sys

from playwright.sync_api import sync_playwright

URL = os.environ.get("URL", "http://localhost:8000")
CHROME = os.environ.get("CHROME", "/opt/pw-browsers/chromium-1194/chrome-linux/chrome")
VIEWS = ["Network", "Solve", "Safety check", "Short circuit", "Power quality", "Show working", "Tools"]
SOLVED = '.ws-title .read b.ok:text-is("SOLVED")'  # the SOLUTION readout after Run
LIVE = '.ws-title .read b.ok:text-is("LIVE")'      # ... while live mode shows the answer
STATE = "JSON.parse(localStorage.getItem('gridlens.project'))"


def watch(pg, bad):
    pg.on("console", lambda m: bad.append(m.text) if m.type == "error" else None)
    pg.on("pageerror", lambda e: bad.append(str(e)))


def scrolls(pg):
    return pg.evaluate("document.documentElement.scrollHeight > innerHeight")


def tour(b, bad):
    pg = b.new_page(viewport={"width": 1366, "height": 768})
    watch(pg, bad)
    pg.goto(URL)
    pg.wait_for_selector(".start-card")
    pg.get_by_role("button", name="5-bus (demo)").click()
    pg.get_by_text("Run", exact=True).first.click()
    pg.wait_for_selector(SOLVED)
    for v in VIEWS:
        pg.locator(".flow-list > *", has_text=v).first.click()
        pg.wait_for_timeout(700)
        if scrolls(pg):
            bad.append(f"{v}: page scrolls")
        subs = pg.locator(".ws-centre .tabs [role=tab]:visible")
        for i in range(min(subs.count(), 6)):
            subs.nth(i).click()
            pg.wait_for_timeout(500)
        print("ok", v, subs.count(), "sub-tabs")
    pg.close()


def centre(pg, sel):
    # one evaluate: the canvas redraws its elements, so a locator could go stale
    return pg.evaluate("""s => { const r = document.querySelector(s).getBoundingClientRect();
                                 return [r.x + r.width / 2, r.y + r.height / 2]; }""", sel)


def state(pg, path):
    pg.wait_for_timeout(300)  # the project is saved 150 ms after a change
    return pg.evaluate(f"{STATE}.{path}")


def need(cond, what, bad):
    print("ok" if cond else "FAIL", what)
    if not cond:
        bad.append(what)


def draw(b, bad):
    ctx = b.new_context(viewport={"width": 1366, "height": 768})  # fresh localStorage
    pg = ctx.new_page()
    watch(pg, bad)
    pg.goto(URL)
    pg.get_by_role("button", name="New case").first.click()
    pg.get_by_role("button", name="Create").click()
    pg.wait_for_selector(".bar-line", state="attached")
    need(pg.locator("[role=toolbar] .ctool.on").inner_text().startswith("Bus"), "Draw a new network: Bus tool active", bad)
    box = pg.locator(".canvas-wrap").bounding_box()
    cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    pg.mouse.click(cx - 220, cy + 180)  # bus 2
    pg.mouse.click(cx + 220, cy + 180)  # bus 3
    try:  # the canvas redraws on the next animation frame
        pg.wait_for_function("document.querySelectorAll('.bar-line').length === 3", timeout=3000)
    except Exception:
        pass
    need(pg.locator(".bar-line").count() == 3, "Bus tool: 2 buses added", bad)

    def line(a, z):
        x0, y0 = centre(pg, f'[data-hit="bus:{a}"]')
        x1, y1 = centre(pg, f'[data-hit="bus:{z}"]')
        pg.mouse.move(x0, y0)
        pg.mouse.down()
        pg.mouse.move(x1, y1, steps=8)
        pg.mouse.up()

    pg.keyboard.press("l")
    line(1, 2)
    pg.wait_for_function("!document.querySelector('.canvas-warn').hidden")
    need("disconnected" in pg.locator(".canvas-warn").inner_text(),
         "line between them; chip: " + pg.locator(".canvas-warn").inner_text(), bad)
    line(0, 1)
    pg.wait_for_function("document.querySelector('.canvas-warn').hidden")
    need(len(state(pg, "case.lines")) == 2, "Line tool: 2 lines, network connected", bad)
    pg.keyboard.press("d")
    pg.mouse.click(*centre(pg, '[data-hit="bus:2"]'))
    need(state(pg, "case.bus[2].Pd") == 0.5, "Load tool: Pd 0.5 on bus 3", bad)
    pg.wait_for_selector(LIVE)
    need("Press Run (F5) for the full study" in pg.locator(".nexthint").inner_text(),
         "live mode solved the drawn case; hint: Press Run (F5) for the full study", bad)
    pg.keyboard.press("F5")
    pg.wait_for_selector(SOLVED)
    loss = state(pg, "results.loss")
    print("ok drawn case SOLVED, losses", round(loss, 4), "MW")

    pg.locator(".ws-centre .tabs [role=tab]", has_text="Data tables").click()
    pd = pg.locator('[data-t="bus"][data-r="2"][data-c="Pd"]')
    pd.fill("0.8")
    pd.press("Tab")
    need(state(pg, "case.bus[2].Pd") == 0.8, "Data tables: Pd changed to 0.8", bad)
    pg.keyboard.press("F5")
    pg.wait_for_function(f"{STATE}.results && {STATE}.results.loss !== {json.dumps(loss)}")
    pg.wait_for_selector(SOLVED)
    need(state(pg, "results.loss") > loss, "Run again: losses went up with the load", bad)

    pg.locator(".ws-centre .tabs [role=tab]", has_text="Diagram").click()
    pg.mouse.move(cx, cy)
    for dy in [-120] * 6 + [120] * 9:
        pg.mouse.wheel(0, dy)
        pg.wait_for_timeout(40)
    size = pg.evaluate("getComputedStyle(document.querySelector('.bus-label')).fontSize")
    need(size == "12px", f"wheel zoom: bus labels stay {size}", bad)
    need(not scrolls(pg), "page does not scroll", bad)
    ctx.close()


def paste(pg, sel, text):
    """Paste a block (as copied from Excel) into one table cell."""
    pg.evaluate("""([s, t]) => { const el = document.querySelector(s); el.focus();
        const dt = new DataTransfer(); dt.setData('text/plain', t);
        el.dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true })); }""",
                [sel, text])


SAADAT_BUS = ("1\tSlack\tSlack\t230\t1.05\t0\t0\t0\t0\t0\t0\n"
              "2\tLoad A\tPQ\t230\t1\t256.6\t110.2\t0\t0\t0\t0\n"
              "3\tLoad B\tPQ\t230\t1\t138.6\t45.2\t0\t0\t0\t0")
SAADAT_LINES = "1\t2\t10.58\t21.16\t0\t1\n1\t3\t5.29\t15.87\t0\t1\n2\t3\t6.6125\t13.225\t0\t1"


def textbook(b, bad):
    ctx = b.new_context(viewport={"width": 1366, "height": 768})
    pg = ctx.new_page()
    watch(pg, bad)
    pg.goto(URL)
    pg.get_by_role("button", name="New case").first.click()
    dlg = pg.locator("dialog.newcase")
    dlg.locator("input").first.fill("Saadat Example 6.7")
    dlg.locator("select").nth(1).select_option("actual")
    dlg.locator("select").nth(2).select_option("tables")
    pg.get_by_role("button", name="Create").click()
    pg.wait_for_selector('[data-t="bus"][data-c="Num"]')
    paste(pg, '[data-t="bus"][data-r="0"][data-c="Num"]', SAADAT_BUS)
    need(state(pg, "case.bus.length") == 3, "Textbook: 3 buses pasted in MW and kV", bad)
    pg.locator(".subtabs button", has_text="Branches").click()
    pg.locator(".subpane.on button", has_text="+ Add row").click()
    pg.wait_for_selector('[data-t="line"][data-r="0"][data-c="From"]')
    paste(pg, '[data-t="line"][data-r="0"][data-c="From"]', SAADAT_LINES)
    need(state(pg, "case.lines.length") == 3, "Textbook: 3 lines pasted in ohms", bad)
    pg.keyboard.press("F5")
    pg.wait_for_selector(SOLVED, timeout=30000)
    res = state(pg, "results.res")
    import cmath
    v = [r["V (pu)"] * cmath.exp(1j * cmath.pi * r["Angle (deg)"] / 180) for r in res]
    need(abs(v[1] - (0.98 - 0.06j)) < 1e-4 and abs(v[2] - (1.0 - 0.05j)) < 1e-4,
         f"Textbook: book answer V2 = {v[1]:.4f}, V3 = {v[2]:.4f}", bad)
    pg.locator(".flow-list > *", has_text="Short circuit").first.click()
    pg.locator(".ws-centre .tabs [role=tab]", has_text="Classical").first.click()
    pg.wait_for_selector(".doc.on .minichart, .minichart", timeout=15000)
    head = pg.locator("div[class*=headline]").first.inner_text()
    need("kA" in head, "Textbook: fault levels: " + head, bad)
    need(not scrolls(pg), "Textbook: page does not scroll", bad)
    ctx.close()


INK = """() => { const c = document.querySelector('.flow-dots');
  const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
  for (let i = 3; i < d.length; i += 4) if (d[i]) return true; return false; }"""
SNAP = "() => document.querySelector('.flow-dots').toDataURL()"
# one slider step: from the input event to the frame after its /api/loadflow answer
STEP = """v => new Promise(ok => {
  const r = document.querySelector('[data-testid=slide-Pd]'), t0 = performance.now();
  const po = new PerformanceObserver(l => { for (const e of l.getEntries())
    if (e.name.includes('/api/loadflow') && e.startTime >= t0) {
      po.disconnect(); requestAnimationFrame(() => ok(performance.now() - t0)); } });
  po.observe({ type: 'resource' });
  r.value = String(v); r.dispatchEvent(new Event('input', { bubbles: true }));
  setTimeout(() => { po.disconnect(); ok(-1); }, 3000); })"""


def live(b, bad):
    ctx = b.new_context(viewport={"width": 1366, "height": 768})
    pg = ctx.new_page()
    watch(pg, bad)
    pg.goto(URL)
    pg.wait_for_selector(".start-card")
    pg.set_input_files("input[type=file]", "tests/data/case30.m")
    pg.wait_for_selector(LIVE, timeout=30000)
    pg.wait_for_function(INK)
    need(pg.locator(".branch.over").count() == 1, "Live: case30 solved with no Run, 1 overloaded branch glows", bad)
    pg.click("[data-testid=pause]")
    pg.wait_for_timeout(200)
    a = pg.evaluate(SNAP)
    pg.wait_for_timeout(300)
    need(a == pg.evaluate(SNAP), "Pause: the dots stand still", bad)
    pg.click("[data-testid=pause]")
    pg.click("[data-testid=live]")
    pg.wait_for_selector(".ws-title .read b.bad")
    pg.wait_for_function(f"!({INK})()")
    print("ok Live off: no dots, Solution NOT SOLVED")
    pg.click("[data-testid=live]")
    pg.wait_for_selector(LIVE)

    pg.set_input_files("input[type=file]", "tests/data/case118.m")
    pg.wait_for_function("document.querySelectorAll('.bus-label').length === 118", timeout=60000)
    pg.wait_for_selector(LIVE, timeout=30000)
    pg.select_option(".pedit select", "bus:59")   # bus 60, the biggest load
    pg.focus("[data-testid=slide-Pd]")
    hi = float(pg.get_attribute("[data-testid=slide-Pd]", "max"))
    ms = [pg.evaluate(STEP, hi * k / 10) for k in range(1, 10)]
    pg.evaluate("document.querySelector('[data-testid=slide-Pd]').dispatchEvent(new Event('change', {bubbles: true}))")
    need(0 < max(ms) < 100 and min(ms) > 0, f"Slider on case118: {max(ms):.0f} ms per step at most (gate 100)", bad)
    need(state(pg, "case.bus[59].Pd") > 1, "Slider: Pd moved", bad)
    pg.click("[data-testid=undo]")
    need(state(pg, "case.bus[59].Pd") == 0.78, "Undo: the whole drag is one step", bad)
    need(not scrolls(pg), "Live: page does not scroll", bad)
    ctx.close()


CHIP = "[data-testid=cascade]"
BRK = '[data-hit="branch:27:b"]'   # a breaker of line 10-22 on case30


def cascade(b, bad, calm=False):
    ctx = b.new_context(viewport={"width": 1366, "height": 768},
                        reduced_motion="reduce" if calm else "no-preference")
    pg = ctx.new_page()
    watch(pg, bad)
    pg.goto(URL)
    pg.wait_for_selector(".start-card")
    pg.set_input_files("input[type=file]", "tests/data/case30.m")
    pg.wait_for_selector(LIVE, timeout=30000)
    pg.wait_for_selector(BRK)
    count = lambda sel: pg.locator(sel).count()
    with_breaker = pg.evaluate("new Set([...document.querySelectorAll('.breaker-hit')].map(e => e.dataset.hit)).size")
    need(with_breaker == 41 and not count(".breaker.open") and pg.locator(CHIP).is_hidden(),
         "Cascade: every branch has a closed breaker, no chip yet", bad)
    pg.locator(BRK).first.click()
    if calm:
        pg.wait_for_selector(f"{CHIP}:has-text('Cascade over')")
        need(count(".branch.tripped") == 5 and not count(".branch.going")
             and pg.locator("[data-testid=cascade-replay]").is_hidden(),
             "Reduced motion: the end of the cascade at once, nothing to replay", bad)
        ctx.close()
        return
    pg.wait_for_selector(".branch.going")
    need(count(".branch.open") == 1 and count(".branch.tripped") == 0 and "next:" in pg.inner_text(CHIP),
         "Trip: the line is open, the next branch to trip blinks", bad)
    pg.click("[data-testid=pause]")
    pg.wait_for_timeout(300)
    held = count(".branch.tripped")
    pg.wait_for_timeout(2500)
    need(count(".branch.tripped") == held, "Pause: the cascade waits", bad)
    pg.click("[data-testid=pause]")
    pg.wait_for_selector(f"{CHIP}:has-text('Cascade over')", timeout=15000)
    text = pg.inner_text(CHIP)
    need("5 branches tripped on overload" in text and "4 buses dark" in text and "41.9 MW of load lost" in text,
         f"Cascade over: {text.splitlines()[0]}", bad)
    need(count(".branch.tripped") == 5 and count(".breaker.open.relay") >= 5
         and count(".breaker.open") > count(".breaker.open.relay"),
         "Cascade: 5 branches out with red open breakers, the clicked one grey", bad)
    need(state(pg, "case.lines").count(None) == 0 and
         sum(1 for l in state(pg, "case.lines") if l.get("InService") == 0) == 1,
         "Cascade: only the clicked breaker is in the case, relay trips are not", bad)
    need("Cascade after line 10-22 opened" in pg.inner_text(".ws-centre"), "Cascade: the outcome is in Messages", bad)
    pg.click("[data-testid=cascade-replay]")
    pg.wait_for_selector(".branch.going")
    need(count(".branch.tripped") < 5, "Replay: starts again from the first trip", bad)
    pg.wait_for_selector(f"{CHIP}:has-text('Cascade over')", timeout=15000)
    pg.click("[data-testid=cascade-close]")
    pg.wait_for_selector(CHIP, state="hidden")
    need(not count(".breaker.open") and not count(".branch.tripped"), "Close all breakers: the grid is whole again", bad)
    pg.click("[data-testid=undo]")
    pg.wait_for_selector(f"{CHIP}:has-text('Cascade over')")
    need(count(".branch.tripped") == 5 and not count(".branch.going"), "Undo: the open breaker is back, shown at once", bad)
    pg.click("[data-testid=undo]")
    pg.wait_for_selector(CHIP, state="hidden")
    pg.select_option(".pedit select", "branch:27")
    pg.click("[data-testid=breaker]")
    pg.wait_for_selector(f"{CHIP}:has-text('Cascade over')", timeout=15000)
    need(pg.locator(".ws-props input[readonly]").last.input_value() == "open", "Properties: the breaker button trips the line", bad)
    pg.select_option(".pedit select", "branch:28")
    pg.wait_for_timeout(200)
    need("tripped on overload" in pg.locator(".ws-props input[readonly]").last.input_value(),
         "Properties: a branch tripped by its relay says so", bad)
    need(not scrolls(pg), "Cascade: page does not scroll", bad)
    ctx.close()


def day(b, bad):
    ctx = b.new_context(viewport={"width": 1366, "height": 768})
    pg = ctx.new_page()
    watch(pg, bad)
    pg.goto(URL)
    pg.wait_for_selector(".start-card")
    pg.set_input_files("input[type=file]", "tests/data/case30.m")
    pg.wait_for_selector(LIVE, timeout=30000)
    pg.wait_for_function(INK)
    text = lambda name: pg.inner_text(f"[data-testid={name}]").replace("\n", " ")
    hour = lambda h: pg.evaluate("""h => { const e = document.querySelector('[data-testid=hour]'); e.value = h;
                                          e.dispatchEvent(new Event('input', {bubbles: true})); }""", h)
    read = lambda label: float(text("day-read").split(label)[1].split("MW")[0])
    need(pg.is_hidden("[data-testid=day-bar]"), "Day: no bar until Day is pressed", bad)
    pg.click("[data-testid=day]")
    pg.wait_for_selector(".day-load")           # the day summary has arrived
    pg.wait_for_function("document.querySelector('[data-testid=day-read]').innerText.includes('189.2')")
    need(text("day-clock") == "19:00" and read("Solar") == 0 and "1 branch above the rating" in text("day-note"),
         f"Day on: 19:00 is the case as entered ({text('day-read')}; {text('day-note')})", bad)
    need(pg.locator(".day-mark.bad").count() > 0 and pg.locator(".branch.over").count() == 1,
         "Day: the evening overload is marked on the chart and glows on the diagram", bad)
    peak_loss = read("Losses")

    pg.keyboard.press("s")                       # the Solar tool, on bus 8
    pg.locator('[data-hit="bus:7"]').click()
    pg.keyboard.press("Escape")
    need(state(pg, "case.bus[7].Solar") == 0.2 and pg.locator('[data-hit="solar:7"]').count() == 1,
         "Solar tool: panels at bus 8 (0.2 pu)", bad)
    need(pg.locator(".sym.solar.night").count() > 0, "Solar: dimmed at 19:00, the sun is down", bad)
    hour(12)
    pg.wait_for_function("document.querySelector('[data-testid=day-read]').innerText.includes('20.0')")
    need(text("day-clock") == "12:00" and read("Solar") == 20.0 and abs(read("Load") - 189.2 * 0.90) < 0.06
         and read("Losses") < peak_loss and pg.locator(".sym.solar.night").count() == 0,
         f"12:00: load at 90 %, solar 20 MW, lower losses ({text('day-read')})", bad)
    pg.wait_for_selector(".day-solar")           # the day is asked again a moment after the edit
    need("at 12:00" in pg.inner_text(".ws-status"),
         "12:00: the chart has the solar curve, the status bar says the hour", bad)

    pg.click("[data-testid=day-play]")
    pg.wait_for_timeout(1300)
    moved = text("day-clock")
    pg.click("[data-testid=pause]")
    pg.wait_for_timeout(300)
    held = text("day-clock")
    pg.wait_for_timeout(700)
    need(moved > "12:30" and text("day-clock") == held, f"Play runs the clock ({moved}), Pause holds it ({held})", bad)
    pg.click("[data-testid=pause]")
    pg.click("[data-testid=day-play]")

    hour(12)
    pg.get_by_text("Data tables", exact=True).click()
    pg.get_by_text("Day profile", exact=True).click()
    cell = pg.locator('[data-t="day"][data-r="12"][data-c="Load %"]')
    need(cell.input_value() == "90", "Day profile: 12:00 is 90 % of the load", bad)
    cell.fill("50")
    cell.press("Tab")
    need(state(pg, "case.day.load[12]") == 0.5, "Day profile: the cell is in the case", bad)
    pg.get_by_text("Diagram", exact=True).click()
    pg.wait_for_function("document.querySelector('[data-testid=day-read]').innerText.includes('94.6')")
    print("ok Day profile: load at 12:00 is now 94.6 MW on the diagram")
    pg.click("[data-testid=undo]")
    need(state(pg, "case.day") is None, "Undo: the day profile edit is one step", bad)
    pg.wait_for_function("document.querySelector('[data-testid=day-read]').innerText.includes('170.3')")

    pg.click("[data-testid=day]")
    pg.wait_for_function("document.querySelectorAll('.branch.over').length === 1")
    need(pg.is_hidden("[data-testid=day-bar]") and state(pg, "hour") is None,
         "Day off: the bar is gone, the diagram is the case as entered again", bad)
    need(not scrolls(pg), "Day: page does not scroll", bad)
    ctx.close()


def controls(b, bad):
    ctx = b.new_context(viewport={"width": 1366, "height": 768})
    pg = ctx.new_page()
    watch(pg, bad)
    pg.goto(URL)
    pg.wait_for_selector(".start-card")
    pg.set_input_files("input[type=file]", "tests/data/case30.m")
    pg.wait_for_selector(LIVE, timeout=30000)
    pg.wait_for_function(INK)
    volts = lambda i: pg.evaluate("i => [...document.querySelectorAll('.bus-label')]"
                                  ".map(e => e.textContent).find(t => t.startsWith(i + '  '))", i + 1)
    v30 = float(volts(29).split()[1])
    pg.select_option(".pedit select", "branch:37")
    pg.locator(".prow:has(.pl:text-is('Kind')) select").select_option("trafo")
    pg.select_option("[data-testid=tap-ctrl]", "30")
    need(state(pg, "case.lines[37].Ctrl") == 30, "Tap changer: branch 27-30 holds bus 30", bad)
    pg.wait_for_function("(document.querySelector('[data-testid=tap-now]') || {}).value?.startsWith('0.9')")
    now = pg.input_value("[data-testid=tap-now]")
    pg.wait_for_selector(".tap-label")
    v = float(volts(29).split()[1])
    need(now.startswith("0.9") and abs(v - 1.0) <= 0.01 and v > v30 and pg.locator(".trafo-sym.ultc").count() == 1,
         f"Tap changer: tap {now}, bus 30 {v30:.3f} -> {v:.3f} pu, arrow on the diagram", bad)

    pg.keyboard.press("Escape")
    pg.locator(".canvas-wrap svg").click(position={"x": 5, "y": 300})
    pg.keyboard.press("c")
    v26 = float(volts(25).split()[1])
    pg.locator('[data-hit="bus:25"]').click()
    pg.keyboard.press("Escape")
    need(state(pg, "case.bus[25].Bank") == 0.2 and pg.locator('[data-hit="bank:25"]').count() == 1,
         "Capacitor tool: a switched bank at bus 26 (0.2 pu)", bad)
    pg.wait_for_function("(document.querySelector('[data-testid=bank-now]') || {}).value?.includes(' of 4')")
    pg.wait_for_function("[...document.querySelectorAll('.angle-label')].some(e => /^C [1-4]/.test(e.textContent))")
    inn = pg.input_value("[data-testid=bank-now]")
    v = float(volts(25).split()[1])
    need(not inn.startswith("0") and v > v26, f"Bank: {inn}, bus 26 {v26:.3f} -> {v:.3f} pu", bad)

    pg.click("[data-testid=undo]")
    pg.wait_for_function("document.querySelectorAll('[data-hit^=bank]').length === 0")
    need(state(pg, "case.bus[25].Bank") in (None, 0), "Undo: the bank is gone", bad)
    pg.get_by_text("Run", exact=True).first.click()
    pg.wait_for_selector(SOLVED, timeout=30000)
    res = state(pg, "results.res[29]['V (pu)']")   # read once saved (150 ms after the answer)
    need(abs(res - 1.0) <= 0.01, f"Run: the study holds the tap where live mode left it (bus 30 {res:.4f} pu)", bad)
    need(not scrolls(pg), "Controls: page does not scroll", bad)
    ctx.close()


def excel(b, bad):
    import tempfile
    ctx = b.new_context(viewport={"width": 1366, "height": 768}, accept_downloads=True)
    pg = ctx.new_page()
    watch(pg, bad)
    pg.goto(URL)
    pg.wait_for_selector(".start-card")
    pg.set_input_files("input[type=file]", "tests/data/case30.m")
    pg.wait_for_selector(LIVE, timeout=30000)
    with tempfile.TemporaryDirectory() as tmp:
        saved = []
        for item in ("Save as Excel (.xlsx)", "Excel template (.xlsx)"):
            pg.get_by_role("button", name="File").click()
            with pg.expect_download() as d:
                pg.get_by_role("menuitem", name=item).click()
            saved.append(os.path.join(tmp, d.value.suggested_filename))
            d.value.save_as(saved[-1])
        need([os.path.basename(f) for f in saved] == ["case30.xlsx", "gridlens-template.xlsx"],
             "Excel: Save as Excel and the template download", bad)
        pg.set_input_files("input[type=file]", saved[1])
        pg.wait_for_function("document.querySelectorAll('.bus-label').length === 5", timeout=30000)
        print("ok Excel: the template opens as the 5-bus demo")
        pg.set_input_files("input[type=file]", saved[0])
        pg.wait_for_function("document.querySelectorAll('.bus-label').length === 30", timeout=30000)
        pg.wait_for_selector(LIVE, timeout=30000)
        need(state(pg, "case.name") == "case30", "Excel: case30 comes back from its workbook, solved live", bad)
    ctx.close()


def short(b, bad):
    import re
    ctx = b.new_context(viewport={"width": 1366, "height": 768})
    pg = ctx.new_page()
    watch(pg, bad)
    pg.goto(URL)
    pg.wait_for_selector(".start-card")
    pg.set_input_files("input[type=file]", "tests/data/case30.m")
    pg.wait_for_selector(LIVE, timeout=30000)
    pg.wait_for_function(INK)
    chip = lambda: pg.locator("[data-testid=fault] .ctext").inner_text()
    ka = lambda name: float(re.search(name + r" ([\d.]+) kA", chip()).group(1))
    label = lambda i: pg.evaluate("i => [...document.querySelectorAll('.bus-label')]"
                                  ".map(e => e.textContent).find(t => t.startsWith(i + '  '))", i + 1)
    pg.keyboard.press("f")
    pg.locator('[data-hit="bus:7"]').click()
    pg.wait_for_selector(".fault-bolt")
    pg.wait_for_function("document.querySelector('[data-testid=fault] .ctext').textContent.includes('Sk')")
    text = chip()
    ik, ip, ib = ka("Ik''"), ka("ip"), ka("Ib")
    need(text.startswith("Three-phase short circuit at bus 8") and ip > ik >= ib > 0 and "MVA" in text,
         "Fault tool: " + text, bad)
    need(label(7) == "8  0 %" and pg.locator(".fault-label").count() > 10 and pg.locator(".cascade-chip:visible").count() == 1,
         f"Fault: bus 8 keeps 0 % of its voltage, {pg.locator('.fault-label').count()} branches carry kA", bad)
    pg.wait_for_function(INK)
    print("ok Fault: dots run towards the fault")
    pg.select_option("[data-testid=fault-kind]", "SLG")
    pg.wait_for_function("document.querySelector('[data-testid=fault] .ctext').textContent.includes('earth current')")
    need(chip().startswith("Line-to-earth") and 0 < ka("Ik''") != ik, "Fault type: " + chip(), bad)
    pg.select_option("[data-testid=fault-kind]", "3-phase")
    pg.wait_for_function("document.querySelector('[data-testid=fault] .ctext').textContent.includes('Sk')")

    pg.click("[data-testid=live]")   # no load flow is involved: the fault stays with Live off
    pg.wait_for_timeout(400)
    need(pg.locator(".fault-bolt").count() == 1 and label(7) == "8  0 %", "Fault: still there with Live off", bad)
    pg.click("[data-testid=live]")
    pg.get_by_text("Run", exact=True).first.click()
    pg.wait_for_selector(SOLVED, timeout=30000)
    pg.locator(".ws-centre .tabs [role=tab]", has_text="Data tables").first.click()
    pg.locator(".subtabs button", has_text="Short circuit").click()
    pg.select_option(".subpane.on .tb-select", "7")
    pg.wait_for_selector('[data-t="grid"][data-r="7"][data-c="Sk"]')
    need(state(pg, "case.bus[7].Sk") == 1000 and pg.locator(SOLVED).count() == 1,
         "Data tables: a grid connection of 1000 MVA at bus 8; Run's results stay fresh", bad)
    pg.locator(".ws-centre .tabs [role=tab]", has_text="Diagram").first.click()
    pg.wait_for_function("ik => { const m = / Ik'' ([\\d.]+) kA/.exec(document.querySelector('[data-testid=fault] .ctext')"
                         ".textContent); return m && Number(m[1]) > ik + 3; }", arg=ik)
    more = ka("Ik''")
    need(more > ik + 3, f"Fault: Ik'' {ik:.2f} -> {more:.2f} kA with the grid connection", bad)
    pg.click("[data-testid=undo]")
    pg.click("[data-testid=fault-clear]")
    pg.wait_for_function("document.querySelectorAll('.fault-bolt').length === 0")
    need(state(pg, "fault") is None and pg.locator("[data-testid=fault]:visible").count() == 0
         and float(label(7).split()[1]) > 0.9, "Clear: the load-flow picture is back", bad)

    pg.locator(".flow-list > *", has_text="Short circuit").first.click()
    pg.locator(".ws-centre .tabs [role=tab]", has_text="IEC 60909").first.click()
    pg.wait_for_selector("[data-testid=sc-body] .headline")
    head = pg.locator("[data-testid=sc-body] .headline").inner_text()
    rows = pg.locator("[data-testid=sc-body] table.grid tr").count() - 1
    need("Highest fault level: bus" in head and rows == 30 and "IEC TR 60909-4" in pg.locator("[data-testid=sc-body]").inner_text(),
         f"IEC 60909 tab: {rows} buses. " + head, bad)
    need(not scrolls(pg), "Short circuit: page does not scroll", bad)
    ctx.close()


def motor(b, bad):
    ctx = b.new_context(viewport={"width": 1366, "height": 768})
    pg = ctx.new_page()
    watch(pg, bad)
    pg.goto(URL)
    pg.wait_for_selector(".start-card")
    pg.set_input_files("input[type=file]", "tests/data/case30.m")
    pg.wait_for_selector(LIVE, timeout=30000)
    pg.get_by_text("Run", exact=True).first.click()
    pg.wait_for_selector(SOLVED, timeout=30000)
    chip = lambda: pg.locator("[data-testid=motor] .ctext").inner_text()
    has = lambda words: pg.wait_for_function(
        "w => document.querySelector('[data-testid=motor] .ctext').textContent.includes(w)", arg=words)
    label = lambda i: pg.evaluate("i => [...document.querySelectorAll('.bus-label')]"
                                  ".map(e => e.textContent).find(t => t.startsWith(i + '  '))", i + 1)
    pg.keyboard.press("m")
    pg.locator('[data-hit="bus:25"]').click()
    has("before: off")
    print("ok Motor: the start plays from Before")
    has("starting:")
    text = chip()
    need("bus 26 0.796 pu, dip 18.1 %" in text and text.endswith("too deep") and label(25) == "26  0.796  -18.1 %"
         and pg.locator(".sym.motor.on").count() == 2 and state(pg, "case.bus[25].Motor") == 0.05,
         "Motor tool on bus 26: " + text, bad)
    pg.click("[data-testid=motor-stage-0]")
    has("before: off")
    need(label(25) == "26  0.972" and "before: off" in chip(), "Motor: Before shows the case as entered", bad)
    pg.click("[data-testid=motor-stage-2]")
    has("running")
    need("running" in chip() and label(25).startswith("26  0.93"), "Motor: Running: " + label(25), bad)
    pg.click("[data-testid=motor-stage-1]")
    pg.click("[data-testid=live]")   # its own load flows: it stays with Live off
    pg.wait_for_timeout(400)
    need(label(25) == "26  0.796  -18.1 %", "Motor: still there with Live off", bad)
    pg.click("[data-testid=live]")
    pg.select_option("[data-testid=motor-starter]", "Star-delta")
    has("star-delta")
    has("starts")
    need(chip().endswith("starts") and pg.locator(SOLVED).count() == 1,
         "Star-delta: " + chip() + "; Run's results stay fresh", bad)
    pg.locator(".ws-centre .tabs [role=tab]", has_text="Data tables").first.click()
    pg.locator(".subtabs button", has_text="Motors").click()
    pg.wait_for_selector('[data-t="motor"][data-r="25"][data-c="Motor"]')
    need(pg.locator(".subpane.on table.grid tr").count() == 2, "Data tables: Motors lists the motor at bus 26", bad)
    pg.locator(".ws-centre .tabs [role=tab]", has_text="Diagram").first.click()
    pg.click("[data-testid=motor-clear]")
    pg.wait_for_function("document.querySelectorAll('[data-testid=motor]:not([hidden])').length === 0")
    need(state(pg, "motor") is None and not label(25).endswith("%"), "Clear: the live picture is back", bad)
    pg.locator(".ctool", has_text="Delete").click()   # (the Delete key would delete the selected bus)
    pg.locator('[data-hit="motor:25"]').click()
    pg.wait_for_function("document.querySelectorAll('.sym.motor').length === 0")
    need(state(pg, "case.bus[25].Motor") == 0, "Delete: the motor is gone", bad)
    need(not scrolls(pg), "Motor: page does not scroll", bad)
    ctx.close()


def harm(b, bad):
    ctx = b.new_context(viewport={"width": 1366, "height": 768})
    pg = ctx.new_page()
    watch(pg, bad)
    pg.goto(URL)
    pg.wait_for_selector(".start-card")
    pg.set_input_files("input[type=file]", "tests/data/case30.m")
    pg.wait_for_selector(LIVE, timeout=30000)
    pg.get_by_text("Run", exact=True).first.click()
    pg.wait_for_selector(SOLVED, timeout=30000)
    chip = lambda: pg.locator("[data-testid=harm] .ctext").inner_text()
    has = lambda words: pg.wait_for_function(
        "w => document.querySelector('[data-testid=harm] .ctext').textContent.includes(w)", arg=words)
    label = lambda i: pg.evaluate("i => [...document.querySelectorAll('.bus-label')]"
                                  ".map(e => e.textContent).find(t => t.startsWith(i + '  '))", i + 1)
    red = lambda i: pg.evaluate("i => [...document.querySelectorAll('.bus-label')]"
                                ".find(e => e.textContent.startsWith(i + '  ')).getAttribute('style')", i + 1)
    pg.keyboard.press("h")
    pg.locator('[data-hit="bus:25"]').click()
    has("worst: bus 26")
    text = chip()
    amps = pg.locator(".harm-label").count()
    need("1 converter" in text and "bus 26 THD 10.1 % (limit 2.5 %)" in text and "over the limit" in text
         and label(25) == "26  10.1 %" and "--red" in red(25) and pg.locator(".sym.conv.on").count() == 1
         and state(pg, "case.bus[25].Conv") == 0.035 and state(pg, "case.bus[25].Pd") == 0.035 and amps > 5,
         f"Converter tool on bus 26: {text}; {amps} branches labelled in A", bad)
    need(pg.locator(SOLVED).count() == 1, "Harmonics: Run's results stay fresh", bad)
    pg.select_option("[data-testid=harm-order]", "5")
    has("5th harmonic (250 Hz)")
    need("largest at bus 26: 2.63 % (limit 1.5 %)" in chip() and label(25) == "26  2.63 %"
         and state(pg, "harm.order") == 5, "5th alone: " + chip(), bad)
    pg.select_option("[data-testid=harm-order]", "")
    has("worst: bus 26")
    pg.click("[data-testid=live]")   # its own load flow: it stays with Live off
    pg.wait_for_timeout(400)
    need(label(25) == "26  10.1 %", "Harmonics: still there with Live off", bad)
    pg.click("[data-testid=live]")
    pg.select_option("[data-testid=conv-pulse]", "12")
    has("THD 7.1 %")
    need(pg.locator("[data-testid=harm-order] option").count() == 9, "12-pulse: " + chip() + "; 8 orders left", bad)
    pg.select_option("[data-testid=conv-pulse]", "6")
    has("THD 10.1 %")
    pg.click("[data-testid=harm-results]")
    pg.wait_for_selector("[data-testid=harm-body] table.grid")
    body = pg.locator("[data-testid=harm-body]")
    head = body.locator(".headline").inner_text()
    rows = body.locator("table.grid").first.locator("tr").count() - 1
    need(head.startswith("Over the limit at") and "bus 26 with THD 10.1 %" in head and rows == 30
         and "frequency scan at bus 26" in body.inner_text().lower() and body.locator("svg.chart").count() == 3,
         f"Harmonics page: {rows} buses, 3 charts. " + head, bad)
    need(not scrolls(pg), "Harmonics page does not scroll", bad)
    pg.locator(".flow-list > *", has_text="Network").first.click()
    pg.locator(".ws-centre .tabs [role=tab]", has_text="Data tables").first.click()
    pg.locator(".subtabs button", has_text="Converters").click()
    pg.wait_for_selector('[data-t="conv"][data-r="25"][data-c="Conv"]')
    need(pg.locator(".subpane.on table.grid tr").count() == 2, "Data tables: Converters lists the converter at bus 26", bad)
    pg.locator(".ws-centre .tabs [role=tab]", has_text="Diagram").first.click()
    pg.click("[data-testid=harm-clear]")
    pg.wait_for_function("document.querySelectorAll('[data-testid=harm]:not([hidden])').length === 0")
    need(state(pg, "harm") is None and label(25) == "26  0.972" and pg.locator(".sym.conv").count() == 1,
         "Clear: the live picture is back, the converter stays", bad)
    pg.locator(".ctool", has_text="Delete").click()
    pg.locator('[data-hit="conv:25"]').click()
    pg.wait_for_function("document.querySelectorAll('.sym.conv').length === 0")
    need(state(pg, "case.bus[25].Conv") == 0 and state(pg, "case.bus[25].Pd") == 0.035,
         "Delete: the converter is gone, the load stays", bad)
    need(not scrolls(pg), "Harmonics: page does not scroll", bad)
    ctx.close()


def dclink(b, bad):
    ctx = b.new_context(viewport={"width": 1366, "height": 768})
    pg = ctx.new_page()
    watch(pg, bad)
    pg.goto(URL)
    pg.wait_for_selector(".start-card")
    pg.set_input_files("input[type=file]", "tests/data/case30.m")
    pg.wait_for_selector(LIVE, timeout=30000)
    label = lambda i: pg.evaluate("i => [...document.querySelectorAll('.bus-label')]"
                                  ".map(e => e.textContent).find(t => t.startsWith(i + '  '))", i + 1)
    read = lambda t: pg.locator(f"[data-testid={t}]").input_value()
    before = label(29)
    pg.keyboard.press("k")
    a, c = centre(pg, '[data-hit="bus:1"]'), centre(pg, '[data-hit="bus:29"]')
    pg.mouse.move(*a)
    pg.mouse.down()
    pg.mouse.move(*c, steps=8)
    pg.mouse.up()
    pg.wait_for_selector(".dc-label")
    pg.wait_for_function("document.querySelector('[data-testid=dc-from]')?.value === '10.00'")
    text = pg.locator(".dc-label").text_content()
    need(state(pg, "case.lines[41].Kind") == "dc" and text == "DC 10.0 MW" and pg.locator(".dc-sym").count() == 2
         and read("dc-to") == "9.95" and read("dc-qf") == "4.04" and read("dc-qt") == "4.47"
         and read("dc-alpha") == "15.0" and read("dc-state") == "as set",
         f"DC link 2-30: {text}, delivers {read('dc-to')} MW, draws {read('dc-qf')} / {read('dc-qt')} MVAr, "
         f"taps {read('dc-taps')}", bad)
    need(before == "30  0.968" and label(29) == "30  0.972", f"Bus 30: {before} -> {label(29)}", bad)
    pg.select_option("[data-testid=dc-tech]", "VSC")
    pg.wait_for_function("document.querySelector('[data-testid=dc-qf]')?.value === '0.00'")
    need(read("dc-to") == "9.75" and pg.locator("[data-testid=dc-alpha]").count() == 0,
         f"VSC: no MVAr drawn, {read('dc-to')} MW delivered", bad)
    pg.select_option("[data-testid=dc-tech]", "LCC")
    pg.wait_for_function("document.querySelector('[data-testid=dc-qf]')?.value === '4.04'")
    pg.click("[data-testid=breaker]")
    pg.wait_for_function("document.querySelectorAll('.dc-label').length === 0")
    need(label(29) == "30  0.968" and pg.locator("[data-testid=cascade]:not([hidden])").count() == 1,
         "Breaker open: the link is off, bus 30 is back at " + label(29), bad)
    pg.click("[data-testid=breaker]")
    pg.wait_for_selector(".dc-label")
    pg.get_by_text("Run", exact=True).first.click()
    pg.wait_for_selector(SOLVED, timeout=30000)
    pg.locator(".flow-list > *", has_text="Solve").first.click()
    pg.wait_for_selector("text=DC links")
    body = pg.locator(".ws-centre").inner_text().lower()
    need("dc links" in body and "delivers the set power" in body and "2-30" in body, "Solve > Results lists the DC link", bad)
    pg.locator(".flow-list > *", has_text="Network").first.click()
    pg.locator(".ws-centre .tabs [role=tab]", has_text="Data tables").first.click()
    pg.locator(".subtabs button", has_text="Branches").click()
    pg.wait_for_selector('[data-t="line"][data-r="41"][data-c="Pdc"]')
    need(pg.locator('[data-t="line"][data-r="41"][data-c="Pdc"]').input_value() in ("0.1", "0.1000"),
         "Data tables: Branches has the link's power", bad)
    need(not scrolls(pg), "DC link: page does not scroll", bad)
    ctx.close()


def reliab(b, bad):
    ctx = b.new_context(viewport={"width": 1366, "height": 768})
    pg = ctx.new_page()
    watch(pg, bad)
    pg.goto(URL)
    pg.wait_for_selector(".start-card")
    pg.set_input_files("input[type=file]", "tests/data/case30.m")
    pg.wait_for_selector(LIVE, timeout=30000)
    label = lambda i: pg.evaluate("i => [...document.querySelectorAll('.bus-label')]"
                                  ".map(e => e.textContent).find(t => t.startsWith(i + '  '))", i + 1)
    # a cable from bus 2 to bus 30: a library type for the bus's kV fills R, X, B, Rate
    pg.keyboard.press("e")
    a, c = centre(pg, '[data-hit="bus:1"]'), centre(pg, '[data-hit="bus:29"]')
    pg.mouse.move(*a)
    pg.mouse.down()
    pg.mouse.move(*c, steps=8)
    pg.mouse.up()
    pg.wait_for_selector(".branch.cable")
    r2 = state(pg, "case.lines[41].R")
    need(state(pg, "case.lines[41].Kind") == "cable" and state(pg, "case.lines[41].Cable") == "132 kV 1-core 1000 mm2"
         and state(pg, "case.lines[41].Km") == 2 and state(pg, "case.lines[41].Rate") > 200,
         f"Cable tool: {state(pg, 'case.lines[41].Cable')}, R {r2}", bad)
    pg.wait_for_selector("[data-testid=cable-km]")
    pg.fill("[data-testid=cable-km]", "5")
    pg.press("[data-testid=cable-km]", "Enter")
    pg.wait_for_function(f"{STATE}.case.lines[41].Km === 5")
    need(abs(state(pg, "case.lines[41].R") / r2 - 2.5) < 1e-9, "Cable length 5 km: R x 2.5", bad)
    pg.keyboard.press("Control+z")
    pg.keyboard.press("Control+z")
    pg.wait_for_function(f"{STATE}.case.lines.length === 41")
    # the reliability page
    pg.locator(".flow-list > *", has_text="Power quality").first.click()
    pg.locator(".ws-centre .tabs [role=tab]", has_text="Reliability of supply").first.click()
    body = pg.locator("[data-testid=rel-body]")
    body.locator(".headline").first.wait_for(timeout=30000)
    head = body.locator(".headline").first.inner_text()
    need("of 41 branch outages leave buses without supply" in head and body.locator("svg.chart").count() == 1,
         "Reliability page: " + head, bad)
    card = lambda: float(body.locator(".card").first.inner_text().split("\n")[1].split()[0])
    ens = card()
    need(not scrolls(pg), "Reliability page does not scroll", bad)
    # a UPS at bus 26 (radial behind 25-26)
    pg.locator(".flow-list > *", has_text="Network").first.click()
    pg.locator(".ws-centre .tabs [role=tab]", has_text="Diagram").first.click()
    pg.keyboard.press("Escape")
    pg.locator('[data-hit="bus:25"]').click()
    pg.locator("summary", has_text="Backup supply (UPS)").click()
    pg.fill("[data-testid=ups-hours]", "24")
    pg.press("[data-testid=ups-hours]", "Enter")
    pg.wait_for_selector(".sym.ups", state="attached")
    need(state(pg, "case.bus[25].Ups") == 24, "UPS 24 h at bus 26", bad)
    pg.locator(".flow-list > *", has_text="Power quality").first.click()
    pg.locator(".ws-centre .tabs [role=tab]", has_text="Reliability of supply").first.click()
    for _ in range(60):
        pg.wait_for_timeout(500)
        if body.locator(".headline").count() and card() < ens:
            break
    need(card() < ens, f"the UPS lowers the energy not supplied: {ens} -> {card()} MWh/yr", bad)
    # breaker of 25-26 open: bus 26 dark, its UPS carries it
    pg.locator(".flow-list > *", has_text="Network").first.click()
    pg.locator(".ws-centre .tabs [role=tab]", has_text="Diagram").first.click()
    pg.locator('[data-hit="branch:33"]').first.click()
    pg.click("[data-testid=breaker]")
    pg.wait_for_selector(".sym.ups.on", state="attached")
    need(pg.locator(".angle-label", has_text="on UPS (24 h)").count() == 1, "Bus 26 dark: on UPS", bad)
    pg.click("[data-testid=breaker]")
    pg.wait_for_function("document.querySelectorAll('.sym.ups.on').length === 0")
    pg.locator(".flow-list > *", has_text="Network").first.click()
    pg.locator(".ws-centre .tabs [role=tab]", has_text="Data tables").first.click()
    pg.locator(".subtabs button", has_text="Backup supply").click()
    pg.wait_for_selector('[data-t="ups"][data-r="25"][data-c="Ups"]')
    need(pg.locator(".subpane.on table.grid tr").count() == 2, "Data tables: Backup supply lists bus 26", bad)
    pg.locator(".ws-centre .tabs [role=tab]", has_text="Diagram").first.click()
    pg.locator(".ctool", has_text="Delete").click()
    pg.locator('[data-hit="ups:25"]').click()
    pg.wait_for_function("document.querySelectorAll('.sym.ups').length === 0")
    need(state(pg, "case.bus[25].Ups") is None and state(pg, "case.bus[25].Pd") == 0.035,
         "Delete: the UPS is gone, the load stays", bad)
    need(not scrolls(pg), "Reliability: page does not scroll", bad)
    ctx.close()


def main() -> int:
    bad: list[str] = []
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=CHROME)
        tour(b, bad)
        draw(b, bad)
        textbook(b, bad)
        live(b, bad)
        cascade(b, bad)
        cascade(b, bad, calm=True)
        day(b, bad)
        controls(b, bad)
        excel(b, bad)
        short(b, bad)
        motor(b, bad)
        harm(b, bad)
        dclink(b, bad)
        reliab(b, bad)
        b.close()
    print("problems:", bad or "none")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
