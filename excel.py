"""Excel case template (v3.6): a whole case in one .xlsx, to fill in by hand.

Sheets:
  Settings  case name, base MVA, units (pu or actual), frequency
  Buses     one row per bus (Num, Name, Type, kV, V, Pd, Qd, Pg, ...)
  Branches  one row per line or transformer; From, To and Ctrl are bus
            numbers (the Num column), not row positions
  Read me   what every column means
template(case) writes one (the 5-bus demo when no case is given), read(data)
reads one back into the tables GridLens works with: the same columns as the
workspace's data tables, lines referring to bus rows 1..N.
"""
import io

import pandas as pd
from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

BUS = ["Num", "Name", "Type", "kV", "V", "Va", "Pd", "Qd", "Pg", "Qg", "Qmin", "Qmax", "Gs", "Bs",
       "Solar", "Bank", "Motor", "Starter", "Conv", "Pulse", "Ups", "x", "y"]
BRANCH = ["From", "To", "R", "X", "B", "Tap", "Ctrl", "Vref", "Shift", "Rate", "InService", "Kind",
          "Pdc", "Tech", "DcLoss", "Qf", "Qt", "Cable", "Km", "Fail", "Repair"]
NEED_BUS, NEED_BRANCH = ("Type",), ("From", "To", "R", "X")
# always in the sheets; the others (Solar, Bank, Motor, Starter, Conv, Pulse, Ups,
# x, y, Ctrl, Vref, Shift, the DC, cable and reliability columns) only when used
BASIC = {"Num", "Name", "Type", "kV", "V", "Pd", "Qd", "Pg", "Qg", "Qmin", "Qmax", "Gs", "Bs",
         "From", "To", "R", "X", "B", "Tap", "Rate", "InService", "Kind"}
SETTINGS = ("Name", "Base MVA", "Units", "Frequency (Hz)")

# per column: (meaning, unit in per unit, unit in actual values)
HELP = {
    "Num": ("Bus number: branches refer to it", "", ""),
    "Name": ("Bus name (a label only)", "", ""),
    "Type": ("Slack (one per island), PV (generator holds V) or PQ (load bus)", "", ""),
    "kV": ("Base voltage", "kV", "kV"),
    "V": ("Voltage set-point (Slack and PV buses)", "pu", "pu"),
    "Va": ("Voltage angle: the Slack's reference angle", "deg", "deg"),
    "Pd": ("Load, real power", "pu", "MW"), "Qd": ("Load, reactive power", "pu", "MVAr"),
    "Pg": ("Generation, real power (PV buses)", "pu", "MW"),
    "Qg": ("Generation, reactive power", "pu", "MVAr"),
    "Qmin": ("Generator reactive limit, low (used with Q limits on)", "pu", "MVAr"),
    "Qmax": ("Generator reactive limit, high", "pu", "MVAr"),
    "Gs": ("Shunt conductance at 1 pu voltage", "pu", "MW"),
    "Bs": ("Shunt susceptance at 1 pu voltage, > 0 capacitor", "pu", "MVAr"),
    "Solar": ("Solar peak (clear noon sky)", "pu", "MW"),
    "Bank": ("Switched capacitor bank, 4 steps, PQ buses only", "pu", "MVAr"),
    "Motor": ("Induction motor to start (rated output; the load flow ignores it)", "pu", "MW"),
    "Starter": ("Motor starter: DOL, Star-delta or Autotransformer (65 %)", "", ""),
    "Conv": ("Converter load: the part of Pd drawn through a converter (harmonics)", "pu", "MW"),
    "Pulse": ("Converter pulse number: 6 or 12", "", ""),
    "Ups": ("UPS / backup supply: hours it carries the bus's load (reliability study)", "h", "h"),
    "x": ("Diagram position (leave empty: GridLens lays it out)", "", ""),
    "y": ("Diagram position", "", ""),
    "From": ("From bus number (a transformer's tap side)", "", ""),
    "To": ("To bus number", "", ""),
    "R": ("Series resistance", "pu", "ohm"), "X": ("Series reactance", "pu", "ohm"),
    "B": ("Total line charging susceptance", "pu", "uS"),
    "Tap": ("Off-nominal turns ratio, 1 = none", "", ""),
    "Ctrl": ("Tap changer: the bus number it holds (From or To), 0 = fixed tap", "", ""),
    "Vref": ("Tap changer target voltage", "pu", "pu"),
    "Shift": ("Phase shift", "deg", "deg"),
    "Rate": ("Rating, 0 = none", "MVA", "MVA"),
    "InService": ("1 = in service, 0 = breaker open", "", ""),
    "Kind": ("line, cable, trafo or dc (a DC link: no R, X, B; give it Pdc)", "", ""),
    "Pdc": ("DC link: power taken at From and carried to To (negative: the other way)", "pu", "MW"),
    "Tech": ("DC link: LCC (classic, draws reactive power) or VSC", "", ""),
    "DcLoss": ("DC link: line loss at rated current, % of its rating (Rate)", "%", "%"),
    "Qf": ("VSC link: reactive power fed into the From bus", "pu", "MVAr"),
    "Qt": ("VSC link: reactive power fed into the To bus", "pu", "MVAr"),
    "Cable": ("Cable type from the library (a label: R, X, B, Rate are what count)", "", ""),
    "Km": ("Cable length (a label, as Cable)", "km", "km"),
    "Fail": ("Failures a year (reliability; empty = typical for its kind)", "/yr", "/yr"),
    "Repair": ("Mean repair time (reliability; empty = typical for its kind)", "h", "h"),
}
HEAD = Font(bold=True)
FILL = PatternFill("solid", fgColor="DDE6F0")


