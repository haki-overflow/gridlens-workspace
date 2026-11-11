"""GridLens figures: the palette (for the contrast check) and the layout of
the one-line diagram, which the web workspace draws. Colours come only from theme.css (:root), the single source.

Roles, not decoration:
- text/muted  = body and secondary text
- accent      = the one strong accent: active page, primary buttons,
                selected options, focus (accent_strong = primary fill)
- hazard      = yellow rule under the header
- green/amber/red = status only (badges, violations, pass/fail), each with a
  dark tinted background and same-hue text that passes WCAG AA
- c1..c6      = plot data colours

Sections: palette -> layout.
"""
import re
from pathlib import Path

import numpy as np
import pandas as pd
import scipy.sparse as sp
from scipy.linalg import cho_factor, cho_solve, eigh
from scipy.sparse.csgraph import shortest_path
from scipy.spatial.distance import cdist

# ====================================================================== palette
CSS_FILE = Path(__file__).with_name("theme.css")


def _palette(css_text):
    """Hex colour variables of the :root block; CSS is the single source of
    truth for every colour."""
    root = css_text.split(":root", 1)[1].split("}", 1)[0]
    return {k.replace("-", "_"): v for k, v in
            re.findall(r"--([a-z0-9-]+):\s*(#[0-9A-Fa-f]{6})", root)}


PAL = _palette(CSS_FILE.read_text())
PALETTES = {"dark": PAL}

# Every text/background pair the UI uses; check_contrast.py enforces AA (4.5:1).
CONTRAST_PAIRS = [
    ("Body text on app background", "text", "bg"),
    ("Body text on panel", "text", "panel"),
    ("Body text on sidebar", "text", "side"),
    ("Body text on input field", "text", "field"),
    ("Body text on title strip", "text", "hdr"),
    ("Selected text on selected fill", "sel_text", "sel"),
    ("Primary button text on its fill", "accent_fg", "accent_strong"),
    ("Title on header band", "sel_text", "hdr"),
    ("STALE / amber on header band", "amber", "hdr"),
    ("Amber note on app background", "amber", "bg"),
    ("Body text on hover", "text", "hover"),
    ("Secondary text on app background", "muted", "bg"),
    ("Secondary text on panel", "muted", "panel"),
    ("Secondary text on sidebar", "muted", "side"),
    ("Green status on tinted badge", "green", "green_tint"),
    ("Amber status on tinted badge", "amber", "amber_tint"),
    ("Red status on tinted badge", "red", "red_tint"),
    ("Red status on app background", "red", "bg"),
    ("Plot text on canvas", "text", "canvas"),
    ("Plot secondary text on canvas", "muted", "canvas"),
]


# ================================================================= layout
# Positions of the one-line diagram's bus bars (the web workspace draws it).
# Buses are horizontal busbars; positions come from, in order: bus columns
# `x`, `y` (diagram units, y grows downward; whole numbers are read as grid
# column / row), the `coords` passed in (layout of a preset case), else a
# layered layout (rows by BFS depth from the slack) up to BIG buses and a
# stress layout above.

GAP_X = 3.0       # between bars in the layered fallback
ROW_Y = 5.0       # between rows
GRID_X, GRID_Y = 7.0, 5.0   # grid column / row size for whole-number x, y
LABEL_W = 2.8     # left part of a bar kept free of top ports (bus label)
END_W = 1.0       # corner kept for the generator / load symbol
PORT_GAP = 0.7
SYM = 0.45        # symbol inset from the bar end


def bar_width(deg):
    return max(4.2, PORT_GAP * deg + LABEL_W + END_W + 0.4)


# ------------------------------------------------------------------ layout
def _depths(n, edges, root):
    adj = [[] for _ in range(n)]
    for a, b in edges:
        adj[a].append(b)
        adj[b].append(a)
    d = [-1] * n
    d[root] = 0
    queue = [root]
    for u in queue:
        for w in adj[u]:
            if d[w] < 0:
                d[w] = d[u] + 1
                queue.append(w)
    return [x if x >= 0 else max(d) + 1 for x in d]


