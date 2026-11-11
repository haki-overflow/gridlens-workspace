# GridLens Engineering Plan: from teaching tool to engineering tool

Krishna Kotikalapudi · 9 November 2026 · Markdown copy of the Claude Doc https://claude.ai/artifact/UxvsmupnRdNQt4FooweBhD (the doc has the two diagrams)

## 1. Summary

GridLens can become a tool real engineers use, and a strong portfolio project, because its engine is already correct and fast. What it lacks is everything around the engine. The load flow matches MATPOWER to round-off and solves a 9,241-bus grid in 0.26 s on a laptop. But it cannot read the PSS/E files planners use, models too little equipment, flags every N-1 outage when the base case has one violation, and needs Python, Node and a terminal to install.

**The plan in one paragraph.** Eight phases and 35 work packages, starting at **v3.0**.

- Phase 0 makes GridLens a proper Python package with a command line, CI and benchmarks.
- Phase 1 ships a signed Windows installer, the deployment the user chose, so engineers can try it early.
- Phase 2 adds the full equipment model and PSS/E RAW import and export.
- Phases 3 to 5 deliver planning-grade studies: controls, N-1 that reports only new problems, PTDF and transfers, continuation power flow, IEC 60909 faults. They also add reports and an interface for 70,000-bus cases.
- Phase 6 adds a separate three-phase distribution engine (OpenDSS import, time series, hosting capacity).
- Phase 7 adds course mode and a problem bank for teaching.

Every package has a numeric gate, checked against public test data (section 7).

**Positioning.** A free, transparent companion to PSS/E, PowerFactory and OpenDSS: used to screen cases, give a second opinion and teach. It is not a replacement for compliance studies.

**What to give the implementing models.**

- **This doc.** It is also committed as `docs/ENGINEERING-PLAN.md` on branch `v2.11`.
- **The kickoff prompts in section 12.** Claude Fable 5.2 gets only the six hardest numerical packages (RAW parser core, controls loop, contingency screening, continuation power flow, IEC 60909, three-phase solver). Claude Opus 5.5 and Claude Sonnet 5.5 do the rest. Every session commits small, human-sounding steps, because the commit history is part of the portfolio.

**Decisions waiting on you:** licence, code-signing certificate, the name check and pilot users (section 10).

**Start small: the core track.** The owner is new to power system analysis and wants something basic that works, for internships and placements. Build only this first, then stop and show it:

1. Install on Windows with no terminal (phase 0 groundwork, then WP 1.1–1.2; signing can wait).
2. Open a real case: MATPOWER today, PSS/E RAW next (WP 2.3, Fable).
3. Load flow plus an N-1 that reports only new or worse violations (WP 3.2, Fable).
4. Export an Excel and PDF report (WP 4.3).

Done when a stranger can do all four on case2383wp in under ten minutes. Every other package in section 6 is "later" and needs the owner's go-ahead.

**Commits and usage.** Committing often costs almost nothing; testing on every commit is what costs. Run only the touched tests before each commit (seconds), the full suite (81 s) once per work package and before each push.

## 2. What GridLens is today (v2.10)

A Python power-flow engine with a web workspace (Vite/TypeScript) on a FastAPI server, plus the older Streamlit app. About 10,600 lines of code and 257 tests. Everything below was measured on 2026-11-09 on a 4-core, 15 GB Linux machine (a laptop-class stand-in; Windows itself was not measured).

**What it can do**

| Area | Today | Gap for engineering use |
| --- | --- | --- |
| Load flow | Newton-Raphson and fast decoupled (sparse), Gauss-Seidel (teaching, up to 30 buses), DC; Q limits; taps and phase shifters | No controls loop (ULTC, switched shunts, area interchange) |
| N-1 | Branch outages, fast and exact; islanding and lost load | Reports every outage as insecure when the base case already violates limits; branches only; no ratings B/C |
| Voltage stability | P-V curve by load scaling | No continuation power flow, no Q-V |
| Short circuit | 3-phase from a dense Zbus; sequence-network calculators | Dense matrix does not scale; one X″d for every generator; not IEC 60909 |
| Files | MATPOWER .m, IEEE CDF, CSV in; CSV zip out | No PSS/E RAW, no CIM, no Excel/PDF report |
| Teaching | Worked Ybus, Jacobian and iterations; textbook calculators | Good already; needs course mode |
| Delivery | Clone, Python venv, Node build, terminal | No installer, no package, no CI, one global job queue |

**Module map.** `solver.py` (Ybus, NR, FD, GS, DC), `n1.py` (fast N-1), `studies.py` (outages, P-V, faults), `gridcore.py` (validation, fallback chain, study runner), `model.py` (element model, not yet used by the API), `formats.py` (readers), `figures.py` (layout and charts), `jobs.py` (background jobs), `api/` (23 routes), `web/` (workspace UI).

**Quality evidence**

- 257 tests pass, 1 skipped, in 81 s.
- Matches MATPOWER (through PYPOWER) on ten cases from case9 to case2383wp: |V| within 2e-12 pu, angles within 1.2e-10°.
- Fresh install: clone 1 s, venv 4 s, `pip install` 43 s (781 MB venv), `npm ci` 3 s, build 1 s.

**Measured performance**

