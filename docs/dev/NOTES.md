# Notes for the next session (v3.6: cleanup in progress, 2026-11-11; roadmap items 1-8 done)

## Cleanup (Opus 5.5, 2026-11-11), on v3.6
The user asked for a critical review (would this impress F1 / NVIDIA / CERN?) and then a cleanup.
Review said: AI authorship is plain in the history (fine if owned, fatal if the user cannot explain
the work); breadth over depth; IEC 60909 / IEEE 519 / cable / failure-rate data unvalidated; repo
hygiene. The user asked whether the history could be rewritten to hide Claude: declined (it would
misrepresent authorship to employers); instead the README says plainly how it was written.
Done: Streamlit app (app.py, ui.py, run.sh, .streamlit, its skills) and legacy/ removed; figures.py
trimmed to the palette and the layout; matplotlib / plotly / streamlit out of requirements; this file,
ENGINEERING-PLAN.md and design-v2.md moved to docs/dev/; AGENTS.md intro, Run, Theme and Tooling
rewritten; README rewritten (pitch, cascade screenshot, study table with honest model notes,
validation, how it was written, limitations); old Oct-19 screenshots replaced.
Still open (needs the user): default branch is v1.0 (GitHub Settings > Branches: switch to v3.6);
tags for the version branches and whether to delete the old branches; a license (MIT suggested);
a demo GIF; the "How this was written" paragraph should be checked and extended by the user.
Then the user's plan: build every "left out on purpose" item, one at a time (see the lists below).

## DONE: roadmap item 8, cables + UPS / backup supply (reliability) (Opus 5.5, 2026-11-10), on v3.6, pushed
Engines `cables.py` (library of typical XLPE cables -> R, X, B, Rate) and `reliability.py` (every branch
outage with the cascade after it -> per bus failures / hours a year / energy not supplied, before and
after a UPS), `/api/cables`, `/api/cable`, `/api/reliability`, and the web part: Cable tool (E),
cables drawn in purple, Cable / Reliability groups in a branch's Properties, Backup supply (UPS) group
on a bus, a battery on the diagram ("on UPS" while the bus is dark), Power quality > Reliability of
supply, Data tables > Backup supply and four Branches columns, Excel columns. Details: AGENTS.md
"Cables and reliability of supply".
- The roadmap words "cables + UPS / backup supply (reliability)" were open; read as: cables as their
  own element with typical data, plus a reliability-of-supply study where a UPS counts. Tell the user
  this reading; they may have meant something else (e.g. a UPS in the load flow).
- Decisions made without asking (tell the user if they come up): first-order branch outages only,
  with the overload relays acting after each (the cascade); default failure rates / repair times by
  kind (line 0.5 / yr 8 h, cable 0.1 / yr 72 h, transformer 0.02 / yr 240 h) and the cable library
  are round numbers from memory, NOT checked against a standard or a maker's data sheet (the app says
  so); repair time exponential, so a UPS of T h lets through exp(-T/r) of the outages; ENS at the peak
  load as entered; a branch already above its rating in the case as given is re-rated at that loading
  (else every outage trips it: case30's 6-8 at 109 % still trips on many outages and bus 8 dominates,
  the summary names it); DC links do not fail; Cable / Km are labels (R, X, B, Rate count); a new cable
  is 2 km of the type rated for the From bus's kV; reliability lives under Power quality (EN 50160
  counts interruptions as power quality), no eighth view; tool key E.
- Example to show: tests/data/case30.m, Power quality > Reliability of supply: 2149 MWh/yr, bus 8 out
  longest (64 h/yr); bus 26 (radial behind 25-26) gets a UPS of 24 h in its Properties: its hours drop
  from 4 to 0.2 h/yr (8 h repairs rarely outlast 24 h); open the breaker of 25-26 on the diagram: bus 26 dark, "on UPS (24 h)". Cable tool from
  bus 2 to bus 30: 132 kV 1-core 1000 mm2, 2 km.
- 422 tests pass; live_check 60 fps; walkthrough parts 1-13 pass, except the case118 slider gate
  again (122 ms, gate 100): the container, as in the four packages before.
- Left out on purpose (offer, do not build unasked): second-order outages, generator outages, load
  transfer / restoration switching, a yearly load profile instead of the peak, customers per bus
  (SAIFI / SAIDI), UPS kVA rating, cable derating (soil, grouping), failure rates per km.
- NEXT: every roadmap item (1-8) is done. Open: Windows installer packaging (Opus item); the
  "left out on purpose" lists of each item; the workbook update (below). Ask the user what is next.


## DONE: roadmap item 7, power converters / HVDC links (Fable 5.2, 2026-11-10), on v3.6, pushed
Engine `dclink.py` (LCC converter equations, VSC, the AC/DC load flow), hooked into
`gridcore.loadflow`, and the web part: the DC link tool (K) on the diagram, a DC link's Properties
with a live readout, DC columns in Data tables > Branches and the Excel template, a DC links table
under Solve > Results. Details: AGENTS.md "HVDC links".
- Decisions made without asking (tell the user if they come up): a link is a branch row with Kind
  "dc" (kept out of the AC network inside prep_case); LCC with fixed constants (xc 0.15, alpha 15,
  gamma 18 deg, taps 0.85 to 1.15 without steps); power set at the sending end; the DC line as a
  loss in % of the rating (no DC kV / ohm); VSC with set Q and 1 % loss per converter, no voltage
  control; N-1, the P-V curve and the cascade hold the links as loads; a link is not an N-1
  outage; a new link is 0.1 pu rated 0.2 x base; tool key K.
