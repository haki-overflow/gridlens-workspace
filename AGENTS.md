# Power System Analysis (load flow, N-1, short circuit, AI report)

## What this project does
Python tool that solves an N-bus power system and produces:
1. **Data**: bus voltages/angles, line flows, losses, N-1 contingency table, fault table (all exportable as CSV).
2. **Matplotlib figures**: network diagram colored by bus voltage, voltage profile, post-fault voltages, convergence history, method comparison.
3. **A written report**: the solver computes everything, a local open-weight LLM (Gemma via LM Studio) only explains the results in plain English.

Built for Hacktoberfest, so everything must use open-weight models and open-source libraries only.

## Golden rules
- **The solver does all the math. The LLM never computes or invents numbers.** The report prompt may only use numbers passed in the summary.
- All quantities are **per unit**. Base MVA is a setting. Line `B` = total line charging susceptance (split B/2 at each end; on a tapped branch the From half sits behind the tap, Yff = (y + jB/2)/a², as in MATPOWER, since v2.6).
- Do NOT change solver logic unless explicitly asked. Refactors are move-only; verify with a comparison script that old and new outputs match exactly.
- Keep code short and readable. Small functions, one job per module, easy to debug.
- Use only: numpy, scipy (sparse matrices, v2 engine), pandas, matplotlib, plotly, streamlit, requests, pytest, fastapi, httpx, uvicorn. Ask before adding a dependency.
- Fix bugs in the module that owns them. Do not patch around them in callers.

## Layout (v1.3: few files, each with one job)
```
solver.py      METHODS, build_ybus (dense, for teaching), branch_admittances,
               ybus_sparse (the engine's Ybus), newton_raphson and
               fast_decoupled (sparse), gauss_seidel (dense), solve_loadflow,
               branch_flows; dc_model, dc_loadflow; solve_with_qlimits
               (PV -> PQ switching)
studies.py     contingency (N-1), outage (one line out) / solve_supplied (buses
               cut off from every Slack left out), pv_curve (load scaling to the
               nose), fault_analysis (3-phase, Zbus)
working.py     ybus_parts, gauss_seidel_trace (alpha), newton_trace (analytical
               J1..J4), fast_decoupled_trace, results_tables, answer_text
topics.py      textbook calculators: symcomp (phase <-> sequence), tline (ABCD),
               seqfaults (sequence networks, 3-phase / SLG / LL / DLG), dispatch
               (economic dispatch), units (real units -> per unit)
gridcore.py    prep_case (validation, islands), loadflow (fallback chain,
               failure_hint), run_study, solve_case (load flow on a
               model.Case, results by element ID), outage, line_loading; the
               CASES examples; ai_report / lm_models (LM Studio). No
               Streamlit; used by app.py and the API
cascade.py     trip + cascade (v3.1): steady (every part with a Slack solved,
               the rest dark), cascade (worst overload trips, solve again)
n1.py          fast exact N-1 (v2.9): contingency(...) = studies.contingency's table,
               set up once per case (Grid, Jacobian, cut_sets); run_study uses it
jobs.py        background jobs (v2.8): start(kind, work) runs work(progress) on
               its own thread (one job per kind at a time, oldest first),
               get / cancel / listing; Cancelled (a BaseException). No maths
model.py       element model (v2.4): Case with bus / branch / gen / load / shunt
               tables and stable ids; from_tables / to_tables (v1 per-unit
               tables), results (keyed by id), to_dict / from_dict
formats.py     case file readers: MATPOWER .m (read_matpower_model -> model.Case,
               read_matpower -> v1 tables via model.to_tables), IEEE common data
               format, CSV templates -> GridLens case (per unit, bus rows, file
               numbers in Num)
figures.py     palette from theme.css, matplotlib / Plotly styles, matplotlib
               charts, the interactive one-line diagram (layout, routing, hover).
               No Streamlit (the API imports it)
ui.py          Streamlit helpers and pages: HTML helpers, editable tables,
               Problem input, textbook topic pages, worked-solution pages
app.py         Streamlit GUI (main): pages, modes, inputs, cached studies
theme.css      all colours/sizes as CSS variables (single KiCad-style dark theme)
api/           FastAPI server (server.py endpoints, schema.py JSON helpers);
               run_api.sh, docs at http://localhost:8000/docs
web/           PSCAD-style workspace (Vite + TypeScript + D3), 8 files in
               src/ (see "Workspace UI"); run_workspace.sh serves it on :8000
tools/         names.py (proves a merge lost nothing), check_contrast.py,
               sync_tokens.py, shots.py
legacy/        power_flow_methods.py + check_refactor.py: the pre-refactor
               baseline, kept for reference only (not part of the app)
tests/         pytest suite (run: venv/bin/python -m pytest)
```
Where to find things: one job per file, banner comments (`# ====`, `// ----`)
mark the sections inside it in the order of the small files they replaced.
New study maths goes in its own module next to the existing ones (never inside
`solver.py`), with a page module for the UI and tests that tie it back to the
solver where they overlap.
The original single-file version lives in `legacy/power_flow_methods.py`.