| Case | Buses | Branches | NR load flow | Full N-1 | P-V curve | Fault (dense) | Diagram layout | Peak RAM |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| case118 | 118 | 186 | 0.01 s | 0.1 s | 0.3 s | 0.01 s | 0.03 s | 142 MB |
| case300 | 300 | 411 | 0.01 s | 1.1 s | 0.3 s | 0.03 s | 0.1 s | 150 MB |
| case1354pegase | 1,354 | 1,991 | 0.04 s | 9.9 s | 1.2 s | 0.4 s | 3.1 s | 263 MB |
| ACTIVSg2000 | 2,000 | 3,206 | 0.06 s | 22.8 s | 2.1 s | 0.6 s | 6.8 s | 403 MB |
| case2383wp | 2,383 | 2,896 | 0.07 s | 20.9 s | 2.3 s | 0.9 s | 13.1 s | 507 MB |
| case9241pegase | 9,241 | 16,049 | 0.26 s | 7.2 min | 10.2 s | 37 s | 4.3 min | 5.4 GB |
| ACTIVSg10k | 10,000 | 12,706 | 1.6 s | — | — | needs 1.6 GB | — | 174 MB (load flow only) |
| case13659pegase | 13,659 | 20,467 | 2.0 s | — | — | needs 3.0 GB | — | 186 MB (load flow only) |
| ACTIVSg25k | 25,000 | 32,230 | 4.5 s | — | — | needs 10 GB | — | 238 MB (load flow only) |
| ACTIVSg70k | 70,000 | 88,207 | 15.9 s | — | — | needs 78 GB | — | 428 MB (load flow only) |

Full N-1 is extrapolated from 200 sampled outages. A dash means not run: the 10k to 70k cases were timed for the load flow only.

**What this says.** The load flow scales to 70,000 buses on a laptop. The fast N-1 is fine up to a few thousand buses. Two parts do not scale: the dense fault study (memory grows with buses squared; a sparse LU does case9241pegase in about 6 s instead of 37 s) and the diagram layout (4 minutes and 5.4 GB at 9,241 buses). Both are fixed in phase 3 and phase 5. For the core track, nothing here blocks a 2,000 to 3,000-bus case.

## 3. Practicality assessment

The engine is already good enough for engineers; the product around it is not. On a 4-core laptop GridLens solves a 9,241-bus case in 0.26 s and matches MATPOWER to round-off. What stops a planner from using it on Monday is that it cannot read a PSS/E file, models too little equipment, reports N-1 in a way that flags everything, and needs Python, Node and a terminal to install.

**Strengths (measured or proven)**

- Correct: 10 MATPOWER cases match to round-off, every generator's P and Q included; Saadat Examples 6.7 and 6.9 match the book.
- Fast load flow: 0.26 s for 9,241 buses (6 Newton iterations), 0.07 s for 2,383 (section 2).
- Fast exact N-1 up to a few thousand buses: 2,896 outages of case2383wp in about 21 s.
- Transparent: the working (Y\<sub>bus\</sub>, iterations, Jacobian) can be shown, and no commercial tool does this for students.
- Tested: 257 tests pass in 81 s.

**Blockers, ranked by how soon an engineer hits them**

| # | Blocker | Evidence from the run | Fixed in |
| --- | --- | --- | --- |
| 1 | Install needs Python, Node and a terminal | Fresh install: 43 s pip, a 781 MB venv, plus Node 18+ for the web build | Phases 0–1 |
| 2 | Cannot read PSS/E RAW, CIM or PowerFactory; no export | Readers: MATPOWER, IEEE CDF, CSV only | WP 2.3–2.4 |
| 3 | Too little equipment: one generator record per bus in the solver, no 3-winding transformers, switched shunts, tap or shunt control, areas, ratings B/C | `model.py` covers bus, branch, gen, load, shunt; the API still uses per-bus tables | WP 2.1–2.2, 3.1 |
| 4 | N-1 flags every outage when the base case has one violation | case118: 3 base buses below 0.95 pu, so all 186 outages show "insecure"; the same on case2383wp (2,896 of 2,896) | WP 3.2 |
| 5 | Lines only in N-1; no generator or multi-element outages, no user lists | `n1.py` loops over branches | WP 3.2 |
| 6 | Fault study not standard-based and not scalable: one X″\<sub>d\</sub> for all generators, 33 kV assumed when a bus has no base kV, dense Z\<sub>bus\</sub> | 9,241 buses: 37 s and a 1.4 GB matrix; 70,000 buses would need 78 GB. A sparse LU does all 9,241 buses in about 6 s | WP 3.5 |
| 7 | Diagram and N-1 slow on large cases | 9,241 buses: layout 257 s with 5.4 GB peak memory; full N-1 about 7 min | WP 3.2, 5.3 |
| 8 | P-V scales every load and generator together; no transfer direction, no Q-V | `studies.pv_curve` | WP 3.4 |
| 9 | One shared job queue, no persistence, no reports beyond a CSV zip | `jobs.py`: one study at a time for everyone | Phases 1, 4 |
| 10 | No distribution modelling at all | Positive sequence only | Phase 6 |

**Where it sits among existing tools**

| Tool | Type | Strength | Where GridLens differs |
| --- | --- | --- | --- |
| PSS/E, PowerWorld | Commercial, transmission | The industry standard, dynamics, regulator acceptance | GridLens is free, transparent and quick to open; it does not replace them for compliance filings |
| PowerFactory, ETAP, NEPLAN | Commercial, all-round | Every study, protection | Same as above |
| CYME, Synergi | Commercial, distribution | Utility feeder planning | Phase 6 targets the common studies only |
| MATPOWER, pandapower, PowerModels | Open source, libraries | Mature engines | No GUI for engineers; GridLens wraps comparable maths in an app |
| GridCal, PowSyBl | Open source, with GUI or platform | Closest competitors | GridLens's edge: teaching working, textbook input, Windows-first simplicity |
| OpenDSS | Open source, distribution | The reference for feeders | GridLens imports its files and validates against it |

**Realistic positioning:** a free, transparent companion to the commercial tools, used to *screen, second-check and teach*. It is not a PSS/E replacement for regulatory filings in this plan.

**Where engineers would actually use it**

