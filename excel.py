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

BUS = ["Num", "Name", "Type", "kV", "V", "Pd", "Qd", "Pg", "Qg", "Qmin", "Qmax", "Gs", "Bs",
       "Solar", "Bank", "x", "y"]
BRANCH = ["From", "To", "R", "X", "B", "Tap", "Ctrl", "Vref", "Shift", "Rate", "InService", "Kind"]
NEED_BUS, NEED_BRANCH = ("Type",), ("From", "To", "R", "X")
# always in the sheets; the others (Solar, Bank, x, y, Ctrl, Vref, Shift) only when used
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
    "Pd": ("Load, real power", "pu", "MW"), "Qd": ("Load, reactive power", "pu", "MVAr"),
    "Pg": ("Generation, real power (PV buses)", "pu", "MW"),
    "Qg": ("Generation, reactive power", "pu", "MVAr"),
    "Qmin": ("Generator reactive limit, low (used with Q limits on)", "pu", "MVAr"),
    "Qmax": ("Generator reactive limit, high", "pu", "MVAr"),
    "Gs": ("Shunt conductance at 1 pu voltage", "pu", "MW"),
    "Bs": ("Shunt susceptance at 1 pu voltage, > 0 capacitor", "pu", "MVAr"),
    "Solar": ("Solar peak (clear noon sky)", "pu", "MW"),
    "Bank": ("Switched capacitor bank, 4 steps, PQ buses only", "pu", "MVAr"),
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
    "Kind": ("line or trafo (drawing only)", "", ""),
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
        what, pu, act = HELP[c]
        unit = act if units == "actual" else pu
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
    keep = lambda df, cols: [c for c in cols if c in df or c in BASIC]
    wb_bus = _sheet(wb, "Buses", keep(bus, BUS), bus.to_dict("records"), units)
    _choice(wb_bus, wb_bus.cell(1, keep(bus, BUS).index("Type") + 1).column_letter, ["Slack", "PV", "PQ"])
    cols = keep(lines, BRANCH)
    wb_br = _sheet(wb, "Branches", cols, lines.to_dict("records"), units)
    if "Kind" in cols:
        _choice(wb_br, wb_br.cell(1, cols.index("Kind") + 1).column_letter, ["line", "trafo"])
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