def _layered(n, edges, types, width):
    """Rows by BFS depth from the slack, order inside a row by the mean x
    of the neighbours (a few sweeps), rows centred."""
    root = next((i for i, t in enumerate(types) if t == "Slack"), 0)
    row = _depths(n, edges, root)
    R = max(row) + 1
    rows = [[i for i in range(n) if row[i] == r] for r in range(R)]
    nbr = [[] for _ in range(n)]
    for a, b in edges:
        if row[a] != row[b]:
            nbr[a].append(b)
            nbr[b].append(a)
    cx = np.zeros(n)

    def place(buses):
        total = sum(width[i] for i in buses) + GAP_X * (len(buses) - 1)
        x = -total / 2
        for i in buses:
            cx[i] = x + width[i] / 2
            x += width[i] + GAP_X

    for r in range(R):
        place(rows[r])
    for _ in range(4):
        for r in list(range(1, R)) + list(range(R - 2, -1, -1)):
            key = {i: (np.mean([cx[j] for j in nbr[i]]) if nbr[i] else cx[i])
                   for i in rows[r]}
            rows[r].sort(key=lambda i: (key[i], i))
            place(rows[r])
    # a very wide layer wraps onto extra rows, so big networks keep a readable
    # aspect ratio (small networks have short layers and are unchanged)
    k = max(8, int(np.ceil(1.6 * np.sqrt(n))))
    cy, line = np.zeros(n), 0
    for r in range(R):
        for c in range(0, len(rows[r]), k):
            chunk = rows[r][c:c + k]
            place(chunk)
            cy[chunk] = line * ROW_Y
            line += 1
    return cx, cy


# ------------------------------------------------ large networks (N > BIG)
# Buses that are electrically close are drawn close: stress majorization on
# the hop distances (classical MDS start, SMACOF iterations, deterministic),
# then the buses are dealt into rows of equal count (top to bottom by y) and
# packed left to right by x without overlaps. Branches are straight lines
# between the bars; the elbow routing above is kept for small networks.
# v2.10: the same algorithm, 7x faster (scipy breadth-first hops, two MDS
# eigenvectors, a Cholesky inverse for pinv(V), no (n, n, 2) temporaries):
# case2383wp in about 18 s on one core (was 122 s).
BIG = 24
ROW_BIG = 4.5     # row pitch for large networks
GAP_BIG = 1.6     # gap between bars in a row


def _quiet(*_):
    """The progress callback when nobody listens."""


def _hops(n, edges, progress=_quiet):
    """Hop counts between every pair of buses (breadth-first, scipy);
    buses in different islands a little further apart than any pair."""
    progress("Hop distances", 0, 1)
    a, b = np.array(edges, int).reshape(-1, 2).T
    A = sp.csr_array((np.ones(len(a)), (a, b)), shape=(n, n))
    D = shortest_path(A, directed=False, unweighted=True)
    fin = D[np.isfinite(D)]
    D[~np.isfinite(D)] = (fin.max() if fin.size else 1) + 2   # islands: a little apart
    return D


def _stress(D, iters=300, progress=_quiet):
    """Positions whose distances follow D: stress majorization (SMACOF,
    weights 1/D^2) from the classical MDS solution, signs fixed."""
    n = len(D)
    progress("Starting positions", 0, 1)
    D2 = D ** 2                       # MDS: top two eigenvectors of the double-centred -D^2/2
    m = D2.mean(axis=1)
    vals, vecs = eigh(-0.5 * (D2 - m[:, None] - m[None, :] + m.mean()),
                      subset_by_index=[n - 2, n - 1])
    X = vecs[:, ::-1] * np.sqrt(np.maximum(vals[::-1], 1e-9))
    X *= np.where(X[np.abs(X).argmax(axis=0), [0, 1]] < 0, -1, 1)   # fixed signs
    # buses with the same hop counts start on the same spot, and round-off would
    # choose where they part (different on every machine): a fixed nudge does
    X += 1e-6 * (np.c_[np.arange(n) * 0.618034, np.arange(n) * 0.754878] % 1.0 - 0.5)
    WD, Vp = _majorizer(D)
    for it in range(iters):
        progress("Stress layout", it, iters)
        Xn = _smacof(X, WD, Vp)
        done = np.abs(Xn - X).max() < 1e-6
        X = Xn
        if done:
            break
    return X


def _majorizer(D):
    """w d (w = 1/d^2, 0 on the diagonal) and pinv(V), V the w-weighted
    Laplacian. V's null space is the constant vector and every vector it is
    applied to sums to zero, so pinv(V) = (V + 1 1^T / n)^-1 there: a
    Cholesky inverse instead of an SVD."""
    n = len(D)
    WD = np.divide(1.0, D, out=np.zeros_like(D), where=D > 0)
    V = -WD * WD                                                  # -w off the diagonal
    V[np.diag_indices(n)] = -V.sum(axis=1)
    V += 1.0 / n
    return WD, cho_solve(cho_factor(V, overwrite_a=True), np.eye(n))