- Transmission planner: open a RAW case on a laptop without a licence seat, run N-1 with only new problems reported, and send the Excel table to a colleague.
- Transmission planner: give an independent second opinion on a load flow or fault result from PSS/E, with a diff.
- Substation engineer: check breaker duty with IEC 60909 at selected buses.
- Interconnection engineer: screen a new generator at a point of interconnection with PTDF and transfer analysis.
- Distribution engineer: run an unbalanced load flow on an OpenDSS feeder and estimate how much PV a node can take.
- Lecturer or trainee: set and auto-check textbook problems; see every iteration.

## 4. Target product

The target is one Windows desktop app that a transmission planner, a distribution engineer and a lecturer can each install without admin rights and trust. It reads their files, models their equipment, runs the standard studies, and shows its working. Must = needed before that group would use it at work; Should = the next release for that group; Later = after the plan.

| Track | Capability | Priority | Why an engineer needs it |
| --- | --- | --- | --- |
| Foundation | Windows installer: per-user MSI, offline, signed, no Python or Node needed | Must | Utility laptops are locked down; a terminal install stops adoption on day one |
| Foundation | `gridlens` Python package and command line (`gridlens run case.raw --study n1 --out results.xlsx`) | Must | Batch runs, automation and reproducible studies |
| Foundation | Project file with a schema version and migrations | Must | A study saved this year must open next year |
| Foundation | Validation report generated for every release | Must | Engineers sign their studies; they need evidence that the numbers are right |
| Foundation | Excel, Word and PDF reports stamped with the software version and an input hash | Must | Study results go into reports and approvals |
| Foundation | Scenarios (base case + change sets) and case comparison | Should | Planners compare cases all day |
| Foundation | Team server mode (the same app headless, with logins) | Later | Shared cases inside a utility network |
| Transmission | PSS/E RAW import (v33, v34, v35) and RAW v33 export | Must | Planning cases are exchanged as RAW files |
| Transmission | Full element model: several generators per bus, 2- and 3-winding transformers, switched shunts, areas, zones, owners, ratings A/B/C, ZIP loads | Must | Real cases contain all of these |
| Transmission | Controls: tap changers (ULTC), switched shunts, phase shifters, remote voltage regulation, Q limits per generator | Must | Without them the voltages do not match the planner's tool |
| Transmission | Contingency analysis: branch, transformer, generator and multi-element outages; user lists; only new or worse violations reported; rating A before and B after | Must | Today every outage is "insecure" when the base case has one low bus |
| Transmission | IEC 60909 short circuit on a sparse Zbus: Ik″, ip, Ib, per-element sequence data | Must | Breaker duty checks follow the standard |
| Transmission | PTDF, LODF, OTDF; transfer capability; generator interconnection screening | Should | Interconnection studies are the largest planning workload |
| Transmission | Continuation power flow with source and sink; P-V and Q-V curves | Should | Voltage-stability margins with a defined transfer direction |
| Transmission | Optimal power flow; CIM/CGMES and PowerFactory import | Later | Useful, but not what blocks first use |
| Distribution | Unbalanced three-phase power flow in phase coordinates | Must | Feeders are unbalanced; positive sequence is wrong there |
| Distribution | OpenDSS import (lines, line codes, transformers, loads, capacitors, regulators, PV) | Must | Most published feeders and many utility models are in OpenDSS form |
| Distribution | Feeder view: radial layout, phases coloured, voltage against distance | Must | The standard way to read a feeder |
| Distribution | Time series with load and PV profiles; regulator and capacitor control | Should | Daily and yearly studies for DER |
| Distribution | DER hosting capacity per node | Should | The most requested distribution study |
| Distribution | Unbalanced feeder faults | Should | Protection and fuse checks |
| Education | Keep Show working, the textbook wizard and worked answers (up to 30 buses) | Must | The teaching strength, already built |
| Education | Course mode: assignments with hidden answers, auto-check within a tolerance | Should | Lecturers grade load-flow work by hand today |
| Education | Problem bank of textbook-style problems (own wording, data only) | Should | Ready-made exercises |
| Education | Export of worked solutions to PDF | Later | Handouts |

**Out of scope for this plan:** electromagnetic transients, protection coordination (relay settings, TCC curves), real-time links to SCADA or EMS, electricity-market clearing, and cloud hosting. Each is a separate product.

## 5. Architecture changes

GridLens keeps its shape: one engine called by thin clients. The change is that the engine becomes a real package with a complete equipment model, and the clients become an installer, a command line and a Python API.

*Diagram: target architecture (see the Claude Doc).*

- **Package.** The flat modules (`solver.py`, `n1.py`, `studies.py`, `model.py`, `formats.py`, `gridcore.py`, `working.py`, `topics.py`) move into `src/gridlens/`, with a public API (`gridlens.Case`, `load_flow`, `contingency`, `faults`, …) and a CLI. Old import names keep working through shims until v3.0.
- **Model v3.** `model.py` already holds element tables with stable IDs. It gains every equipment type planners use, and the solvers build Y\<sub>bus\</sub> from it directly. The per-bus v1 tables stay only behind the teaching pages, which need them up to 30 buses.
- **Controls outer loop.** One loop around Newton-Raphson handles Q limits, tap changers, switched shunts and phase shifters, with guards against oscillation and a log the user can read.
- **Sparse everywhere.** The fault study and the diagram layout still use dense n × n matrices; section 2 shows where that fails. Both move to sparse methods.
- **Distribution engine.** A separate three-phase model and solver; it shares only file I/O, reports and the UI shell with the transmission engine.
- **Results.** Each run writes a folder with the input hash, settings and outputs, so any report can be traced back and reproduced.
- **Security.** The API listens only on 127.0.0.1 behind a session token; nothing is sent over the network.