- Numerics worth knowing: feeding the AC voltages straight back into the DC equations swings
  between two states when a converter is at a limit on a weak grid; dclink.settle switches to
  Newton on the converter-bus voltages after three rounds (test_weak_ac_side_at_a_limit...).
- Example to show: tests/data/case30.m, DC link tool (K), drag bus 2 to bus 30: 10 MW taken, 9.95
  delivered, 4.04 / 4.47 MVAr drawn, alpha 15 deg, bus 30 0.968 -> 0.972; Technology VSC: 9.75 MW,
  no MVAr.
- 407 tests pass; live_check 60 fps; walkthrough parts 1-12 pass, except the case118 slider gate
  again (128 ms max, gate 100; the test suite ran beside it): the container, as before (a case
  without a link goes through the same code as before, one `present` check more).
- Left out on purpose (offer, do not build unasked): station filters / capacitor banks, the link's
  harmonics, VSC voltage control, discrete converter taps, mode shift, link outages in N-1, DC
  kV / kA, multi-terminal DC.
- (done) roadmap item 8, cables + UPS / reliability (Opus 5.5).


## DONE: roadmap item 6, harmonics / power quality (Fable 5.2, 2026-11-10), on v3.6, pushed
Engine `harmonics.py` (harmonic penetration: the ideal converter's I1 / h currents, the network
solved once at each order to the 49th; THD per bus against IEEE 519, branch currents, frequency
scan), `/api/harmonics`, and the web part: the Converter tool (H) on the diagram (converter symbol,
THD on every bus, A on the branches, chip with the worst bus, order select, Results, Clear), a
Converter group in a bus's Properties, Data tables > Converters, the new view Power quality >
Harmonics (table, THD chart, spectrum, frequency scan), Conv / Pulse columns in the Excel template.
Details: AGENTS.md "Harmonics from converter loads".
- Decisions made without asking (tell the user if they come up): a converter is PART of the bus's
  load (Conv <= Pd, the load flow and Run do not change; only the tool on a bus with no load adds
  one, 0.05 pu); the ideal 1 / h spectrum to the 49th (the upper bound: real converters are lower
  at high orders, so THD here is pessimistic and the spectrum looks flat); the converter draws its
  share at the load's own power factor; generators behind x''d from the short-circuit columns with
  R = 0.1 X; loads as R beside L; voltage limits only (no current / TDD limits); buses without a
  kV count as 33 kV; a seventh view "Power quality" in the workflow list; the harmonics use the
  case as entered, not the hour of the day; the fault, the motor start and the harmonics replace
  each other on the diagram.
- NOT checked against IEEE 519 itself (paid document): the limit table is from memory of the 2014
  edition, table 1. The user should confirm it or supply the document.
- Example to show: tests/data/case30.m, Converter tool (H), click bus 26 (3.5 MW): THD 10.1 % at
  bus 26 (limit 2.5 % at 135 kV), 2 buses over, 5th alone 2.63 %; Properties > Pulses 12-pulse:
  7.1 %. A capacitor (C) on bus 26 puts a resonance in the scan (Power quality > Harmonics).
- 388 tests pass; live_check 60 fps; walkthrough parts 1-11 pass, except the case118 slider gate
  again (127 ms max here, gate 100; the full test suite was running beside it): the container,
  as measured in the motor notes below, not this work (harmonics ask nothing while not shown).
- Left out on purpose (offer, do not build unasked): typical / measured spectrum per converter,
  passive filters, IEEE 519 current limits (TDD), harmonics along the day, skin effect and long
  lines, triplen orders, capacitor overload check, CSV export.
- (done) roadmap item 7, HVDC links (Fable 5.2, engine and UI).


## DONE: roadmap item 5, induction motor starting (Opus 5.5, 2026-11-10), on v3.6, pushed
Engine `motors.py` (three load flows: before / starting at standstill / running; dip per bus,
verdict), `/api/motorstart`, and the web part: the Motor tool (M) on the diagram (motor symbol,
Before / Starting / Running, labels with the dip, chip with the motor's voltage, starting kA,
torque and the verdict, Replay, Clear), a Motor group in a bus's Properties, Data tables > Motors,
Motor / Starter columns in the Excel template. Details: AGENTS.md "Induction motor starting".
- Decisions made without asking (tell the user if they come up): a motor is NOT part of the load
  flow (a running motor belongs in Pd; the Motor column is only the motor to start, so it never
  makes Run stale); fixed constants (6 x rated current at pf 0.3, eff 0.95, pf 0.88, locked-rotor
  torque 1.5 x rated); limits 0.80 pu at the motor and 10 % dip elsewhere; starters DOL,
  star-delta, 65 % autotransformer (no soft starter: it limits current, not a fixed impedance);
  tap changers and banks held while it starts; the start uses the case as entered, not the hour
  of the day; a new motor is 0.05 pu (5 MW on 100 MVA).
- Example to show: tests/data/case30.m, Motor tool (M), click bus 26: 0.972 -> 0.796 pu, dip
  18.1 %, 4.8 x rated current, torque 95 %, too deep; Properties > Starter Star-delta: 0.906 pu,
  dip 6.8 %, starts. Bus 8: dip 2.9 %, starts.
- 365 tests pass; live_check 60 fps; walkthrough parts 1-10 pass, except the case118 slider gate
  again (120-191 ms max here). Measured old (d96105f) vs new in the same container, 27 steps each:
  medians 101 / 100 ms old, 112 / 93 ms new: no regression, the container is slow.