## Data model
- **Bus DataFrame** columns: `Type` (Slack/PV/PQ), `V`, `Pg`, `Qg`, `Pd`, `Qd`, `Bs` (shunt susceptance). Optional: `Gs` (shunt conductance, in the Ybus), `Va` (deg: the Slack's reference angle and the set-point start), `Qmin`, `Qmax` (pu generator Q limits), `kV` (base kV), `Num`, `Name` (labels; lines still refer to bus rows 1..N), `x`, `y` (diagram position).
- Case setting `units`: "pu" (default) or "actual" (MW, MVAr, kV, ohm, uS); `topics.case_to_pu` converts per bus base kV inside prep_case, so everything after prep_case is per unit.
- **Problem input tables** (real units) are defined in the `topics.py` units section; `units.to_pu` returns the bus/line DataFrames above plus `kv`, `zones`, `table`.
- **Sequence data** (`topics.py`, sequence-fault section): gens `Bus, X1, X2, X0, Xn, Conn`; branches `From, To, Kind, X1, X2, X0, Conn From, Conn To`.
- **Line DataFrame** columns: `From`, `To` (1-based bus rows), `R`, `X`, `B`, `Tap` (off-nominal ratio, 1 = none). Optional: `Shift` (deg, phase shifter at the From side, t = a e^{j shift}), `Rate` (MVA, 0 = none), `InService` (0 = out: stays in the table, no flow, skipped by N-1), `Kind` ("line" / "trafo", drawing only). `solver.branch_y` gives a branch's four admittances; with Shift = 0 it is exactly the old tap model.
- Islands: one Slack per island; prep_case names islands without one. The solver's Jacobian is block-diagonal across islands, so solve_loadflow needs only "at least one Slack".
- `solve_loadflow(bus, lines, method, tol, init="flat", damp=1.0, max_iter=None)` returns `(res, flows, ok, hist)` (init "setpoint" starts from V and Va; damp < 1 shortens Newton steps). The app calls `gridcore.loadflow`, which tries the chosen method first (identical when it converges) and then `ATTEMPTS`:
  - `res`: Bus, V (pu), Angle (deg), P_inj, Q_inj
  - `flows`: From, To, P_ij, Q_ij, P_ji, Q_ji, Loss_P, Loss_Q
  - `ok`: converged flag, `hist`: error per iteration (`len(hist) - 1` = iterations)

## Methods
- Newton-Raphson (v2.1: sparse, analytical Jacobian as MATPOWER's newtonpf, one sparse LU per iteration; `working.newton_trace` shows the same steps with dense J1..J4)
- Fast Decoupled (XB version: B' from series X, B'' from Ybus imaginary part; v2.2: sparse, each factorised once)
- Gauss-Seidel (PV buses: Q recomputed each sweep, |V| held at setpoint; dense, for teaching)
- DC load flow (v2.2, `solver.dc_loadflow`, not in `METHODS`): MATPOWER's makeBdc model (b = 1/(X a), phase shifts as injections, Gs as load at V = 1), one sparse solve; same return shape as `solve_loadflow` with V = 1, Q = 0 and no losses. For phase 2 screening (PTDF, LODF); not in the UI yet.

## Run
```
pip install -r requirements.txt
streamlit run app.py
```
LM Studio is only needed for the AI report: Developer tab, load Gemma, Start Server (port 1234). The app lists loaded models from `http://127.0.0.1:1234/v1/models`; no model id is hardcoded.

## Report generation
- Summary string is built from solver results (bus table, total loss in MW, voltage limits, worst N-1 outages) and sent to `/chat/completions`.
- Prompt must say: use ONLY the given numbers.
- Output should include: voltage violations, losses, worst contingencies, practical suggestions.
- Handle LM Studio errors clearly (wrong model id vs server unreachable are different errors).

## Known issues / planned fixes (do as separate changes, not mixed into refactors)
1. (fixed in v1.6) Gauss-Seidel now honours `tol` in `solve_loadflow`, so the method comparison is fair.
2. (fixed in v1.3) `ai_report` now raises on HTTP errors.
3. (fixed in v1.6) Fault kA uses each bus's own base kV where the case has one (the input is the default for the rest).
4. (fixed in v2.1) Newton-Raphson uses the sparse analytical Jacobian: case2383wp solves in about 50 ms (47 s before). Results moved by at most 1.2e-12, and the golden snapshots were regenerated with the user's OK. The full study on big cases is still slow (N-1 and the P-V curve re-solve once per outage / step); that is phase 2. (Since v2.7 dense Gauss-Seidel is not run above 30 buses.)
7. (fixed in v2.6) A transformer's From-side charging now sits behind the tap, Yff = (y + jB/2)/a², as in MATPOWER (it only changes tapped branches with B ≠ 0: case300 and case2383wp have some; no preset does).
5. (fixed in v2.5) PV Q limits are optional (`solver.solve_with_qlimits`, default off); when on they apply to the main load flow, N-1 and the P-V curve (not to the 3-method check, which compares the methods).
6. Sequence networks are reactance-only; Δ-Y 30° phase shifts are not modelled.

## UI (app.py + ui.py + figures.py)
- Sidebar **Mode**: Quick (case source only), Standard (adds a collapsible **Study settings** group: method, base MVA, voltage limits), Advanced (adds tap / shunt / generator-Q-limit toggles and solver tolerance to it). Untouched fields use defaults. Base MVA is stored in `_base` (the widget is rebuilt from it), so Problem input can set it.
- `Tap` and `Bs` columns appear only when their Advanced toggles are on; `_prep` in `app.py` fills `Tap = 1`, `Bs = 0` and missing `B` before calling the solver, and warns when hidden non-default data exists.
- All studies (N-1, solver check, PV analysis, fault levels, study report) run on **Run study** (Dashboard, below the case tables) or **Re-run study** (header of every results page). The banner is drawn after the page runs and shows amber STALE when `_inputs_sig(cfg)` differs from the last run. Pages (st.navigation, grouped): Load flow (Dashboard, Problem input, Network diagram, Solver check), Worked solution (Ybus matrix, Iterations, Worked answer), Studies (Contingency N-1, PV analysis, Fault levels, Unsymmetrical faults, Economic dispatch), Calculators (Symmetrical components, Line parameters), Report (Study report, with the single "Download study report" button). Pages in `STANDALONE` need no solved case.
- `_study()` is `st.cache_data`-cached on case + settings; the last solved inputs and report sit in a `st.cache_resource` store so a page opened in a new browser tab shows results without a re-run.
- Optional bus CSV columns `x`, `y` (diagram units, y down; whole numbers = grid column/row) override the one-line layout; presets can carry `gridcore.COORDS`.
- Validation happens in `gridcore.prep_case` (`_prep` in app.py is a thin wrapper): friendly messages for slack count, lines to missing buses, zero impedance (R = X = 0 on a line in service; since v2.3 X < 0 and X = 0 with R > 0 are accepted), disconnected networks, non-numeric cells. Fix validation bugs in gridcore.py, not in `solver.py`.
- Everything lives in `st.session_state` under stable keys; table editor keys carry a version counter so preset/upload/column-toggle switches rebuild cleanly.
- Theme: dark only. Colours live in `theme.css` `:root`; `ui.py` injects it and `figures.py` sets matplotlib/Plotly styles from it; `.streamlit/config.toml` is `base = "dark"` with the same colours. One accent, `--accent` #3B82F6 (active page, primary buttons, selected options, focus); `--hazard` #F2B705 rules the header; red/amber only for violations and STALE. Run `tools/check_contrast.py` after colour changes (AA 4.5:1). Keep app.py free of styling.

## Testing
- `venv/bin/python -m pytest` (tests/; `GRIDLENS_BIG=1` adds the 37 s Q-limits N-1 of case2383wp): per unit, Q limits (identical results with no binding limit), Ybus terms and symmetry, analytical vs numerical Jacobian, sparse Ybus = dense Ybus and the sparse Jacobian vs central differences, FD ends where NR does, DC balance and islands (`test_engine.py`), DC closed forms (`test_textbook.py`), the MATPOWER reference suite (`test_reference.py`), every trace ends on the solver's answer, GS/NR/FD agree within 1e-4 pu, SLG = 3Vf/(Z1+Z2+Z0+3Zf) and LL/DLG boundary conditions, dispatch, ABCD reciprocity.
- Textbook worked examples go in `tests/test_textbook.py` with the book's data and its printed precision.
- After any refactor, run a comparison script that asserts old and new outputs match exactly.

## Models and tooling
- Coding agent: open-weight model via opencode (user's choice, e.g. DeepSeek).
- In-app report: local Gemma through LM Studio (OpenAI-compatible API).
- `opencode.json` is optional and only configures opencode itself. The app does not read it.

## Workspace UI (v1.4)
- `api/server.py` + `api/schema.py`: JSON endpoints over the existing modules (no maths in the API). `gridcore.py` holds the pure `prep_case`, `run_study`, `outage` that both the Streamlit app and the API call.
- `web/src/` (Vite + TypeScript + D3, no framework), 8 files in import order: `ui.ts` (DOM helpers, tables, icons, zip) -> `app.ts` (API, busy bar, router, project state in localStorage, actions) -> `charts.ts` (stackedPlot, phasorDiagram) -> `documents.ts` (document registry, study views, textbook wizard) -> `canvas.ts` (D3 diagram, layout from `/api/layout`) -> `panels.ts` (workflow list, property grid with Edit picker, collapsed message log) -> `shell.ts` (layout, splitters, tabs, toolbar, title/status bar) -> `main.ts` (entry). Lower files never import higher ones (no cycles).
- Colours come only from `web/src/tokens.css`, a copy of the `:root` block in `theme.css`; edit `theme.css` and run `python tools/sync_tokens.py` (a test fails if they differ).
- Bar positions are stored as bus columns `x`, `y` in raw diagram units that are never all whole numbers (`figures._xy_columns` reads whole numbers as grid cells). They are not part of the staleness check.
- No calculation code lives in `web/`: every number comes from the API.
- v1.4 navigation: six views (Network, Solve, Safety check, Short circuit, Show working, Tools) defined in `VIEWS` in `app.ts`, each with sub-tabs; routes are `#/view/sub` (old `#/doc/<id>` still works). A Start screen shows until an example/file/textbook case is chosen. Diagram options (Fit/Grid/Flows/Angles) sit on the diagram; File menu holds open/save/export. Jargon tooltips come from `GLOSSARY` in `ui.ts`.
- `python tools/walkthrough.py` (workspace running) walks every view like a new user and fails on console errors or page scroll.
- v1.5: Properties panel can add/delete buses and lines (deleting a bus drops its lines and renumbers); dispatch units and sequence data are editable in place (`rowEditor` in `documents.ts`); `tests/test_textbook.py` checks the solver against closed forms.
- v1.5 drawing: `canvas.ts` uses semantic zoom: the d3 zoom transform is stored, not put on a `<g>`; every point is drawn at `t.applyX/applyY` and redrawn once per animation frame, so strokes and text are CSS pixels (bar 5px, branch 1.5px, labels 12/11px) and stay sharp. Drags convert back with `t.invert()`. Do not reintroduce unit-sized fonts or strokes.
- Drawing tools on the canvas: Select (V), Bus (B), Line (L), Transformer (T, adds line column `Kind = "trafo"`, which prep_case passes through and the solver ignores), Generator (G), Load (D), Delete (Del); Esc = Select. The first canvas edit writes `x`, `y` to every bus. When `/api/validate` reports problems the canvas skips `/api/layout`, draws from `x`, `y` with simple connectors and shows a warning chip.
- Shared case actions live in `app.ts` (`addBus`, `addLine`, `delBus`, `delLine`, `editBus`, `editLine`, `newNetwork`); the canvas, Properties and Data tables all use them. Each `setState({case})` pushes one undo step (history of 50; a drag pushes once, on drag end); `undo`/`redo` (Ctrl+Z, Ctrl+Shift+Z / Ctrl+Y, toolbar buttons) swap the case without pushing.
- Network > Data tables (doc `case-tables` in `documents.ts`): bus and line tables built with `rowEditor` (index, select, numeric columns, cell/add/delete/paste callbacks); bad cells are marked from the `/api/validate` messages. `tools/walkthrough.py` also draws a network, solves it, edits Pd in the tables and zooms.

## v1.6: any case
- Golden rule for v1.6+: `tests/test_golden_api.py` snapshots every study endpoint on both examples (`tests/data/api_golden.json`); a change that moves a number must be an approved maths change, then `GOLDEN_WRITE=1 pytest tests/test_golden_api.py`. `tests/test_core.py` compares the old columns only (new columns are allowed).
- `/api/import` (formats.py) returns a case with taps and shunts on; the web File menu (New case..., Open or import a file..., Examples) replaces the toolbar example select; no example loads by itself.
- Web settings gain `init`, `fallback`, `freq`, `units` (Properties > Study settings / Advanced); web defaults have taps and shunts on (the API defaults stay off for the snapshots).
- Data tables: Buses / Branches / Generators / Loads / Shunts (`case-tables` in documents.ts); Generators, Loads and Shunts are views over bus rows (`busView`); headers carry units from `unitLabels`.
- Layout: `figures.layout` uses `_layered` up to `BIG` = 24 buses and `_stress_rows` (stress majorization on hop distances, rows of equal count, packed) with `_straight` branches above; the canvas writes only bus numbers when zoomed out and shrinks symbols (`symUnit` 8-60 px). A new case opens fitted when the fit keeps names readable (k >= `NAMES_K` 14 px per unit); a bigger one opens at `READ_K` (22) around its Slack bus, kept inside the drawing, with a "Showing n of N buses" chip that fits on click (Fit / Ctrl+0 always shows all).
- Chrome colours: selection is `--hdr` fill with an `--axis` border; Run is the only accent (`--sel` fill); blue (`--accent`) remains only for the selected element on the diagram.
- Messages: the log holds the current run only (cleared by Run, a new case, and the Clear button) and is not saved to localStorage.

## v2: engine (plan in docs/design-v2.md)
- Golden snapshots: standing OK from the user (2026-10-22) to regenerate them (`GOLDEN_WRITE=1` for `test_golden_api.py` and `test_core.py`) for phase 1 engine changes, after checking every result against the old snapshot within 1e-9; give the largest difference in the commit message.
- v2.1: `solver.ybus_sparse` builds Ybus as a scipy CSR array from `branch_admittances` (the vectorised `branch_y`, in-service rows only). `build_ybus` (dense, a Python loop) stays for the worked solution, the Ybus page and the Zbus fault study; `test_engine.py` checks that the two agree. `newton_raphson` works on the sparse Ybus: `_jacobian(Y, ang, mag)` fixes the sparse pattern once per solve and refills it on every iteration, and an exactly singular step raises `LinAlgError`, as numpy does. `branch_flows` computes every branch at once. Fast Decoupled is still dense (moving in v2.2); Gauss-Seidel stays dense (teaching only).
- v2.2: `fast_decoupled` takes the sparse Ybus and factorises B' (`_susceptance` of 1/X) and B'' (-Im Ybus) once with `_lu`; results within 4e-13 of v2.1, same iteration counts. `dc_loadflow` / `dc_model` (DC load flow, see Methods) match PYPOWER's rundcpf to 1e-11 on case9 to case2383wp. `_check` and `_va` hold the solvers' shared input checks and Slack angles.
- v2.3: `prep_case` refuses only in-service lines with R = X = 0 ("Series impedance must not be zero: ..."; the web marks R and X of such lines). Negative X (series capacitor, e.g. case300) and X = 0 with R > 0 are accepted. Fast Decoupled (B' = 1/X) raises `LinAlgError` for a line in service with X = 0, so `gridcore.loadflow` falls back to Newton-Raphson and `run_study`'s method comparison shows FD as not converged (Iterations, Loss, Min V empty); `working.fd_matrices` and `dc_loadflow` refuse X = 0 with a ValueError in plain words; `topics._y` refuses a zero sequence reactance. Fast decoupled methods assume X >> R and diverge on pure resistances, so no B' stand-in is used.
- v2.4: element model in `model.py`. A `Case` holds one DataFrame per element type (bus, branch, gen, load, shunt; columns in `model.COLUMNS`); every element has an `id` unique in the case. Bus ids are `bus<number>`; the others are numbered within their kind (`line3`, `trafo1`, `gen12`, `load4`, `shunt2`), and MATPOWER generators keep their file row (`gen<row>`). Bus numbers and names are labels; branches, generators, loads and shunts refer to bus ids. Powers are MW / MVAr, impedances per unit on the case base. A bus is Slack by its `slack` flag, PV when an in-service generator has a finite `vset`, else PQ (`model.bus_types`). Lines and transformers share the branch table (`kind`), so file order survives. `to_tables` makes the v1 tables (generators, loads and shunts summed per bus in table order with `np.bincount`, so the MATPOWER path reproduces the old reader bit for bit); `from_tables` goes the other way (MW <-> per unit can move the last bit). `model.results` keys a load flow by id and shares each Slack / PV bus's generation like MATPOWER's pfsoln (Q in proportion to the Q ranges, equally when a limit is missing; the Slack's first generator takes the P balance): matches PYPOWER runpf to 1e-11 on case24_ieee_rts (up to 6 units per bus). `gridcore.solve_case(case)` = `check_ids` + `prep_case` (taps and shunts always on) + `loadflow` + `results`. The API and the web still use the v1 tables (moving them onto the model is phase 3); validation messages still name bus rows.
- v2.5: `studies.outage(bus, lines, k, qlim)` / `solve_supplied` solve the buses still joined to a Slack; buses an outage cuts off (`solver.islands`, scipy connected components, also used by prep_case) come back with V = 0 and no flow, and `outage` returns them as `cut` (0-based rows). `contingency(..., qlim)` gives Status OK / ISLANDED / FAILED and the columns `Lost load (MW)` (Pd of the buses cut off) and `Buses cut off`, ranked: no solution first, then lost load, violations, overloads, lowest voltage. With `qlim` the N-1 re-solves and the P-V curve use `solve_with_qlimits` (limits not scaled with λ). `/api/outage/{k}` returns `cut_off` (bus rows, 1-based) and `lost_load` (MW) and uses the case's Q-limit setting; the canvas greys the buses cut off and names them in the outage chip; the web N-1 view counts an outage as insecure for no solution, lost load or a voltage violation (a bus cut off with no load, like IEEE 14 bus 8, is not). The golden snapshots changed only in the IEEE 14 7-8 row (FAILED -> ISLANDED).
- v2.6 (end of phase 1): `branch_y` / `branch_admittances` / `working.ybus_parts` put the From half of a tapped branch's charging behind the tap (MATPOWER's model; golden snapshots unchanged). Reference suite `tests/test_reference.py` on ten MATPOWER cases (case9, 14, 24_ieee_rts, 30, 39, 57, 118, 300, 1354pegase, 2383wp; the .m files are in tests/data): AC |V| within 1e-9 pu and angles within 1e-7 deg, DC angles within 1e-8 deg, every generator's P and Q within 1e-6 MW / MVAr, against `tests/data/reference_pf.json`, which `tools/reference_pf.py` makes with PYPOWER (MATPOWER's algorithms in Python; a dev tool only, not a dependency of GridLens or its tests). Measured: max |V| difference 2e-12 pu, angles 1.2e-10 deg. Gate passed: case2383wp load flow 0.07 s (`test_gate_case2383wp_solves_in_under_a_second`). Generators with infinite Q limits: PYPOWER gives NaN, MATPOWER 6+ uses finite stand-ins; a lone generator takes its bus's Q (stored as null in the reference, checked against the bus).
- v2.10: fast layout, same algorithm (`figures._hops`: scipy `shortest_path`, unweighted; `_stress`: MDS start from `scipy.linalg.eigh(subset_by_index)` on the double-centred -D^2/2 without the two n^3 products, then SMACOF; `_majorizer`: w d and pinv(V) = (V + 1 1^T / n)^-1 by Cholesky, valid because V's null space is the constant vector and every vector it meets sums to zero; `_smacof`: one Guttman step with `cdist`, in place). case2383wp 122 s -> 18 s on one core (12 s in the server with BLAS threads), case1354pegase 27 s -> 4 s. Positions are NOT the v2.9 ones: v2.9 itself moved every bus with the BLAS thread count or CPU kernels (round-off chose where buses that start on one spot part, through the 1e-9 distance floor), so a fixed 1e-6 nudge by bus index (golden-ratio fractions) now parts them; the drawing is reproducible across BLAS set-ups (checked: 1 / 4 threads, Haswell / Sandybridge kernels, max shift 3e-10) and as tidy as v2.9 (mean branch length within 3.4 %, same aspect and gaps on seven MATPOWER cases). The golden snapshots do not cover it (presets are below `BIG` or carry x, y). Hop distances report progress once (a single C call). Not worth it: a cache-blocked stress step saved only 16 %.
- v2.9: fast N-1 (phase 2 gate passed: all 2,896 outages of case2383wp in about 20 s, 37 s with Q limits; the plain re-solve took 166 s / 58 min). `n1.contingency(bus, lines, vmin, vmax, base, qlim, progress)` is `studies.contingency`'s table, row for row (studies.contingency stays as the plain definition and the test oracle; `gridcore.run_study` calls n1). `n1.Grid` sets up once per case: the Ybus with every diagonal stored and where each branch's four admittances sit (an outage subtracts them from a copy of the values), `Jacobian` (one sparse CSC pattern over theta and |V| slots, fixed in a fill-reducing order found once, SuperLU with diagonal pivots; a slot a solve holds fixed gets an identity row and column, so one pattern serves every outage, island and PV -> PQ switch), `cut_sets` (Tarjan bridges from the Slacks: the buses each outage cuts off), the base case and its factors. Per outage: Newton-Raphson from the base-case voltages (tol 1e-8 as `solver.newton_raphson`); the first step reuses the base factors plus a small dense Woodbury correction (`first_step`, at most `LOW_RANK` slots changed), later steps factorise, and once the mismatch is below `CHORD` and falling tenfold a step reuses the last factors; a warm start that has not converged in `WARM_ITER` iterations is solved again from a flat start as `studies.outage` does (so FAILED means that fails too); with Q limits the outage starts from the base case's PV -> PQ switches and follows `solver.solve_with_qlimits`' rules. Cheap to break silently: a wrong first step or chord only costs iterations (answers stay right), so `tests/test_n1.py` checks `first_step` against a fresh factorisation. progress is called outside the try that turns a failed solve into a FAILED row. Results differ from flat-start ones in the last bits only (about 1e-9 pu); the table's rounding hides that, except that two buses at the same lowest voltage to 1e-15 may swap in "At bus" (case2383wp 145-128). Tables for the tests: `tools/make_n1_reference.py` writes `tests/data/n1_<case>[_qlim].csv.gz` with `studies.contingency` (the 2383-bus one with Q limits takes an hour). Private helpers `solver._on` / `solver._va` are imported by n1.
- v2.8: background jobs. `jobs.py` runs work(progress) on its own thread: one job of each kind at a time, oldest first, kinds in parallel (a layout never waits behind a study); `progress(stage, done, total)` (total None when unknown) raises `jobs.Cancelled` after `cancel(id)`; a cancelled job counts as ended at once (status "cancelled", the next job of its kind starts, a long step it is still in finishes unseen and its answer is dropped). `Cancelled` is a BaseException so `contingency`'s `except Exception` (an outage that does not solve) and the API's `_guard` never swallow it; call progress outside such try blocks anyway. The last `KEEP` = 8 finished jobs are kept. `studies.contingency(..., progress)` calls progress(done, total) before the first outage and after each one, `pv_curve(..., progress)` progress(points, None) after each load flow, `gridcore.run_study(..., progress)` progress(stage, done, total) through `gridcore.STAGES` (Load flow, Method check, Line outages (N-1), P-V curve), `figures.layout(..., progress)` through Hop distances, Starting positions (MDS eigh + pinv: one long step) and Stress layout (one call per iteration); with progress None nothing changes (golden snapshots unchanged). API: `POST /api/jobs` {kind: "study" | "layout", case} validates first (422 as before), answers 202 with the snapshot; `GET /api/jobs/{id}` (result = exactly the `/api/study` or `/api/layout` JSON once done; problems when failed), `DELETE /api/jobs/{id}`, `GET /api/jobs`; unknown id 404 (`Problems(..., status=404)`). `/api/study` and `/api/layout` stay synchronous. Web: `jobRun(kind, case, onPoll)` in app.ts (polls from 40 ms doubling to 250 ms; a failed job throws ApiError); Run runs the study job (`run`, `stop`; `onJob` listeners are the toolbar, the busy bar, the hint and the status bar, so a poll never repaints the documents); setState with `results: null` (new case, import, Reset) stops a running study and drops its answer; pagehide cancels the page's jobs (keepalive DELETE). The canvas asks for a layout job when the case lacks positions on some bus (`ownXY` false), shows a `layout-chip`, draws no placeholder row of unplaced buses meanwhile, and cancels the job of an older request; cases with positions keep the direct `/api/layout` (instant).
- v2.7 (phase 2 starts): `working.TEACH_MAX` = 30 buses (web: `TEACH_MAX` in app.ts). Above it `run_study`'s method comparison does not run Gauss-Seidel (row with Converged None and a `Note`; the `Note` column only exists when a note is set, e.g. also Fast Decoupled's LinAlgError text), `/api/ybus`, `/api/iterations` and `/api/answer` answer 422 (`_teaching_size`), and `/api/fault` leaves out the dense Zbus `Z`. Above it `gridcore.loadflow` refuses Gauss-Seidel as the chosen method (plain ValueError) and leaves it out of the fallback chain; Show working refuses before any load flow runs. The web marks Show working "Up to 30 buses" and shows a notice instead of calling those endpoints; the solver-check headline names the methods that ran.

## v3.0: live mode (the first piece of the live simulator)
- Direction (user, 2026-11-09): a Falstad / circuit.js-style live grid simulator in the TypeScript workspace; steady-state phasor load flow repeated fast, not EMT. Cases stop at IEEE 118 (user, 2026-11-09): live-mode gates and checks use case30 and case118 only.
- `POST /api/loadflow` (api/server.py): `_prep` + `gridcore.loadflow` + flows, no N-1 / P-V. Returns res, flows, ok, iterations, base, loss_mw, loading (% of Rate per branch in flows order, null without a Rate), the same numbers as `/api/study`. Bad data 422; `?soft=true` answers 200 {problems, notes} (the web uses it, so the browser logs no 4xx). Returns a ready JSONResponse. `tests/test_live.py`.
- app.ts "live" section: `State.live` (default true) and `State.paused`. The answer is not in State: `liveAnswer()` / `onLive(fn)` (like `onJob`), so an answer repaints only the diagram and the readouts and is not saved. `wantLive()` runs after every setState and asks when the case object changed and its `caseSig` differs; one request in flight, edits meanwhile collapse into one follow-up; `liveGen` drops answers on their way when the case is replaced (`results: null`) or live goes off. `liveShown(s)`: live is on and the answer converged; the title bar (Solution LIVE), status bar, workflow card and hint say Live then and point to Run for the full study.
- canvas.ts: draw() uses the live answer when its row counts match the case and it converged, else the Run results; an outage view still wins. An older answer stays up until the next lands. Flow dots: `flowDots(wrap)`, a `<canvas class="flow-dots">` over the SVG; draw() hands over `dotPaths(...)` (on-screen branches as pixel polylines in flow direction, speed from |P| vs Rate or the largest |P|, `over` when loading >= 100 %); the loop only moves phases and paints, and stops when nothing is shown, paused, the tab or diagram is hidden. `prefers-reduced-motion`: still arrows instead of dots. Overload: `.branch.over` (red stroke, drop-shadow glow, tokens only) and red dots; the branch tooltip gives the loading.
- Toolbar: Live and Pause toggles (`data-testid` live / pause). Properties: in live mode a bus page has a Sliders group (Pd; Pg on PV buses, not the Slack), 0 to twice the value; each step is `slideBus(start, i, patch, done)` in app.ts: no undo step per step, one undo step back to the start at the end of the drag. `paintProps` does not rebuild while a field is focused or a slider is held (`.pslide:active`), and does not listen to live answers.
- Checks: `tools/walkthrough.py` part 4 (live answer with no Run, glow on case30, Pause, Live off / on, case118 slider under 100 ms per step, one undo per drag); `tools/live_check.py` (dots move, >= 55 fps on case30 and case118, headless Chromium).

## v3.1: trip + cascade
- Model (say it as it is): a sequence of phasor load flows, not a time simulation. A breaker is a branch's `InService` (0 = open). After each state the branch furthest above 100 % of its `Rate` trips (one per step, worst first), the rest is solved again, until nothing is above its rating. Buses with no path to a Slack are dark; a part whose load flow does not converge is dark too (voltage collapse). The Slack of each part covers lost generation: no generator MW limits, no load shedding, no relay times.
- `cascade.py`: `steady(bus, lines, qlim)` -> (res, flows, dead, collapsed) over the whole case (all parts in one solve; only when that fails, part by part to find the one that collapses); `cascade(bus, lines, base, qlim)` -> list of steps (trip, trip_pct, res, flows, loading, dead, collapsed, lost_mw, loss_mw). Plain Newton-Raphson per state (`studies._solve`), as the N-1 table.
- `gridcore.prep_case(..., open_ok=True)`: buses cut off only by open breakers are a note ("Open breakers cut off buses ..."), not a problem; a bus that is not wired at all is still "Network is disconnected". Used by `/api/cascade`, `/api/layout`, layout jobs and `/api/validate?open_ok=true` (the canvas). `/api/loadflow` and `/api/study` still refuse such a case.
- `POST /api/cascade` (`?soft=true` as `/api/loadflow`): `{base, notes, open, steps}`; `steps[0]` is the case as given and equals `/api/loadflow` when nothing is cut off. `tests/test_cascade.py`.
- Web: live mode asks `/api/cascade` instead of `/api/loadflow` while any line is open (`isOpen`, `cascadeSolve` in app.ts); the answer is a `Live` whose res / flows / loading are the last step, with `cascade` (steps, open) and `play` (set when a breaker click caused it: `toggleBreaker`). Relay trips are never written into the case: only the clicked breaker is (one undo step). `closeBreakers` closes all.
- canvas.ts: a breaker square at each end of every branch (one in the middle of a short one; drawn at zoom k >= 9; `data-hit="branch:k:b"`, `Hit.breaker`), click with the Select tool = `toggleBreaker`. Classes: `.branch.open` (opened by hand), `.branch.tripped` + ✕ (by its relay), `.branch.going` (trips next, blinks), `.breaker.open(.relay)`. Playback: `syncCascade` on every live answer; `casAt` steps every `STEP_MS` (held while Pause is on); an answer without `play`, or reduced motion, shows the last step at once. The cascade chip (`data-testid` cascade, cascade-replay, cascade-close) sits above the hint; the outcome is logged to Messages after a played cascade. Properties: Breaker group on a line (`data-testid` breaker).
- Checks: `tools/walkthrough.py` part 5 (case30, line 10-22: 5 trips, 4 buses dark, 41.9 MW lost; Pause, Replay, Close all, Undo, Properties, reduced motion).