## 6. Implementation plan

Eight phases with 35 work packages. Engineers get a Windows app at the end of Phase 1, before the large model rewrite; distribution and education run beside the transmission work.

*Diagram: phase order, 8 phases (see the Claude Doc).*

Size: S = about 1 agent session, M = 2–4, L = 5–10, XL = more than 10. Model: who should do it (section 9). F = Claude Fable 5.2, O = Claude Opus 5.5, S = Claude Sonnet 5.5.

**Phase 0: Groundwork**

| WP | Work package | Main files | Gate (acceptance test) | Size | Model |
| --- | --- | --- | --- | --- | --- |
| 0.1 | Package layout: engine modules move into `src/gridlens/` with import shims; `pyproject.toml`; `gridlens --version` | all engine modules, `api/`, `tests/` | `pip install .` works in a clean venv on Windows and Linux; all 257 tests pass | M | O |
| 0.2 | Command line: `gridlens run CASE --study lf\|n1\|faults\|pv --out FILE` | `src/gridlens/cli.py` | The N-1 table from the CLI on case2383wp equals the API's | S | S |
| 0.3 | CI on GitHub Actions: Linux and Windows, ruff, pytest, web typecheck and build, reference suite | `.github/workflows/` | Green on both systems on every push | S | S |
| 0.4 | Benchmarks and data: `tools/bench.py` (from this review), `tools/fetch_data.py` with SHA-256 checks, nightly job | `tools/` | Nightly numbers within 20 % of section 2 | S | S |
| 0.5 | Freeze the legacy Streamlit app; split requirements into core, legacy and dev | `app.py`, `ui.py`, `requirements*.txt` | Core install of 300 MB or less (781 MB today) | S | S |
| 0.6 | Docs skeleton: user guide (from the project report), technical reference, validation-report generator | `docs/`, `tools/validation_report.py` | The report lists every reference case and its largest difference | M | S |

**Phase 1: Windows desktop app**

| WP | Work package | Main files | Gate | Size | Model |
| --- | --- | --- | --- | --- | --- |
| 1.1 | Desktop launcher: localhost server with a random port and token, pywebview window, browser fallback | `src/gridlens/desktop.py`, `api/server.py` | Headless self-test passes in CI; a request without the token is refused | M | O |
| 1.2 | PyInstaller and WiX MSI in CI, silent install and uninstall test | `packaging/` | MSI of 250 MB or less installs without admin on a clean Windows 11 PC; IEEE 14 solved within 10 s of a double-click | L | O |
| 1.3 | Signing and release workflow; Help > Check for updates | `.github/workflows/release.yml` | The signed MSI shows the publisher name in SmartScreen | S | S |
| 1.4 | First pilot with 3 to 5 engineers and 1 lecturer | issue template | Pilots install and solve their own MATPOWER case without help | S | user |

**Phase 2: Model v3 and file input/output**

| WP | Work package | Main files | Gate | Size | Model |
| --- | --- | --- | --- | --- | --- |
| 2.1 | Element model v3: areas, zones, owners, several generators per bus, ZIP loads, switched shunts, 2- and 3-winding transformers with control data, ratings A/B/C; project schema v3 with migration | `model.py` | A v2 project migrates to v3 and gives the same load flow on all 10 reference cases | L | O |
| 2.2 | Solvers built from `model.Case`; API and web move off the v1 tables (kept only for teaching pages) | `solver.py`, `gridcore.py`, `api/server.py`, `web/src/app.ts` | Reference suite unchanged within 1e-9 | L | O |
| 2.3 | PSS/E RAW reader v33/v34/v35, every block; unsupported blocks reported by line | `src/gridlens/io/raw.py` | ACTIVSg2000 and 10k: RAW and MATPOWER files of the same grid give the same load flow within 1e-6 pu | L | F |
| 2.4 | Writers: RAW v33, MATPOWER, Excel case workbook | `src/gridlens/io/` | Read, write, read again gives an identical case for every test file | M | O |
| 2.5 | Web UI on model v3: tables per element type, Properties for new elements, RAW import dialog with warnings | `web/src/` | ACTIVSg10k RAW opens in the desktop app; a transformer tap can be edited and solved | L | O |

**Phase 3: Planning-grade transmission studies**

| WP | Work package | Main files | Gate | Size | Model |
| --- | --- | --- | --- | --- | --- |
| 3.1 | Controls outer loop: Q limits per generator, remote regulation, ULTC (discrete taps, band), switched shunts, phase shifters, optional area interchange; a control log | `src/gridlens/controls.py` | 5 hand-built control cases with known answers; agreement with pandapower where it models the same control; at most 2 times the plain load-flow time | L | F |
| 3.2 | Contingency analysis: definitions (branch, transformer, generator, bus, multi-element), lists by rule, rating A before and B after, only new or worse violations (default: 2 % loading or 0.01 pu), DC/LODF screening then AC check, Excel export | `n1.py` and a new `contingency.py` | All branch and generator outages of ACTIVSg10k in 10 min or less on 4 cores; same violations as brute-force AC on a 500-outage sample; case118 reports only real problems | XL | F |
| 3.3 | PTDF, LODF, OTDF, DFAX; transfer capability with source and sink; generator interconnection screening | `src/gridlens/sensitivity.py` | Equal to MATPOWER's makePTDF / makeLODF to 1e-9 on case118 and 2383wp; transfer limit within 1 MW of a brute-force sweep | L | O |
| 3.4 | Continuation power flow (predictor-corrector, arc length) with Q limits and a transfer direction; P-V and Q-V curves | `src/gridlens/cpf.py` | Nose points of IEEE 14 and 118 match MATPOWER `runcpf` (λ within 1e-3); 30 s or less on ACTIVSg2000 | L | F |
| 3.5 | IEC 60909 short circuit on a sparse LU: c factors, KG/KT/KS corrections, Ik″ for 3-phase, SLG, LL and DLG faults, ip, Ib; sequence data per element; branch contributions; the current method kept as "Classical" | `src/gridlens/faults.py` | IEC TR 60909-4 examples within their published tolerance; all buses of ACTIVSg10k in 30 s or less | XL | F |
| 3.6 | One violation model everywhere: ratings A/B/C, loading %, normal and emergency voltage bands | `src/gridlens/limits.py` | Load flow, N-1 and transfer studies list the same violations for the same state | M | O |