def _smacof(X, WD, Vp):
    """One Guttman step: pinv(V) B(X) X, where B(X) has -w d / |x_i - x_j|
    off the diagonal and rows summing to zero."""
    R = cdist(X, X)
    np.fill_diagonal(R, 1.0)
    np.divide(WD, np.maximum(R, 1e-9, out=R), out=R)              # -B(X) off the diagonal
    return Vp @ (R.sum(axis=1)[:, None] * X - R @ X)


def _stress_rows(n, edges, width, progress=_quiet):
    X = _stress(_hops(n, edges, progress), progress=progress)
    if np.ptp(X[:, 0]) < np.ptp(X[:, 1]):        # the long side across the screen
        X = X[:, ::-1]
    # rows chosen so the drawing comes out about 1.6 : 1, like the canvas
    pitch = float(np.mean(width)) + GAP_BIG
    rows = max(1, int(round(np.sqrt(n * pitch / (1.6 * ROW_BIG)))))
    order = np.lexsort((X[:, 0], X[:, 1]))
    cx, cy = np.zeros(n), np.zeros(n)
    per = int(np.ceil(n / rows))
    spans = []
    for r in range(rows):
        row = sorted(order[r * per:(r + 1) * per], key=lambda i: (X[i, 0], i))
        if not row:
            continue
        cy[row] = r * ROW_BIG
        spans.append((row, sum(width[i] for i in row) + GAP_BIG * (len(row) - 1)))
    span = max(s for _, s in spans)
    xr = np.ptp(X[:, 0]) or 1.0
    for row, _ in spans:
        want = (X[row, 0] - X[:, 0].min()) / xr * span
        x = -np.inf
        for i, t in zip(row, want):
            left = max(t - width[i] / 2, x)
            cx[i] = left + width[i] / 2
            x = left + width[i] + GAP_BIG
        shift = np.mean(want) - np.mean(cx[row])
        cx[row] += shift
    return cx - span / 2, cy


def _straight(edges, cx, cy, L, R):
    """Straight branch lines between the bars (large networks). A branch
    leaves each bar at the point nearest the other bar."""
    routes, seen = [], {}
    for a, b in edges:
        key = (min(a, b), max(a, b))
        nth = seen.get(key, 0)
        seen[key] = nth + 1
        off = 0.3 * nth
        if abs(cy[a] - cy[b]) < 0.5:
            le, ri = (a, b) if cx[a] < cx[b] else (b, a)
            routes.append([(R[le], cy[a] + off), (L[ri], cy[a] + off)])
            continue
        xa = min(max(cx[b], L[a] + 0.4), R[a] - 0.4) + off
        xb = min(max(cx[a], L[b] + 0.4), R[b] - 0.4) + off
        routes.append([(xa, cy[a]), (xb, cy[b])])
    return routes


def _xy_columns(bus, n):
    if bus is None or len(bus) != n:
        return None
    cols = {str(c).lower(): c for c in bus.columns}
    if "x" not in cols or "y" not in cols:
        return None
    xy = bus[[cols["x"], cols["y"]]].apply(pd.to_numeric, errors="coerce")
    if xy.isna().any().any():
        return None
    xy = xy.to_numpy(dtype=float)
    if np.allclose(xy, np.round(xy)):
        xy = xy * [GRID_X, GRID_Y]
    return xy