- Fixed on the way: walkthrough part 7 read Run's results from localStorage before they were
  saved (flaky "Cannot read properties of null (reading 'res')").
- Left out on purpose (offer, do not build unasked): run-up in time (inertia, torque-speed curve,
  acceleration time), soft starter, several motors started together / in sequence, motor
  contribution in the IEC 60909 short circuit, a table page of the dips.
- (done) roadmap item 6, harmonics (Fable 5.2).

## DONE: roadmap item 4, IEC 60909 short circuit (Fable 5.2, 2026-11-10), on v3.6, pushed
Engine (`iec60909.py`), API (`/api/shortcircuit`, `/api/shortcircuit/fault`) and the web part:
the Fault tool (F) on the diagram (bolt, % of voltage kept per bus, kA per branch, red dots towards
the fault, chip with Ik'' / ip / Ib / Sk'', fault type select, Clear), Short circuit > IEC 60909
(every bus, no Run needed), Data tables > Short circuit (grid connections Sk, Sr, Xd, K0) and K0 /
Vector on Branches. Details: AGENTS.md "Short circuit to IEC 60909".
- NOT checked against IEC TR 60909-4 (paid document, the user must supply it); the app says so in
  the Fault tool's hint, the chip's tooltip and the IEC tab's caption. Checked against closed
  forms worked by hand and a dense inverse (tests/test_iec60909.py, 27 tests).
- Decisions made without asking (tell the user if they come up): the diagram always shows the
  largest currents (max, c = 1.10; breakers at 0.1 s); buses without a base kV count as 33 kV; a
  fault replaces the load-flow picture until Clear (works with Live off); bus labels give the lowest
  phase's share of the voltage; short-circuit data does not make Run's results stale; the Short
  circuit view lost its "Run first" mark (the IEC tab needs no Run); "Quick (3-phase)" is now
  "Classical (3-phase)"; `/api/shortcircuit` gained `?soft=true`.
- Fixed on the way: Shift and Rate typed into the Branches table were stored as text since v3.3.
- Example to show: tests/data/case30.m, Fault tool (F), click bus 8: Ik'' 3.86 kA, ip 9.00 kA,
  Ib 3.84 kA, Sk'' 903 MVA; line-to-earth 2.66 kA; a 1000 MVA grid connection at bus 8 (Data
  tables > Short circuit): 8.14 kA.
- 354 tests pass; live_check 60 fps; walkthrough parts 1-9 pass, except the case118 slider gate
  (113-126 ms here, gate 100): the code before this work measured 133-142 ms in the same container,
  so it is the container (see v3.3 below), not a regression. Re-check on a quieter machine.
- Left out on purpose (offer, do not build unasked): a Short circuit group in Properties, max /
  min choice on the diagram, fault impedance Zf, motors, per-generator power factor, breaker
  rating check (Ib against a breaker kA column), bad short-circuit cells marked in the Data tables.
- (done) roadmap item 5, induction motor starting (Opus 5.5).

Read first: this file, then AGENTS.md. docs/dev/ENGINEERING-PLAN.md (Claude Doc
https://claude.ai/artifact/UxvsmupnRdNQt4FooweBhD) is PARTLY OUT OF DATE: the direction changed
on 2026-11-09 (below). Its benchmarks (section 2), installer spec and rules still hold.

## Direction (user, 2026-11-09): a live grid simulator, Falstad / circuit.js style
GOAL: move from a college project (solved examples) to a genuine tool for internships /
placements, aimed at electrical core companies (Siemens, ABB, Hitachi Energy, L&T, Power Grid,
Tata Power) and lab electrical groups (CERN, DESY). Users enter or draw their own grid and watch
it respond live. The user is new to power systems: keep each feature simple and complete.
- ONE THING AT A TIME, each finished completely (code, tests, gate, notes, push) before the next.
- No solved / textbook examples in the product. Demo cases stay only for testing; removed later.
- UI = TypeScript web workspace (web/src); engine stays Python (numpy/scipy); Streamlit app to be
  retired. Delivery = Windows installer (local Python server), not a browser/WebAssembly build.
- Steady-state (phasor) simulation repeated fast, not EMT waveforms; the app says so.

## DONE in v3.6 (Opus 5.5, 2026-11-10), branch v3.6 pushed
- Validation report (roadmap "alongside, early"): docs/VALIDATION.md made by
  tools/validation_report.py, GridLens vs MATPOWER on case9 ... case118, all to round-off.
  Not done: pandapower comparison (would need pandapower as a dev tool: ask first).
- Opus items still open: installer packaging (Windows installer, local Python server).
- CI's first runs (on v3.5) were red: "/" crashed with no web/dist (starlette checks the static
  dir; fixed in api/server.py `_Web.check_config`) and the golden snapshot was bit-exact (CI's CPU
  rounds one Gauss-Seidel value one bit apart; floats now match within 1e-12 relative,
  `ROUND_OFF` in tests/test_golden_api.py). Both fixed on v3.6; v3.5 stays red (never push to an
  older branch).
- Excel template DONE (user OK for openpyxl, 2026-11-10; committed on v3.6, no new branch): File >
  Excel template / Save as Excel / Open .xlsx. Details: AGENTS.md "Excel case template".
  Left out (offer, do not build unasked): the Day profile and solar curves as a sheet, results
  (bus voltages, flows, N-1 table) as extra sheets in the export, actual-unit header comments in
  the downloaded demo (it is per unit).