**Phase 4: Engineer workflow and reports**

| WP | Work package | Main files | Gate | Size | Model |
| --- | --- | --- | --- | --- | --- |
| 4.1 | Scenarios: base case plus named change sets; one study across scenarios | `model.py`, web | Three scenarios of ACTIVSg2000 run in one batch | M | O |
| 4.2 | Case and result comparison, including results imported from another tool (CSV) | `src/gridlens/diff.py`, web | A diff of ACTIVSg2000 and an edited copy lists exactly the edits | M | O |
| 4.3 | Reports: Excel, Word and PDF from templates, stamped with version, input hash, settings and date | `src/gridlens/reports/` | An N-1 report opens without warnings; its hash matches the input file | M | S |
| 4.4 | Batch runs and Python API with Jupyter examples; one results folder per run | `cli.py`, `docs/` | A batch of 3 cases by 3 studies gives identical results when run again | M | S |

**Phase 5: Large-network UX**

| WP | Work package | Main files | Gate | Size | Model |
| --- | --- | --- | --- | --- | --- |
| 5.1 | Search by bus number or name, area and zone filters, jump to element | `web/src/` | Any of 70,000 buses found in under 0.5 s | M | O |
| 5.2 | Virtualised data tables with filters and copy to Excel | `web/src/documents.ts` | ACTIVSg70k tables show the first rows within 1 s and scroll smoothly | M | O |
| 5.3 | Diagram at scale: sparse layout instead of the dense one, file coordinates when present, level of detail, result overlays | `figures.py`, `web/src/canvas.ts` | ACTIVSg10k laid out in 30 s or less within 2 GB of memory | L | O |
| 5.4 | Result browsers: N-1 by area and violation type, drill-down on the diagram | `web/src/` | A pilot finds the worst outage of an area in under a minute | M | O |

**Phase 6: Distribution track**

| WP | Work package | Main files | Gate | Size | Model |
| --- | --- | --- | --- | --- | --- |
| 6.1 | Three-phase model: phases per bus, 3×3 line impedances from line codes, transformer connections, per-phase ZIP loads, capacitors, regulators, PV inverters | `src/gridlens/dist/model.py` | All IEEE 13-node elements represented | L | O |
| 6.2 | Unbalanced power flow in phase coordinates with regulator and capacitor control | `src/gridlens/dist/solver.py` | IEEE 13 and 123 voltages within 0.1 % and 0.1° of the published results; 8500-node feeder in 10 s or less | XL | F |
| 6.3 | OpenDSS import (the subset in section 4) | `src/gridlens/io/dss.py` | IEEE 13, 34, 37 and 123 import without hand edits | L | O |
| 6.4 | Feeder UI: radial layout, phase colours, voltage against distance | `web/src/` | IEEE 123 readable on one screen | M | O |
| 6.5 | Time series with profiles; control states carried between steps | `src/gridlens/dist/qsts.py` | 8,760 hours on IEEE 123 in 2 min or less | L | O |
| 6.6 | Hosting capacity per node | `src/gridlens/dist/hosting.py` | Within 50 kW of a brute-force sweep on IEEE 34 | M | O |
| 6.7 | Unbalanced feeder faults | `src/gridlens/dist/faults.py` | Agreement with OpenDSS fault study on IEEE 13 | M | O |

**Phase 7: Education track** (any time after Phase 1)

| WP | Work package | Main files | Gate | Size | Model |
| --- | --- | --- | --- | --- | --- |
| 7.1 | Problem bank of 20 or more textbook-style problems (own wording, data only), each with the book's printed answer | `examples/problems/` | Every problem reproduces its printed answer | M | S |
| 7.2 | Course mode: assignment files with hidden answers and tolerances, local auto-check, marks to CSV | `web/src/`, `src/gridlens/course.py` | A lecturer makes and grades an assignment without help | M | O |
| 7.3 | Export of worked solutions to PDF | `src/gridlens/reports/` | The Saadat 6.9 solution prints as in the project report | S | S |

Six packages (2.3, 3.1, 3.2, 3.4, 3.5, 6.2) carry most of the numerical risk; they are the only ones given to Claude Fable 5.2.

## 7. Validation and test data

Every gate in section 6 is checked against one of these datasets, so a claim like "matches PSS/E-style results" always has a file behind it. Large files stay out of git: a `tools/fetch_data.py` script downloads them and checks a SHA-256 for each.