def layout(n, edges, bus=None, coords=None, progress=None):
    """Bar centres (cx, cy; cy grows downward), widths and one polyline per
    branch. Returns dict(cx, cy, w, routes). progress(stage, done, total)
    follows the slow part, the stress layout of a big network without
    positions (a background job uses it; whatever it raises stops it)."""
    deg = np.zeros(n, int)
    for a, b in edges:
        deg[a] += 1
        deg[b] += 1
    w = np.array([bar_width(d) for d in deg])
    xy = _xy_columns(bus, n)
    if xy is None and coords is not None and len(coords) == n:
        xy = np.asarray(coords, float)
    if xy is not None:
        cx, cy = xy[:, 0].copy(), xy[:, 1].copy()
    elif n > BIG:
        cx, cy = _stress_rows(n, edges, w, progress or _quiet)
    else:
        types = bus["Type"].to_numpy() if bus is not None else [""] * n
        cx, cy = _layered(n, edges, types, w)
    L, R = cx - w / 2, cx + w / 2
    if n > BIG:
        return dict(cx=cx, cy=cy, w=w, routes=_straight(edges, cx, cy, L, R))

    def free_h(y, x0, x1, skip):
        x0, x1 = min(x0, x1) - 0.2, max(x0, x1) + 0.2
        return not any(abs(cy[i] - y) < 0.5 and L[i] < x1 and R[i] > x0
                       for i in range(n) if i not in skip)

    def free_v(x, y0, y1, skip):
        y0, y1 = min(y0, y1), max(y0, y1)
        return not any(y0 < cy[i] < y1 and L[i] - 0.2 < x < R[i] + 0.2
                       for i in range(n) if i not in skip)

    def zone(i, side):        # where ports may sit on a bar side
        if side == "up":
            return L[i] + LABEL_W, R[i] - END_W
        return L[i] + END_W, R[i] - 0.5

    def clamp(x, i, side):
        z0, z1 = zone(i, side)
        return min(max(x, z0), z1)

    # kind per edge: "h" end to end, "v" straight drop, "a" down-then-across,
    # "b" across-then-down; want[(bus, side)] = [(desired x, edge)]
    kind, want = [], {}
    for k, (a, b) in enumerate(edges):
        if abs(cy[a] - cy[b]) < 0.5:
            kind.append("h")
            continue
        up, lo = (a, b) if cy[a] < cy[b] else (b, a)
        z0 = max(zone(up, "dn")[0], zone(lo, "up")[0])
        z1 = min(zone(up, "dn")[1], zone(lo, "up")[1])
        both = {up, lo}
        if z1 > z0 and free_v((z0 + z1) / 2, cy[up], cy[lo], both):
            x = (z0 + z1) / 2
            kind.append("v")
            want.setdefault((up, "dn"), []).append((x, k))
            want.setdefault((lo, "up"), []).append((x, k))
            continue
        xa = clamp(cx[lo], up, "dn")
        end_lo = L[lo] if xa < cx[lo] else R[lo]
        xb = clamp(cx[up], lo, "up")
        end_up = L[up] if xb < cx[up] else R[up]
        if free_v(xa, cy[up], cy[lo], both) and free_h(cy[lo], xa, end_lo, {lo}):
            kind.append("a")
            want.setdefault((up, "dn"), []).append((xa, k))
        elif free_h(cy[up], end_up, xb, {up}) and free_v(xb, cy[up], cy[lo], both):
            kind.append("b")
            want.setdefault((lo, "up"), []).append((xb, k))
        else:                 # crowded: straight line between two ports
            kind.append("v")
            want.setdefault((up, "dn"), []).append((xa, k))
            want.setdefault((lo, "up"), []).append((xb, k))

    port = {}
    for (i, side), lst in want.items():
        lst = sorted(lst)
        lo_x, hi_x = zone(i, side)
        xs = [min(max(x, lo_x), hi_x) for x, _ in lst]
        for j in range(1, len(xs)):
            xs[j] = max(xs[j], xs[j - 1] + PORT_GAP)
        over = xs[-1] - hi_x
        if over > 0:
            xs = [x - over for x in xs]
        for x, (_, k) in zip(xs, lst):
            port[(k, i)] = x

    pair_seen, routes = {}, []
    for k, (a, b) in enumerate(edges):
        key = (min(a, b), max(a, b))
        nth = pair_seen.get(key, 0)
        pair_seen[key] = nth + 1
        off = 0.22 * nth
        if kind[k] == "h":
            le, ri = (a, b) if cx[a] < cx[b] else (b, a)
            routes.append([(R[le], cy[a] + off), (L[ri], cy[a] + off)])
            continue
        up, lo = (a, b) if cy[a] < cy[b] else (b, a)
        if kind[k] == "v":
            routes.append([(port[(k, up)], cy[up]), (port[(k, lo)], cy[lo])])
        elif kind[k] == "a":
            x = port[(k, up)]
            if L[lo] <= x <= R[lo]:       # the drop lands on the lower bar
                routes.append([(x, cy[up]), (x, cy[lo])])
                continue
            end = L[lo] if x < cx[lo] else R[lo]
            routes.append([(x, cy[up]), (x, cy[lo] + off), (end, cy[lo] + off)])
        else:
            x = port[(k, lo)]
            if L[up] <= x <= R[up]:
                routes.append([(x, cy[up]), (x, cy[lo])])
                continue
            end = L[up] if x < cx[up] else R[up]
            routes.append([(end, cy[up] + off), (x, cy[up] + off), (x, cy[lo])])
    return dict(cx=cx, cy=cy, w=w, routes=routes)


# ------------------------------------------------------------------ data


# ------------------------------------------------------------------ figure