def _demo():
    import gridcore
    bus, lines = gridcore.CASES["5-bus (demo)"]
    return dict(name="5-bus (demo)", bus=bus, lines=lines,
                settings=dict(base=100.0, units="pu", freq=50.0))


def _sheet(wb, title, cols, rows, units):
    ws = wb.create_sheet(title)
    for j, c in enumerate(cols, 1):
        cell = ws.cell(1, j, c)
        cell.font, cell.fill = HEAD, FILL
        what, pu, act = HELP.get(c, ("", "", ""))
        unit = act if units == "actual" else pu
        if what:
            cell.comment = Comment(f"{what}" + (f" ({unit})" if unit else ""), "GridLens")
        ws.column_dimensions[cell.column_letter].width = max(8, len(c) + 3)
    for i, r in enumerate(rows, 2):
        for j, c in enumerate(cols, 1):
            v = r.get(c)
            if v is not None and not (isinstance(v, float) and v != v):   # nan -> empty
                ws.cell(i, j, v)
    ws.freeze_panes = "A2"
    return ws


def _choice(ws, col, values, rows=2000):
    dv = DataValidation(type="list", formula1='"' + ",".join(values) + '"', allow_blank=True)
    dv.error = "Choose one of: " + ", ".join(values)
    ws.add_data_validation(dv)
    dv.add(f"{col}2:{col}{rows}")


def template(case=None):
    """The .xlsx bytes of a case: {name, bus, lines, settings} with bus and
    lines as the workspace keeps them (records or DataFrames; lines refer to
    bus rows 1..N). Without a case: the 5-bus demo, as an example to edit."""
    case = case or _demo()
    bus = pd.DataFrame(case["bus"]).reset_index(drop=True)
    lines = pd.DataFrame(case["lines"]).reset_index(drop=True)
    s = case.get("settings") or {}
    units = s.get("units", "pu")
    num = pd.to_numeric(bus["Num"], errors="coerce") if "Num" in bus else pd.Series(dtype=float)
    if len(num) != len(bus) or num.isna().any() or num.duplicated().any():
        bus["Num"] = range(1, len(bus) + 1)            # rows are the numbers
    nums = [int(v) for v in bus["Num"]]
    by_row = lambda v: nums[int(v) - 1] if pd.notna(v) and 1 <= int(v) <= len(nums) else v
    for c in ("From", "To"):
        if c in lines:
            lines[c] = [by_row(v) for v in lines[c]]
    if "Ctrl" in lines:
        lines["Ctrl"] = [by_row(v) if pd.notna(v) and v else 0 for v in lines["Ctrl"]]

    wb = Workbook()
    st = wb.active
    st.title = "Settings"
    for i, (k, v) in enumerate(zip(SETTINGS, (case.get("name") or "case", float(s.get("base", 100.0)),
                                              units, float(s.get("freq", 50.0)))), 1):
        st.cell(i, 1, k).font = HEAD
        st.cell(i, 2, v)
    dv = DataValidation(type="list", formula1='"pu,actual"')
    st.add_data_validation(dv)
    dv.add("B3")
    st.cell(3, 3, "pu: per unit on Base MVA; actual: MW, MVAr, kV, ohm, uS (bus kV needed)")
    st.column_dimensions["A"].width, st.column_dimensions["B"].width = 16, 18
    # known columns in their order, then any others the case carries (nothing is lost)
    keep = lambda df, cols: [c for c in cols if c in df or c in BASIC] + [
        c for c in df.columns if c not in cols and c not in BUS + BRANCH]
    wb_bus = _sheet(wb, "Buses", keep(bus, BUS), bus.to_dict("records"), units)
    _choice(wb_bus, wb_bus.cell(1, keep(bus, BUS).index("Type") + 1).column_letter, ["Slack", "PV", "PQ"])
    if "Starter" in bus:
        _choice(wb_bus, wb_bus.cell(1, keep(bus, BUS).index("Starter") + 1).column_letter,
                ["DOL", "Star-delta", "Autotransformer"])
    if "Pulse" in bus:
        _choice(wb_bus, wb_bus.cell(1, keep(bus, BUS).index("Pulse") + 1).column_letter, ["6", "12"])
    cols = keep(lines, BRANCH)
    wb_br = _sheet(wb, "Branches", cols, lines.to_dict("records"), units)
    if "Kind" in cols:
        _choice(wb_br, wb_br.cell(1, cols.index("Kind") + 1).column_letter, ["line", "cable", "trafo", "dc"])
    if "Tech" in cols:
        _choice(wb_br, wb_br.cell(1, cols.index("Tech") + 1).column_letter, ["LCC", "VSC"])
    rm = wb.create_sheet("Read me")
    rm.append(["GridLens case template. Fill Buses and Branches (one row each), set the units in "
               "Settings, then File > Open in GridLens. Columns you do not need can be deleted; "
               "more can be added from the list below."])
    rm.append([])
    rm.append(["Sheet", "Column", "Meaning", "Unit (pu)", "Unit (actual)"])
    for c in BUS:
        rm.append(["Buses", c, *HELP[c]])
    for c in BRANCH:
        rm.append(["Branches", c, *HELP[c]])
    for cell in rm[3]:
        cell.font = HEAD
    rm.column_dimensions["C"].width = 70
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _table(wb, title, need):
    """A sheet as a DataFrame: headers in row 1, empty rows skipped, the
    required columns checked."""
    if title not in wb.sheetnames:
        raise ValueError(f"the workbook has no '{title}' sheet (use File > Excel template).")
    rows = list(wb[title].iter_rows(values_only=True))
    head = [str(h).strip() if h is not None else "" for h in (rows[0] if rows else ())]
    df = pd.DataFrame([r for r in rows[1:] if any(v not in (None, "") for v in r)],
                      columns=head or None)
    df = df.loc[:, [h for h in df.columns if h]]
    for c in df.columns:   # numbers as numbers, empty cells as NaN; a typed word stays (validation names it)
        v = pd.to_numeric(df[c], errors="coerce")
        if v.notna().sum() == df[c].notna().sum():
            df[c] = v
    missing = [c for c in need if c not in df]
    if missing:
        raise ValueError(f"the '{title}' sheet needs the column(s) {', '.join(missing)} in row 1.")
    return df