| Dataset | Where it comes from | Format | What it proves | Status |
| --- | --- | --- | --- | --- |
| MATPOWER cases case9 … case2383wp (10 cases) | Already in `tests/data` | MATPOWER .m | AC and DC load flow equal MATPOWER (PYPOWER `runpf`) to round-off | Have; `tests/test_reference.py` |
| ACTIVSg2000, 10k, 25k, 70k (Texas A&M synthetic grids) | [MATPOWER repository, data folder](https://github.com/MATPOWER/matpower/tree/master/data) | .m | Import, load flow, N-1 and faults at 2,000 to 70,000 buses | Downloaded for this review (section 2) |
| The same ACTIVSg grids in PSS/E RAW | [Texas A&M Electric Grid Test Case Repository](https://electricgrids.engr.tamu.edu/) (blocked from the review container; download on a normal PC) | RAW v33 | The RAW reader: one grid in two formats must give the same load flow | User downloads |
| PEGASE 9241 and 13659 | MATPOWER repository | .m | Large European cases with harder convergence | Downloaded |
| IEEE 14 and 118 in RAW | Open-source test suites (PowSyBl, GridCal); check each licence before copying a file | RAW v33/v35 | Parser coverage across RAW versions | To fetch |
| IEC TR 60909-4 example networks | IEC (a paid document) | PDF tables | Short-circuit results match the standard's numbers (Ik″, ip, Ib) | **The user must supply it** |
| IEEE PES distribution test feeders (13, 34, 37, 123, 8500 nodes) | IEEE PES test feeder site; also shipped with OpenDSS | .dss + published voltages | The three-phase engine matches published node voltages | To fetch |
| Saadat Examples 6.7 and 6.9 (more textbook problems later) | H. Saadat, *Power System Analysis* (data only) | Typed in | Teaching pages reproduce printed answers | Verified in the project report; add to `tests/` |
| Reference engines: PYPOWER (in use), pandapower, OpenDSSDirect.py | PyPI | — | Independent answers for controls and for three-phase flow | Dev-only tools, never shipped |

Two test levels keep CI fast: the normal suite runs on every push (about 80 s today), and a nightly job runs the large cases with `GRIDLENS_BIG=1` and stores the benchmark numbers, so a slowdown shows up the next morning.

## 8. Windows desktop installer

Ship GridLens as a signed, per-user MSI that bundles everything. It opens in its own window and never needs Python, Node, admin rights or the internet.

**Requirements**

- Windows 10 (22H2) and 11, x64. Installs per user under `%LOCALAPPDATA%\Programs\GridLens`, so no admin rights are needed.
- Works offline. No network calls by default; the LM Studio write-up stays optional and local.
- Installed size of 250 MB or less. Today's development venv is 781 MB because it holds Streamlit, Plotly and Matplotlib; the desktop build ships only numpy, scipy, pandas, FastAPI and the built web UI (204 KB).
- From double-click to a solved IEEE 14 case in 10 s or less on a 4-core laptop.
- `.gridlens.json` opens in GridLens; RAW, .m and .dss open through File > Open.
- Settings and logs go in `%LOCALAPPDATA%\GridLens`. Logs rotate; there is no telemetry.
- Uninstalling removes everything except the user's own projects.

**How it works**

- A launcher, frozen with PyInstaller (one folder), starts the FastAPI server on `127.0.0.1` at a random free port with a random session token.
- The window is pywebview on Microsoft Edge WebView2; when WebView2 is missing, the default browser opens instead.
- The API refuses any request without the token or with a foreign `Host` header. This stops other programs and web pages on the same PC from calling it.
- A second launch opens a new window on the same server.

**Build pipeline (GitHub Actions, `windows-latest`)**

1. `npm ci && npm run build` builds `web/dist`.
2. `pip install .` plus PyInstaller builds the frozen app with `web/dist` inside.
3. WiX Toolset builds `GridLens-<version>.msi`: per-user scope, a fixed upgrade code, the version taken from the package.
4. Signing of the exe, dll and msi files (Authenticode; the certificate is an open decision in section 10).
5. Smoke test on the runner: a silent install (`msiexec /i … /qn`), then `gridlens-desktop --selftest` loads IEEE 14, solves it through the API and exits 0, then a silent uninstall.
6. Release: the MSI, its SHA-256 and the validation report are attached to a GitHub release.

**Updates:** manual. Help > Check for updates opens the releases page. IT departments can deploy the MSI with Intune or SCCM; a winget package can follow.

**Known traps:**

- PyInstaller programs are sometimes flagged by antivirus. The defences are signing, reporting false positives to Microsoft, and Nuitka as a fallback.
- Windows itself could not be tested from the review container, so the first real install test is on the user's PC (gate of work package 1.2).

## 9. Rules for the implementing agent

These rules come from the user's standing instructions in `NOTES.md`, plus what this plan pre-approves. They apply to every model that works on GridLens.

**Which model does what (usage).** Claude Fable 5.2 uses usage fast, so it gets only the hardest coding: numerical engines where a wrong formula gives plausible but wrong numbers. Everything else goes to Claude Opus 5.5 (default) or Claude Sonnet 5.5 (routine, well-specified work). Section 6 names the model for every work package.

| Model | Gets | Effort |
| --- | --- | --- |
| Claude Fable 5.2 | 2.3 RAW reader core, 3.1 controls loop, 3.2 contingency screening, 3.4 continuation power flow, 3.5 IEC 60909, 6.2 three-phase solver | high |
| Claude Opus 5.5 | Model v3, desktop launcher, packaging, writers, studies glue, web UI work, reports, distribution import and UI | high for engine glue, medium for UI |
| Claude Sonnet 5.5 | CI, docs, CLI, tests for finished features, problem bank, small UI fixes, version bumps | medium |

**The goal behind this plan (user, 2026-11-09).** GridLens is the owner's portfolio project for internships and placements. Recruiters read the repository, so the commit history matters as much as the code:

- Commit as often as possible: one logical step per commit (a function, a test, a fix, a doc page), never one giant commit per work package. Push after every few commits.
- Write commit messages the way the owner would: a short imperative subject under 60 characters (`Add RAW v33 bus block parser`, `Fix tap ratio at 3-winding star point`), and an optional body of one to three plain sentences on why. No filler words ("comprehensive", "robust", "enhance", "leverage"), no emoji, no lists of every file touched, no session summaries.
- Keep the history honest and readable: tests in their own commits where natural, no squashing of real work, no rewriting of pushed history.
- The README is the front page for recruiters. Keep it current with a short pitch, screenshots, a feature list, install steps and a link to the validation report.

**Repository rules**

- Repo `github.com/haki-overflow/GridLens`. The plan is on branch `v2.11`; implementation starts at **v3.0**: the first work session creates branch `v3.0` from `v2.11` and bumps the version to 3.0. Read `docs/ENGINEERING-PLAN.md` (this plan), `NOTES.md`, `AGENTS.md` and `docs/design-v2.md` first.
- Every change is +0.1 on its own branch from the previous one (v3.1, v3.2, …). Bump `web/package.json`, `api/server.py` (FastAPI version) and the brand label in `web/src/shell.ts`. Never push to an older branch.
- Small commits, push after each. Give the user a short TL;DR after each version: what changed, test results, gate status, what is next.
- Keep the `theme.css` palette exactly as it is; `tools/sync_tokens.py` makes the web tokens from it.
- Golden snapshots: regenerate them only when every result matches the old one within 1e-9, or when a change moves results on purpose and a diff shows only the intended values. Put the largest difference in the commit message.
- The MATPOWER reference suite stays green at every commit (agreement to 1e-9 pu).
- Work inline; start no subagents unless the user asks (they used up the user's limit twice).
- When the context passes about 90 %, update `NOTES.md` and ask the user to run /clear.
- Large test data never goes into git; `tools/fetch_data.py` downloads it with checksums.

**Dependencies approved with this plan** (anything else: ask first)

- Runtime: `openpyxl` (Excel), `python-docx` (Word), `reportlab` (PDF), `pywebview` (desktop window).
- Build only: `pyinstaller`, WiX Toolset (CI).
- Dev only, never shipped: `ruff`, `pytest-cov`, `pandapower`, `OpenDSSDirect.py`, `pypower`.

**Definition of done for a work package:** code; tests (unit tests plus reference or golden checks where numbers matter); its gate in section 6 passing; a user-guide section and a technical-reference entry for any new model; `NOTES.md` updated; the version bumped; the branch pushed; a TL;DR sent.

## 10. Open decisions for the user

Nine decisions are yours. The first three block Phase 1 (the first installer given to anyone).

| Decision | Options | Recommendation | Needed before |
| --- | --- | --- | --- |
| Licence (none in the repo today) | Apache-2.0, MIT, GPL-3.0 / AGPL-3.0, proprietary | Apache-2.0: permissive with a patent grant, and acceptable to utility legal teams | Phase 1 |
| Code-signing certificate | None (SmartScreen warns on every install), an OV certificate, Azure Trusted Signing | Azure Trusted Signing if eligible; it is the cheapest route (prices approximate, check current offers) | Phase 1 |
| Name | Keep "GridLens" | Check for trademarks and other products with the same name before the first public release | Phase 1 |
| Pilot users | Who tests each release | 3 to 5 engineers per track and 1 lecturer | Phase 1 |
| Version numbering | Decided by the user (2026-11-09) | Implementation starts at v3.0, then +0.1 per change | Phase 2 |
| Legacy Streamlit app (`app.py`, `ui.py`) | Keep, freeze or remove | Freeze now and leave it out of the installer; remove at v3.0 | Phase 0 |
| Local LLM write-up (LM Studio) | Keep optional, or remove | Keep optional, off by default | Phase 4 |
| IEC TR 60909-4 document | Buy, borrow from a university library, or skip validation | Buy or borrow; until then fault results are labelled "not verified against IEC TR 60909-4" | Phase 3 (WP 3.5) |
| Support model | Community only, paid support, university partnership | Decide after the first pilots | After Phase 3 |

## 11. Risks and mitigations

The biggest risk is scope: three user groups at once can leave every track half done. The phase gates exist to stop that.

| Risk | Effect | Mitigation |
| --- | --- | --- |
| Three user groups at once | Nothing finished | Strict gates; Foundation and Transmission first; distribution as its own engine after Phase 2; education in small steps between big packages |
| A wrong number in a study someone signs | Loss of trust, liability | Validation report every release; reference suites in CI; a licence disclaimer; positioning as a second opinion until pilots confirm |
| Variety in RAW files (versions, vendor quirks) | Import errors | A test corpus from several sources; a strict parser whose errors name the file line |
| Dense algorithms left in the code | Out of memory on big cases (measured in section 2) | Replace them with sparse methods in WP 3.5 (faults) and WP 5.3 (layout) |
| Python speed at 70,000 buses | Slow N-1 and faults | Sparse methods everywhere, LODF screening, a process pool, nightly benchmarks |
| Windows packaging | Installs fail or are blocked | Signing, a bundled WebView2 bootstrapper, a Nuitka fallback, tests on a clean VM |
| Three-phase engine complexity | Long delays | Published formulations; validation on IEEE feeders against OpenDSS from the first day |
| Fable 5.2 usage cost | Usage runs out mid-phase | Fable 5.2 only for the six hardest packages (section 9); everything else on Opus 5.5 or Sonnet 5.5 |
| One maintainer plus an AI agent | Knowledge loss | `AGENTS.md`, `NOTES.md`, tests and CI kept current; small versions |
| Critical-infrastructure data rules | Utilities refuse to use it | Offline by default, no telemetry, the localhost token, a short security note |

## 12. Kickoff prompts

Use two kinds of session to save usage. Claude Fable 5.2 runs only for the six hard packages (2.3, 3.1, 3.2, 3.4, 3.5, 6.2). Claude Opus 5.5 or Claude Sonnet 5.5 does everything else, following the Model column in section 6. Paste one of these as the first message of a new Claude Code session on the GridLens repository; set effort to **high** for Fable and Opus, **medium** for Sonnet.

**A. Fable 5.2 session (one hard work package per session)**

```markdown
You are implementing one work package of the GridLens engineering plan.
Repository: github.com/haki-overflow/GridLens. Start from the newest version branch (the very first session creates v3.0 from v2.11).
Read first: docs/ENGINEERING-PLAN.md (sections 5, 6, 7 and 9), NOTES.md, AGENTS.md.

Your package: WP <number> — <name> (section 6). It is done when its gate passes,
its tests and reference checks are in, NOTES.md says what you did, and the branch is pushed.
This package is numerical code where a wrong formula still gives plausible numbers:
validate against the datasets named in section 7 before you call it done.

This codebase is yours: how it's built is your call within the plan, and you'll keep building on it.

Approved without asking: the next version branch (+0.1 from the newest), commits and pushing that
branch; the dependencies listed in section 9; downloading the public data in section 7 outside git;
running tests, benchmarks and the app.
Ask first: any other dependency; theme.css colours; removing a user-visible feature; anything that
costs money or needs an account.
Stay inside this package. Leave UI polish, docs and other packages for the cheaper sessions;
list anything you noticed for them at the end of NOTES.md.

# Commits
This is my portfolio project for internships and placements; recruiters read the history.
Commit after every logical step (a function, a test, a fix), push every few commits.
Write messages the way I would: a short imperative subject under 60 characters, an optional
body of 1-3 plain sentences on why. No filler words, no emoji, no file lists, no summaries.

Before each commit run only the tests for the files you touched; run the full suite once per
work package and before every push (about 80 s, so not per commit).
Scope: the core track in section 1 comes first. Do not start a package outside it unless I ask.

# Finishing work
Please avoid stopping while you still owe work the user asked for. Be persistent and do not stop
unless needed. Diagnose ordinary obstacles (errors, timeouts, failing tools) and work through them.
If something is a deliberate blocker, leave it alone, say plainly what you found, and look for
another safe way to finish. Keep confirmation for risky or irreversible actions.

# Communicating clearly
Write for an intelligent but low-context reader. Put the key points first. End with a short TL;DR:
what changed, test and gate results, what is next.
```

**B. Opus 5.5 or Sonnet 5.5 session (everything else)**

```markdown
You are implementing the GridLens engineering plan, work packages marked O (Opus 5.5) or S (Sonnet 5.5)
in section 6. Repository: github.com/haki-overflow/GridLens; start from the newest version branch (the very first session creates v3.0 from v2.11 and bumps the version to 3.0).
Read first: docs/ENGINEERING-PLAN.md, NOTES.md, AGENTS.md, docs/design-v2.md.
Do the core track in section 1 first (phase 0, WP 1.1-1.2, then WP 4.3), then stop and ask before
any other package. Start with the first package whose gate has not passed
(Phase 0, WP 0.1 at the start). Skip packages marked F; when one blocks you, stop and tell the user
it needs a Fable 5.2 session. Same approvals, rules and definition of done as section 9.
This is my portfolio project; recruiters read the commit history. Commit after every logical step
and write messages the way I would: short imperative subject, optional short why, no filler, no emoji.
Before each commit run only the tests for the files you touched; run the full suite once per
work package and before every push (about 80 s, so not per commit).
After each version give the user a TL;DR of 3 to 5 lines: what changed, tests, gate, next.
```

## 13. Appendices

**A. File formats today and after the plan**

| Format | Read today | Write today | After the plan |
| --- | --- | --- | --- |
| MATPOWER .m | Yes | No | Read and write (WP 2.4) |
| IEEE common data format | Yes | No | Read |
| GridLens CSV templates | Yes | No | Read and write |
| GridLens project .gridlens.json | Yes | Yes | Schema v3 with migration (WP 2.1) |
| PSS/E RAW v33/v34/v35 | No | No | Read; write v33 (WP 2.3, 2.4) |
| OpenDSS .dss (subset) | No | No | Read (WP 6.3) |
| Excel case workbook | No | No | Read and write (WP 2.4) |
| Results | CSV zip | CSV zip | Excel, Word, PDF reports (WP 4.3) |
| CIM/CGMES, PowerFactory DGS | No | No | Later |

**B. API endpoints today** (`api/server.py`, 23 routes)

- Cases and import: `GET /api/cases`, `GET /api/case/{name}`, `POST /api/import`, `POST /api/validate`, `GET /api/units/example`, `POST /api/topu`.
- Studies: `POST /api/study`, `POST /api/outage/{k}`, `POST /api/fault`, `POST /api/seqfault`, `POST /api/layout`.
- Background jobs: `POST /api/jobs`, `GET /api/jobs`, `GET /api/jobs/{job_id}`, `DELETE /api/jobs/{job_id}`.
- Teaching and calculators: `POST /api/ybus`, `/api/iterations`, `/api/answer`, `/api/dispatch`, `/api/symcomp`, `/api/tline`.
- Reports: `POST /api/report`, `GET /api/lm/models`.

**C. Glossary**

| Term | Meaning |
| --- | --- |
| N-1 | The grid must stay within limits after any single element is lost |
| PTDF / LODF | Linear factors: how a transfer or an outage shifts flow onto each branch |
| CPF | Continuation power flow: traces the P-V curve through its nose |
| IEC 60909 | The international standard for short-circuit current calculation |
| ULTC | Under-load tap changer: a transformer tap that regulates voltage |
| RAW | The PSS/E text format for a power-flow case |
| QSTS | Quasi-static time series: a load flow at each step of a profile |
| Hosting capacity | The DER (for example PV) a node can take before a limit is broken |