## DONE in v3.5 (Opus 5.5, 2026-11-10), branch v3.5 pushed
- CI on GitHub Actions (roadmap "alongside, early"): python tests + web build on every push, badge
  at the top of README. User, 2026-11-10: "keep committing, I wanna see a good commit history":
  small commits per step, as the commit rules below say. Bump the badge's ?branch= with the version.

## DONE in v3.4 (user's go 2026-11-10), branch v3.4 pushed
- Deleted case300, case1354pegase, case2383wp, their stored N-1 tables, tools/make_n1_reference.py,
  their reference_pf.json rows and the tests on them. Live gate now case118 (< 200 ms). 313 tests
  pass in about 60 s (was 92 s). Details: AGENTS.md "v3.4". Engine untouched.
- v3.1 and v3.2 were Fable 5.2 work; both are done.

## v3.0 = live mode (approved plan; done)
Full plan: /root/.claude/plans/continue-from-notes-md-matlab-bubbly-chipmunk.md (may be gone in a
new container; summary): branch v3.0 from v2.11, version 3.0. New `POST /api/loadflow` (`_prep`
+ `gridcore.loadflow` + flows + loading %, no N-1/P-V) in api/server.py; app.ts `live` +
`liveResult`, re-solve on every case change (one request in flight, latest wins, seq drops stale
answers); canvas.ts `<canvas>` overlay with flow dots (speed ~ |P| vs rating, direction = sign of
P_ij, only on-screen branches, paused when hidden, static arrows under prefers-reduced-motion),
red glow at >= 100 % loading (theme.css tokens only); toolbar Live + Pause toggles; Properties
sliders for load Pd / generator Pg (one undo step per drag). Gate: tests/test_live.py (equals
/api/study's res/flows on demos, 422 on bad data, case2383wp < 200 ms); slider -> redraw < 100 ms
on case118; >= 55 fps case118, >= 30 fps case2383wp (headless Chromium); walkthrough.py extended;
golden snapshots unchanged. Model: SPLIT (user, 2026-11-09). Part 1 = Fable 5.2: plan commits
1-6 (version bump, /api/loadflow + its test, live solve, stale-answer drop, flow-dot overlay).
Part 2 = Opus 5.5: commits 7-12 (overload glow, reduced-motion arrows, Live/Pause toggles,
sliders, walkthrough, notes). Fable stops after commit 6, pushes, updates this file and tells the
user: "Part 1 done: switch to Opus 5.5, /clear, say 'continue from NOTES.md'."

### v3.0 DONE (part 1 Fable, part 2 Opus, 2026-11-09), branch v3.0 pushed
Part 2 added: overload glow (red stroke + glow + red dots at >= 100 % of Rate), reduced-motion
arrows, Live / Pause toggles, title / status / workflow / hint say LIVE while live mode shows the
answer, Properties sliders (Pd; Pg on PV buses; one undo step per drag), walkthrough part 4,
AGENTS.md v3.0 section. Fixed on the way: the last dot frame stayed on screen when the dots went
away while the loop ran. Measured: slider step on case118 <= 84 ms (gate 100), 60 fps on case30
and case118 (gate 55). Part 1 details are in AGENTS.md "v3.0".
- User, 2026-11-09 (mid part 2): "ditch anything over 118 bus or anything over ieee standard
  around that number". Done for live mode: live_check.py and the walkthrough use case30 / case118
  only (the case2383wp fps gate is gone). ASKED, NOT ANSWERED YET: whether to also delete the
  bigger cases (case300, case1354pegase, case2383wp) and the tests built on them
  (test_reference.py rows, test_n1.py tables, test_live.py's case2383wp speed gate, the
  GRIDLENS_BIG test). Do not delete them without the user's yes.
- Next: roadmap item 1, trip + cascade (UI work; the user wants Fable for live UI work, see
  "Models" below: check with the user which model before starting).

## v3.1 = trip + cascade (roadmap item 1; done by Fable 5.2, 2026-11-09), branch v3.1 pushed
Click a breaker (small squares on every branch, or the Breaker button in Properties): the line
opens, and in live mode the overload relays act one after the other on the diagram: the branch
furthest above 100 % of its rating trips, the rest is solved again, until nothing is overloaded.
Dark buses (no path to a Slack, or voltage collapse) are grey; the chip above the hint says what
happened (Replay, Close all breakers); the outcome goes to Messages. Details: AGENTS.md "v3.1".
- Decisions made without asking (tell the user if they come up): relays act only while some
  breaker is open (with all closed, overloads only glow, as in v3.0); one trip per step, worst
  first; relay trips are shown, not written into the case (Close all breakers / Undo restore);
  no relay times, no generator MW limits, no load shedding (said in cascade.py's docstring).
- Example to show: tests/data/case30.m, breaker of line 10-22: 5 trips, 4 buses dark, 41.9 MW.
  case118 / case14 / case57 have no ratings in the MATPOWER files, so nothing cascades there
  until the user gives lines a Rate.
- 283 tests pass (+1 optional); walkthrough parts 1-5 and live_check (60 fps) pass.
- STILL NOT ANSWERED: delete the cases above 118 buses and their tests? (see v3.0 above). The
  user's "here" after /clear did not answer it. Do not delete without a yes.
- Next: roadmap item 2, the 24 h load + solar timeline scrubber (UI work: ask which model).
- Ideas left out of v3.1 on purpose (offer, do not build unasked): relay time delays /
  inverse-time curves, generator trips and MW limits, under-frequency load shedding, a cascade
  table view (step, branch, loading, lost MW) with CSV export.

## v3.2 = 24 h load + solar timeline (roadmap item 2; DONE by Fable 5.2, 2026-11-10), branch v3.2 pushed
Day toggle in the toolbar (needs Live): a bar under the diagram with Play, the clock, Load / Solar /
Slack / Losses in MW and a strip chart of the day; drag along the chart to move the clock and the
diagram shows the load flow of that moment. Solar tool (S) puts panels on a bus (bus column Solar =
peak). Data tables have Solar and Day profile tabs. Details: AGENTS.md "v3.2".
- Model: the case as entered = evening peak (19:00, loads 100 %, no sun). 24 hourly load and sun
  shares, straight line between hours; generators stay as set, the Slack covers the rest (it goes
  negative at night on case30: the bar says so). Run / the full study stay on the case as entered.
- Decisions made without asking (tell the user if they come up): Day opens at 19:00 so nothing
  jumps; adding solar does not make Run's results stale (Run ignores solar); the solar symbol hangs
  from the right end of the bar, below (left-above is where the bus label is); the diagram is not
  refitted when the bar appears (press Fit); a bad Day profile cell (text, negative) is put back.
- Example to show: tests/data/case30.m, Day on: red marks on the chart around 17:00-21:00 (one line
  at 109 %); Solar tool on bus 8, drag to 12:00: solar 20 MW, losses 2.4 -> 1.6 MW. With the breaker
  of line 10-22 open: 5 trips at 19:00, none at 03:00.
- 317 tests pass (+1 optional); walkthrough parts 1-6 and live_check (60 fps) pass.
- Ideas left out on purpose (offer, do not build unasked): different profiles per bus (homes /
  industry), wind, a battery (needs state carried between hours), cloudy-day presets, generator
  dispatch following the load, a table / CSV export of the day's rows, weekday vs weekend.
- (done in v3.3) roadmap item 3, tap changers + switched banks (Opus 5.5, user's go 2026-11-10).

## v3.3 = tap changers (ULTC) + switched banks (roadmap item 3; DONE by Opus 5.5, 2026-11-10), branch v3.3 pushed
A transformer's Properties have a Tap changer group: pick which end it holds and the target V; in
live mode the tap steps (0.9 to 1.1, 0.625 % a step) until that bus is within 0.01 pu, and the
diagram shows an arrow across the transformer and "tap 0.956". The Capacitor tool (C) puts a
switched bank on a PQ bus (0.2 pu in 4 steps): in below 0.98 pu, out above 1.02 pu, "C 1/4" on the
diagram. Run holds them where they settled for N-1 and the P-V curve. Details: AGENTS.md "v3.3".
- Decisions made without asking (tell the user if they come up): every solve starts from the case
  as entered (tap as given, banks out); a tap may only hold one of its own two buses and only a PQ
  bus (a generator already holds the others: a problem, not a silent no-op); banks act on PQ buses
  only; tap range / step / band and bank steps / band are fixed constants in controls.py, not
  per-element columns; Run (study, N-1, P-V) and the cascade use them too (the cascade carries the
  tap positions from one trip to the next); control moves are not written into the case (like relay
  trips) and are not logged to Messages (live answers come on every edit), Properties shows them.
- Example to show: tests/data/case30.m, branch 27-30 -> Kind trafo, Holds bus 30: tap 0.9563
  (step -7), bus 30 0.968 -> 0.996 pu. Capacitor on bus 26: 1 of 4 steps, 0.972 -> 0.999 pu.
- 328 tests pass (+1 optional); walkthrough parts 1-7 and live_check (60 fps) pass, EXCEPT the
  case118 slider gate (100 ms max per step): 112-146 ms here, but v3.2 itself measured 96-118 ms in
  this same container (median 78-97 ms for both, server load flow 26 ms for both): the container is
  slower than the one that measured 84 ms, not a v3.3 regression. Re-check on a quieter machine.
- Ideas left out on purpose (offer, do not build unasked): per-element tap range / step / time
  delay columns, phase-shifter angle control (MW flow), generator remote voltage control, a
  controls log page, SVC / STATCOM (continuous Q), taps that also act in the N-1 table.
- (done in v3.6) roadmap item 4, IEC 60909 short circuit on a sparse LU (Fable 5.2).

## Roadmap after v3.0 (user's picks, 2026-11-09), one version each, roughly in this order
1. (done in v3.1) Trip + cascade: click a breaker, overloads trip in turn, animated. [core cos]
2. (done in v3.2) 24 h load + solar timeline scrubber (quasi-static time series). [core cos]
3. (done in v3.3) Tap changers (ULTC) + switched shunts (controls outer loop). [core cos]
4. (done in v3.6) Short circuit to IEC 60909 on a sparse LU. [core cos, CERN/DESY]
5. (done in v3.6) Induction motor starting (voltage dip). [core cos, CERN/DESY cryo compressors]
6. (done in v3.6) Harmonics / power quality (harmonic load flow from converter loads). [CERN/DESY]
7. (done in v3.6) Power converters / HVDC links. [CERN/DESY, HVDC firms]
8. (done in v3.6) Cables + UPS / backup supply (reliability). [CERN/DESY]
Alongside, early: CI on GitHub Actions with a test badge, and a validation report (GridLens vs
MATPOWER / pandapower error tables). File formats: Excel input template first (user: "for now
excel"); PSS/E RAW / CIM later only if asked.
- Models: Fable 5.2 for the hardest numerics (marked above). For UI work (live mode, cascade
  animation, timeline) the user wants Fable too; how much is open (see v3.0 above). Opus 5.5 /
  Sonnet 5.5 for the rest (CI, validation report, Excel template, docs, installer packaging).
  Fable uses usage fast: quick tests per commit, full suite only before a push.
- HANDOFF RULE (user, 2026-11-09): a session on Opus/Sonnet must NOT start a package marked
  "-> Fable 5.2". When the next package is one, finish and push the current version, update this
  file, then STOP and tell the user plainly: "Next is <package>: switch the model to Fable 5.2,
  /clear, and say 'continue from NOTES.md'." Likewise, a Fable session that finishes its package
  tells the user to switch back to Opus/Sonnet for the next one.
- Commits (recruiters read the history): commit after every small step that works, many small
  commits per version. Messages read like the user wrote them: short, lower-case imperative,
  plain words, no AI tone, no emoji, no bullet essays, e.g. "add raw v33 bus section reader",
  "fix tap ratio sign on raw import", "n1: skip base-case violations". Keep the attribution
  trailer the session asks for.
- Commits cost almost nothing in usage. What costs is testing per commit: before each commit run
  only the tests for the files touched (`pytest tests/test_x.py -q`); run the full suite (81 s)
  once per work package and before every push.

## Open from 2026-11-09 (not done yet)
- Workbook update the user asked for: rename to GridLens-Worked-Calculations.xlsx; author Krishna
  Kotikalapudi, roll number 24bel0022; drop every "v2.10" mention; use cases up to IEEE 118 only
  (no 300-bus or bigger); add a Hadi Saadat worked example (6.7 / 6.9 data) next to the 5-bus
  and IEEE 14 demos, with manual calculations and proper sub/superscripts. The generator scripts
  (wb/make_workbook.py, wb/content.py, wb/fix_links.py, wb/refs.json) lived in the old session's
  scratchpad and may be gone: if so, rebuild from the PDF report's content (same author details).
- Benchmark scripts for the plan's section 2 were scratchpad-only too (bench.py, bench_lf.py);
  the numbers are in docs/ENGINEERING-PLAN.md section 2.

## Parked: MATLAB power-flow GUI (asked 2026-10-26, not started)
WHERE: the separate repo haki-overflow/PowerGUI (user, 2026-10-26: "use the powergui repo"), not
GridLens. It was empty on 2026-10-26 (public). Add it with add_repo (owner haki-overflow, repo
PowerGUI, access push) and clone it to /home/user/powergui. On 2026-10-26 pushes to it were
REFUSED: the Claude GitHub App is not installed on PowerGUI. The user must install it
(https://github.com/apps/claude/installations/select_target, pick PowerGUI) or reconnect GitHub
(claude.ai settings > connectors); check push access before writing much, and say so plainly.
Give PowerGUI its own README.md and NOTES.md once it can be pushed; until then this file is the
record. Versions there: ask (default: first version on branch v1.0 from main, then +0.1 per
change, as in GridLens).
The user wants "a GUI for power flow in MATLAB": like GridLens in purpose, not a copy. Leave out
what MATLAB / MATPOWER already has and what is not needed there (no circuit diagram, drawing
tools, undo, layout, workspace shell, jobs API).
- Engine: MATPOWER (free): loadcase, runpf (ppoption PF_ALG: NR, FD XB / BX, GS; ENFORCE_Q_LIMS),
  rundcpf, runcpf (continuation power flow with Q limits, better than GridLens's P-V stepping),
  makePTDF / makeLODF, find_islands / extract_islands, cdf2mpc. Check `exist('runpf')`; MATPOWER
  installs with install_matpower.
- Write: Case tab (open a MATPOWER .m, settings: method, tolerance, base MVA, Vmin / Vmax, Q
  limits; editable bus / branch uitables), Load flow tab (bus and branch results with violations
  highlighted (uistyle), voltage profile plot, losses, slack P), N-1 tab (GridLens's table:
  Outage, Status OK / ISLANDED / FAILED, Violations, Min V, At bus, Loss, Overloads, Lost load,
  Buses cut off, same ranking; uiprogressdlg with Cancel; warm start from the base case and
  islands found up front, as n1.py does, else a plain runpf loop takes minutes on case2383wp),
  P-V tab (runcpf wrapper, nose plot), Faults tab (3-phase fault levels from the sparse Ybus and
  generator X''d, per-bus kA; MATPOWER has no short circuit), Export (writetable CSV / xlsx, text
  report). About 1,000-1,500 lines.
- Shape: plain .m files with programmatic uifigure (App Designer .mlapp is binary, cannot be
  written as text): powergui.m (entry), a +powergui package (loadflow, n1, pvcurve, faults,
  report), tests/ with matlab.unittest checking numbers against GridLens's
  tests/data/reference_pf.json and tests/data/n1_case300.csv.gz (copy them into PowerGUI's
  tests/data; gunzip the csv first). The MATPOWER case files are in GridLens tests/data too.
- No MATLAB or Octave in the container: the code is written untested; the user runs it and
  pastes errors (expect 2-3 rounds). Keep functions small, avoid features newer than R2020b
  (uifigure, uitable, uistyle, uiprogressdlg, tiledlayout are older than that).
- Open questions (asked, not answered yet): which MATLAB release and is MATPOWER installed;
  MATLAB only or Octave too (Octave has no uifigure: classic figure / uicontrol / uitable
  instead, plainer). (Answered: the separate PowerGUI repo, not a GridLens folder.) GridLens's
  open-source-only rule (Hacktoberfest) does not bind PowerGUI unless the user says so.
- Default if the user says "just go": MATLAB R2020b+ with MATPOWER 7+, uifigure, in PowerGUI.

## Summary of the 2026-10-22..26 session (v2.7 -> v2.10)
- v2.7 teaching size limit (Gauss-Seidel, Show working only up to 30 buses).
- v2.8 background jobs: jobs.py, /api/jobs (study and layout kinds, progress, cancel), web Run ->
  Stop with "Line outages (N-1): n of 2,896 · about t left", layout chip on the canvas.
- v2.9 fast exact N-1 (n1.py): case2383wp 2,896 outages in ~20 s (was 166 s), with Q limits 36 s
  (was 58 min); whole study 23 s; same table as studies.contingency. Phase 2 N-1 gate passed.
- v2.10 fast layout: case2383wp diagram in ~12 s (was 2.5 min), reproducible on every machine.
- 257 tests (+1 optional with GRIDLENS_BIG=1). Branches v2.7 ... v2.10 pushed.
- Phase 2 still open: IEC 60909 short circuit (the other half of the phase 2 gate), continuation
  power flow, generator outages in N-1 (see "Next" below). Paused for the MATLAB GUI.
- The user's own machine: an old checkout on branch v1.0 with the v2.10 clone nested inside it
  (GridLens/GridLens); run ./run_workspace.sh from the inner folder (needs Node 18+). Single-branch
  clone: git clone --branch v2.10 --single-branch https://github.com/haki-overflow/GridLens.git

## Rules from the user
- Branches (user, 2026-11-10, replaces the old rule): NO new branch per change. Keep committing on
  the current branch (v3.6 since 2026-11-10) and push it. Versions up to v3.6 each had their own
  branch (v2.0 ... v3.6); never push to those older ones. The app version stays 3.6 until the user
  says otherwise (web/package.json, api/server.py, web/src/shell.ts, README badge ?branch=).
- Work autonomously, small commits, push after each; tell the user briefly what changed.
- Keep the theme.css palette exactly as is. Ask before any new dependency.
- scipy is in (v2.1: requirements.txt, AGENTS.md dependency list).
- Golden snapshots (2026-10-22, standing OK for phase 1 engine steps): regenerate them
  (GOLDEN_WRITE=1 pytest tests/test_golden_api.py tests/test_core.py) once every result matches the
  old snapshot within 1e-9; put the largest difference in the commit message and tell the user.
  Per-iteration mismatches (hist) can move more when the old method was less exact (v2.1: 2.1e-9,
  the old numerical Jacobian; the new value matched the analytical trace to 6e-15): say so.
  Intended changes (user, 2026-10-22, standing): regenerate the snapshots without asking when a
  change moves results on purpose, after a diff shows only the intended values changed; say
  exactly what changed in the commit message and the TL;DR (as in v2.5, the IEEE 14 7-8 row).
- tools/reference_pf.py (PYPOWER, dev tool only, not a dependency) stays: user OK 2026-10-22.
- The user wants short TL;DRs as work progresses.
- If context gets above ~90% (user, 2026-10-22), update this file and tell the user to /clear;
  the next session continues from here.
- No agents or workflows unless the user asks (2026-10-22: max-effort agents used up the user's
  usage limit twice; "its eating my tokens"). Work inline. Ultracode may still show as on: ignore
  its fan-out default for this user.

## State
- v1.6 is done (any-case input, imports, islands, fallback, Falstad-style plan).
- v2.0: version 2.0, docs/design-v2.md, this file.
- v2.1: sparse Ybus (solver.ybus_sparse) and sparse Newton-Raphson with the analytical Jacobian
  (solver._jacobian fills a fixed pattern; splu). case2383wp 49 ms, case1354pegase 37 ms, case118
  7 ms, 5-bus 4.6 ms (v2.0: 47.5 s, 12.5 s, 0.1 s, 6.3 ms). Results within 1.2e-12 of v2.0.
  139 tests pass (tests/test_engine.py is new).
- v2.2: sparse Fast Decoupled (B', B'' factorised once; case2383wp 33 ms, 17 its; results within
  4e-13 of v2.1) and solver.dc_loadflow (MATPOWER makeBdc model; case2383wp 9 ms). DC matches
  PYPOWER rundcpf to 1e-11 on case9..case2383wp; AC NR matches PYPOWER runpf to round-off on
  case9, 14, 30, 118, 1354pegase. 146 tests pass.
- Found: case300 and case2383wp differ from MATPOWER by up to 6e-5 pu because of known issue 7
  (tapped branches with B != 0, here negative B: MATPOWER Yff = (y + jB/2)/a^2, GridLens
  y/a^2 + jB/2). Fix it in the reference-suite step: branch_y, branch_admittances and
  working.ybus_parts ("charging jB/2/a^2" at the From side when tapped). No preset has such a
  branch, so the golden snapshots do not move.
- Cross-check tool (scratch only, not a dependency): pip install --target <dir> pypower, then
  pypower.api rundcpf / runpf on a ppc built from the same .m text (formats._matrix).
- v2.3: only R = X = 0 (in service) is refused; negative X and X = 0 with R > 0 are accepted.
  FD raises LinAlgError for X = 0 (fallback -> NR; method comparison shows FD not converged),
  DC and the FD trace raise ValueError, a zero sequence reactance is a plain error. case300 now
  loads and solves (NR 5 its, 15 ms; FD 15 its). tests/data/case300.m added. 151 tests pass.
- Seen on case300: Gauss-Seidel does not converge in 5000 sweeps and takes 18 s; run_study's
  3-method check runs it on every study. Phase 2 item (with "hide Show working above 30 buses").
- case300.m stored Vm/Va are not MATPOWER's runpf answer (up to 9.8 deg away): for the reference
  suite use runpf values (PYPOWER runpf gives MATPOWER's algorithm), not the stored ones.

- v2.4: model.py (element model: bus / branch / gen / load / shunt tables, stable ids, MW / MVAr),
  from_tables / to_tables, results keyed by id with MATPOWER's generator sharing (matches PYPOWER
  runpf to 1e-11 on case24_ieee_rts, 33 units); formats.read_matpower_model keeps every
  generator and read_matpower now goes through it (v1 output identical on all 7 cases, and
  case2383wp reads in 0.09 s instead of 0.6 s); gridcore.solve_case(case). tests/test_model.py,
  tests/data/case24_ieee_rts.m. 162 tests pass. API and web still use the v1 tables.
- Later (phase 3/4): API and web on the model; validation messages by id / bus number (prep_case
  still says "bus rows", e.g. outage messages on imported cases name rows, not file numbers);
  readers for CDF / CSV straight to the model.

- v2.5: N-1 and the P-V curve use generator Q limits when qlim is on; an outage that cuts buses
  off from every Slack solves the rest (Status ISLANDED, Lost load (MW), Buses cut off), also in
  /api/outage and the canvas (greyed buses, chip). Golden snapshots: only the IEEE 14 7-8 row
  changed (FAILED -> ISLANDED, 0 MW lost: bus 8 is a synchronous condenser); regenerated as a
  planned change and reported to the user. 165 tests pass.

- v2.6: MATPOWER's transformer model (From-side charging behind the tap) and the reference
  suite: tests/test_reference.py, ten MATPOWER cases (case9 ... case2383wp, .m files in
  tests/data) against tests/data/reference_pf.json (PYPOWER runpf / rundcpf; tools/reference_pf.py,
  dev tool only). All match to round-off; gate passed (case2383wp NR 0.07 s). 196 tests pass.

- v2.7: teaching size TEACH_MAX = 30 buses (GS skipped in the method check, Show working refused,
  no dense Zbus in /api/fault above it). 198 tests. Review workflow ran on the diff (fixes follow).
- v2.8: background jobs (jobs.py; /api/jobs start / poll / cancel; kinds "study" and "layout",
  one at a time per kind, kinds in parallel; web: Run becomes Stop with stage, count and time left,
  layout chip on the canvas). The v2.8 review found and fixed: a finished study could be pruned
  before its result was fetched (KEEP counted live jobs), a layout job replaced before its id
  was known kept running, and tests that did not prove Stop reaches the work.
- v2.9: fast exact N-1 (n1.py). Phase 2 gate passed: all 2,896 outages of case2383wp in about 20 s
  (166 s before), 37 s with Q limits (58 min before); the whole study on case2383wp 23 s as a
  job. Same table as studies.contingency (kept as the plain definition and the test oracle):
  tests/test_n1.py (live on small cases and edge cases, stored tables tests/data/n1_*.csv.gz made
  by tools/make_n1_reference.py, the gate). 252 tests (+1 with GRIDLENS_BIG=1). Design: three
  prototypes were planned (lean Newton, factorisation reuse, DC screening + process pool); the
  lean one (base factors for the first step + chord, one kept ordering) already passed the gate
  by 6x with identical tables, so the others were not built. A process pool would add little and
  is awkward inside the server (fork from a thread).
- v2.10: fast layout, same algorithm: case2383wp 12 s in the server (2.5 min before), 1354pegase
  4 s. Positions differ from v2.9, which itself was not reproducible (every bus moved with the
  BLAS thread count); a fixed nudge makes v2.10 reproducible across BLAS set-ups. 257 tests.
  Still slow-ish: 300 dense SMACOF steps at ~35 ms; a sparse stress layout (pivot MDS, stress on
  near pairs only) would be faster but draws differently: ask first.
- Version numbering: the user did not choose between v3.0 and v2.10 after v2.9; v2.10 was used
  (the major number follows the v2 design). Rename the branch if the user prefers v3.0.

## Next: Phase 2, studies and jobs (docs/design-v2.md; one version bump per change, v2.7 on)
Gate: all 2,896 branch outages of case2383wp in under 2 min (passed in v2.9); IEC TR 60909-4 examples match.
Suggested order:
1. (done in v2.7) Teaching methods only up to 30 buses: Gauss-Seidel and Show working.
2. (done in v2.8) Jobs: long studies (N-1, P-V) as background jobs with progress and cancel
   (polling; web progress instead of a frozen Run). Layout progress too.
3. (done in v2.9) Fast N-1. Still open: generator outages; transformers as their own kind (now lines
   with Kind trafo in the same table).
4. Continuation power flow with Q limits (PV / QV curves); check the noses of IEEE 14 / 118.
5. IEC 60909 short circuit on the sparse Ybus (sparse LU, not inv): all buses < 1 s on
   case2383wp; IEC TR 60909-4 examples.
Open items seen in phase 1: validation and outage messages name bus rows, not file bus numbers
(imported cases); the API and web still use the v1 tables (move to model.Case in phase 3).

## Useful
- MATPOWER cases: https://raw.githubusercontent.com/MATPOWER/matpower/master/data/<case>.m
  (case9, case14, case30, case118 already in tests/data).
- Browser checks: python tools/walkthrough.py, CHROME=/opt/pw-browsers/chromium-1194/chrome-linux/chrome
  python tools/shots.py http://localhost:8000 - <out dir>. Restart ./run_workspace.sh after Python changes.