def read(data, name="case"):
    """A filled template (bytes) -> {name, base, bus, lines, notes, settings}
    as formats.read_case gives, plus settings {units, freq}. Branch From /
    To / Ctrl hold bus numbers (Num); they come back as bus rows 1..N."""
    try:
        wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    except Exception as e:   # not a zip, not an .xlsx
        raise ValueError(f"this is not an Excel workbook (.xlsx): {e}") from None
    notes, cfg = [], {}
    if "Settings" in wb.sheetnames:
        for k, v, *_ in wb["Settings"].iter_rows(values_only=True, max_col=2):
            if k is not None:
                cfg[str(k).strip()] = v
    base = float(cfg.get("Base MVA") or 100.0)
    units = str(cfg.get("Units") or "pu").strip().lower()
    if units not in ("pu", "actual"):
        raise ValueError(f"Settings: Units must be pu or actual, not {units!r}.")
    bus = _table(wb, "Buses", NEED_BUS)
    lines = _table(wb, "Branches", NEED_BRANCH)
    bus["Type"] = [str(t).strip().capitalize() if t is not None else t for t in bus["Type"]]
    bus["Type"] = bus["Type"].replace({"Pv": "PV", "Pq": "PQ"})
    if "Num" not in bus or pd.to_numeric(bus["Num"], errors="coerce").isna().any():
        if "Num" in bus:
            notes.append("Some buses have no number: the rows were numbered 1..N.")
        bus["Num"] = range(1, len(bus) + 1)
    num = pd.to_numeric(bus["Num"]).astype(int)
    dup = sorted(set(num[num.duplicated()]))
    if dup:
        raise ValueError("Buses: each bus needs its own number; repeated: "
                         + ", ".join(map(str, dup)) + ".")
    bus["Num"] = num
    row = {n: i + 1 for i, n in enumerate(num)}
    for c in ("From", "To"):
        v = pd.to_numeric(lines[c], errors="coerce")
        bad = [f"row {i + 2}" for i, x in enumerate(v) if x not in row]
        if bad:
            raise ValueError(f"Branches: {c} must be a bus number from the Buses sheet ("
                             + ", ".join(bad[:8]) + (" ..." if len(bad) > 8 else "") + ").")
        lines[c] = [row[x] for x in v]
    if "Ctrl" in lines:
        lines["Ctrl"] = [row.get(int(x), x) if pd.notna(x) and x else 0
                         for x in pd.to_numeric(lines["Ctrl"], errors="coerce")]
    if list(num) != list(range(1, len(bus) + 1)):
        notes.append("Bus numbers are kept in the Num column; branches refer to bus rows "
                     f"1..{len(bus)} inside GridLens.")
    name = str(cfg.get("Name") or name)
    return dict(name=name, base=base, bus=bus.reset_index(drop=True),
                lines=lines.reset_index(drop=True), notes=notes,
                settings=dict(units=units, freq=float(cfg.get("Frequency (Hz)") or 50.0)))
