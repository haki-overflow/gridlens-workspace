# GridLens

[![tests](https://github.com/haki-overflow/GridLens/actions/workflows/tests.yml/badge.svg?branch=v3.6)](https://github.com/haki-overflow/GridLens/actions/workflows/tests.yml)

A live power-grid simulator in the browser. Draw a network or import a MATPOWER case, and every
edit re-solves the AC load flow at once: voltages, flows and overloads update on the diagram as you
drag a slider, open a breaker or add a generator. On top of the load flow sit the studies a power
engineer runs: N-1 contingencies, cascading trips, IEC 60909 short circuits, motor starting,
harmonics, HVDC links and reliability of supply.

![A cascade on IEEE 30: one line opened, five more trip on overload, four buses go dark](docs/cascade.png)

*IEEE 30-bus case: line 10-22 is opened by hand; the overload relays trip five more lines in turn
and four buses lose supply (41.9 MW). Dots run along each branch in the direction of the power flow.*

It is a steady-state (phasor) simulator, not an electromagnetic-transient one: every answer is a
load flow, or a sequence of them, solved fast enough to feel live.

## What it does

| Study | What you see | Model, honestly |
|---|---|---|
| Live load flow | Voltages and flows follow every edit; overloads glow red | Sparse Newton-Raphson, analytical Jacobian; also Fast Decoupled, Gauss-Seidel, DC |
| N-1 and P-V curve | Every branch outage ranked worst-first; loadability margin | Exact AC re-solve per outage, warm-started with a low-rank (Woodbury) first step |
| Trip and cascade | Open a breaker, watch the relays trip line after line | Worst overload trips first, re-solve, repeat; no relay times |
| 24-hour day | Scrub a clock; load and solar follow daily curves | One load flow per moment; nothing carried between hours |
| Tap changers, capacitor banks | Taps step and banks switch to hold voltage | Discrete outer loop around the load flow |
| Short circuit (IEC 60909) | Click a bus: Ik'', ip, Ib, Sk'' and kA on every branch | Equivalent voltage source, sparse LU; 3-phase, SLG, LL, DLG |
| Motor starting | The voltage dip when a large induction motor starts | Locked-rotor admittance; three load flows, not the run-up |
| Harmonics | THD per bus against IEEE 519, frequency scan, resonances | Harmonic penetration from ideal 6/12-pulse converters |
| HVDC links | A DC link between two buses, LCC or VSC | Converter equations solved together with the AC network |
| Reliability of supply | Hours a year each bus is without supply; what a UPS saves | First-order branch outages with the cascade after each |

Cases can be drawn, typed into tables, or imported from MATPOWER `.m`, IEEE common data format,
CSV or an Excel template. Per-unit or actual units (MW, kV, ohm).

## Validation

The load flow is checked against MATPOWER on seven standard cases (9 to 118 buses) on every push.
Largest differences over all of them: |V| 2.4e-12 pu, angle 1.4e-10°, generator P and Q 6e-9 MW /
MVAr, which is the rounding of the stored reference. Full table and method:
[docs/VALIDATION.md](docs/VALIDATION.md).

| Case | Buses | NR iterations | Solve |
|---|---:|---:|---:|
| IEEE 14 | 14 | 4 | 5 ms |
| IEEE 30 | 30 | 4 | 5 ms |
| IEEE 118 | 118 | 5 | 6 ms |

Performance measured on larger MATPOWER cases while they were in the test suite: a 2,383-bus case
solves in about 50 ms, and all 2,896 of its branch outages (exact AC N-1) in about 20 s, down from
166 s for a plain re-solve of each.

What is **not** validated yet, and the app says so where the results appear:
- the IEC 60909 short circuit is checked against hand-worked closed forms, not yet against the
  standard's own test cases (IEC TR 60909-4);
- the IEEE 519 limits, the cable library and the default failure rates are typical values, not
  taken from the standards or a manufacturer's data sheet.

## Screenshots

| Short circuit at bus 8 | Reliability of supply |
|---|---|
| ![IEC 60909 fault](docs/fault.png) | ![Reliability page](docs/reliability.png) |

## Run it

Needs Python 3 (CI uses 3.13) and Node 18+.

```
pip install -r requirements.txt
./run_workspace.sh            # builds the web app, serves it and the API on http://localhost:8000
```

Open the page, choose File > Examples or import a MATPOWER file (`tests/data/case30.m` is a good
start). The JSON API is documented at http://localhost:8000/docs.

## How it is built

```
solver.py        sparse Ybus, Newton-Raphson, Fast Decoupled, Gauss-Seidel, DC load flow
n1.py            fast exact N-1 (shared factorisation, low-rank first step, bridge cut sets)
cascade.py       trip + cascade        timeline.py   24-hour day
controls.py      tap changers, banks   iec60909.py   short circuit
motors.py        motor starting        harmonics.py  harmonic penetration
dclink.py        HVDC links            reliability.py, cables.py
gridcore.py      validation, islands, the load-flow fallback chain
api/             FastAPI server: JSON over the modules above, background jobs
web/             TypeScript + D3 workspace (no framework); no maths in the browser
tests/           pytest: 420+ tests, MATPOWER reference cases, golden API snapshots
tools/           validation report, browser walkthrough, frame-rate check
```

Engine: numpy, scipy (sparse LU), pandas. Server: FastAPI. CI runs the Python tests and the web
build on every push; a headless-browser walkthrough (`tools/walkthrough.py`) clicks through every
study and is run by hand before a push.

## How this was written

GridLens was built with AI coding agents (Claude Code). I set the direction, chose the roadmap and
the trade-offs, and checked the results; the agents wrote most of the code and tests, and their
commits carry their attribution. The design notes the agents work from are in
[AGENTS.md](AGENTS.md) and [docs/dev/](docs/dev/). The numbers are trusted because they match
MATPOWER, not because an agent said so.

## Limitations

- Steady-state only: no electromagnetic transients, no machine dynamics or inertia.
- Balanced positive-sequence load flow; unbalance appears only in the short-circuit study.
- Cases are kept to 118 buses in the app's checks; the engine handles larger MATPOWER files.
- See the "Model, honestly" column above for what each study leaves out.

## License

Not chosen yet.
