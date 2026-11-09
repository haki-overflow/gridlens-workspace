# Notes for the next session (v3.0 part 1 done; next: v3.0 part 2 on Opus 5.5)

Read first: this file, then AGENTS.md. docs/ENGINEERING-PLAN.md (Claude Doc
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

## Start here: v3.0 = live mode (approved plan; part 1 coded, part 2 open)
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

### v3.0 part 1 DONE (Fable, 2026-11-09), branch v3.0 pushed. NEXT: part 2 on Opus 5.5
Part 2 = plan commits 7-12: overload glow, reduced-motion arrows, Live / Pause toggles, sliders,
walkthrough, notes + AGENTS.md (AGENTS.md has NO v3.0 section yet: write it from this block).
What part 1 built (271 tests pass, walkthrough.py clean, npm run build clean):
- `POST /api/loadflow` (api/server.py): res, flows, ok, iterations, base, loss_mw, loading (% of
  Rate per branch in flows order, null without a Rate) = /api/study's numbers. Bad data 422;
  with `?soft=true` 200 {problems, notes} (the web uses it: a browser logs every 4xx, and
  walkthrough.py fails on console errors). Returns a ready JSONResponse (skips FastAPI's encoder).
  Speed: prep_case zero-impedance check vectorised, schema.to_json column-wise (`_column`):
  case2383wp ~105 ms per request (was 339). tests/test_live.py (14 tests, gate < 200 ms).
- app.ts "live" section: `State.live` (default true, no UI yet); the answer is NOT in State:
  `liveAnswer()` / `onLive(fn)` (like onJob), so an answer repaints only the diagram and is not
  saved to localStorage. `wantLive()` runs after every setState and asks only when the case
  object changed and its caseSig differs; one request in flight (`call`, no busy bar), edits
  meanwhile collapse into one follow-up; `liveGen` drops answers on their way when the case is
  replaced (any `results: null` patch: new case, import, Reset) or live goes off.
- canvas.ts: draw() uses the live answer when its res / flows row counts match the case and it
  converged (limits from c.settings.vmin / vmax, base from the answer), else the fresh Run
  results; an outage view still wins. An older answer stays on screen until the next one lands
  (so a drag on a big case updates at the solve rate instead of blanking). `.live-warn` chip when
  the live load flow does not converge. `flowDots(wrap)` = the `<canvas class="flow-dots">`
  overlay: draw() passes `dotPaths(...)` (on-screen branches as pixel polylines in flow
  direction, speed = DOT_SLOW + DOT_SPEED * share, share = |P| base / Rate or |P| / max |P|);
  the loop only advances per-branch phase and paints; stops when nothing to show, tab hidden,
  document hidden (wrap.offsetParent null) or prefers-reduced-motion (one still frame; part 2
  swaps that for arrows). Dot colour --c1. Dots show whenever live is on; the Flows button is
  still only the MW labels.
- tools/live_check.py: dots drawn and moving, fps gate. Measured: case118 60 fps, case2383wp 59
  fps fitted (gates 55 / 30), headless Chromium.
Left for part 2 to decide / do: `loading` is delivered but not drawn yet (glow at >= 100 %);
the title bar, workflow panel and "Press Run (F5)" strip still say NOT SOLVED while live mode
shows voltages (say "Live" there, or leave Run wording for the full study); Pause should stop
the loop in flowDots (add a flag to `moving()`); the slider gate (< 100 ms per step on case118)
is not measured yet; the Properties panel repaints on every setState, so a slider must not be
rebuilt mid-drag.

## Roadmap after v3.0 (user's picks, 2026-11-09), one version each, roughly in this order
1. Trip + cascade: click a breaker, overloads trip in turn, animated. [core cos]
2. 24 h load + solar timeline scrubber (quasi-static time series). [core cos]
3. Tap changers (ULTC) + switched shunts (controls outer loop). [core cos]
4. Short circuit to IEC 60909 on a sparse LU. [core cos, CERN/DESY] -> Fable 5.2
5. Induction motor starting (voltage dip). [core cos, CERN/DESY cryo compressors]
6. Harmonics / power quality (harmonic load flow from converter loads). [CERN/DESY] -> Fable 5.2
7. Power converters / HVDC links. [CERN/DESY, HVDC firms] -> Fable 5.2 for the AC/DC solve
8. Cables + UPS / backup supply (reliability). [CERN/DESY]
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
- Versions: every change bumps the version by 0.1 and gets its own branch from the previous one:
  v2.0 -> v2.1 -> v2.2 ... Bump web/package.json, api/server.py (FastAPI version) and the brand
  label in web/src/shell.ts. Never push to an older branch.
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
