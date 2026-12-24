"""Test boards of published θJA measurements, rebuilt from the documents and solved by Cuprum's thermal solver (natural
convection and radiation, default constants). Every number here is read from the document named next to it; what a document
does not say is listed in SOURCES under `assumed`.

The geometry of the Fairchild boards comes from their drawings "in actual scale" (page rendered at 600 dpi, 606 px per inch of
board; the copper areas come out within 5 % of the ones their tables declare, tests/test_validation.py checks it)."""
from types import SimpleNamespace

from shapely.geometry import LineString, Point, box
from shapely.ops import unary_union

from cuprum.solvers.thermal_board import run_scenario

MEASURED_TOL = 15.0                 # %: chosen before the first run, from the ±10 % usual in θJA measurements plus drawn geometry
AMBIENT = 25.0
INCH = 25.4

SOURCES = {
    "AN-1028": {
        "title": "Fairchild/onsemi AN-1028, SOT-223 power MOSFET, fig. 3 (top copper curve), sections 3 and 5, appendix B",
        "url": "https://www.onsemi.com/pub/Collateral/AN-1028.pdf",
        "kind": "measured",
        "assumed": "power 1 W (not stated); the drawing says 1 oz, the text 2 oz (2 oz used); the tracks from the pads to their holes, drawn as lines, taken 0.25 mm wide"},
    "AN-1026": {
        "title": "Fairchild/onsemi AN-1026, SuperSOT-6 power MOSFET, fig. 3 (top copper, single device), sections 3 and 5, appendix B",
        "url": "https://www.onsemi.com/pub/Collateral/AN-1026.pdf",
        "kind": "measured",
        "assumed": "power 0.5 W (not stated); 2 oz as in the text; the tracks from the pads to their holes, drawn as lines, taken 0.25 mm wide"},
    "LM1117": {
        "title": "TI LM1117 datasheet SNOS412Q, table 9-2 (SOT-223), figures 9-15, 9-17, 9-18; thermal information",
        "url": "https://www.ti.com/lit/ds/symlink/lm1117.pdf",
        "kind": "measured",
        "assumed": "power 1 W (not stated); board and tracks of AN-1028, which it refers to; 1 oz as its figures say; θJB 10.4 and "
                   "θJC(top) 42.5 K/W of the present part, newer than the table"},
    "64AN140E": {
        "title": "ROHM 64AN140E Rev.001, TO-252, JESD51 boards: tables of sections 2-2 to 2-4, figures 3-1-1-1 and 3-1-2-1",
        "url": "https://fscdn.rohm.com/en/products/databook/applinote/ic/power/linear_regulator/to252_thermal_resistance_information_an-e.pdf",
        "kind": "manufacturer's value, measured or simulated not said",
        "assumed": "power 1 W; θJC is not in this note: 3 K/W to the tab, the value of the TO252-3/5 in ROHM's BDxxC0A "
                   "datasheet (TSZ02201-0T2T0AN00030-1-2 Rev.004, page 7, https://www.farnell.com/datasheets/2296809.pdf); "
                   "values of the curves read from their vector drawing (±1 K/W)"},
}


# ------------------------------------------------------------------- Fairchild boards, "4.5 x 5 in" (drawn 4.63 x 5.02)
FAIRCHILD_W, FAIRCHILD_H = 2808, 3042       # px: the outline as drawn, without the tab of the edge connector
FAIRCHILD_PX = 606.0                # pixels of the 600 dpi render per inch of board
FAIRCHILD_T_MM = 0.062 * INCH       # appendix B


def _mm(rects, centre):
    """Rectangles of a page in px -> board mm, the board outline centred on `centre`."""
    x0, y0 = centre[0] - FAIRCHILD_W / 2, centre[1] - FAIRCHILD_H / 2
    k = INCH / FAIRCHILD_PX
    return [box((a - x0) * k, (b - y0) * k, (c - x0) * k, (d - y0) * k) for a, b, c, d in rects]


# the drawings give the tracks from every pad to a plated hole as lines without a width. From 0.15 to 0.5 mm the θJA of
# the smallest SuperSOT-6 board changes by 2 %; without them it comes out 68 % higher
FAIRCHILD_TRACK_MM = 0.25
FAIRCHILD_HOLE_PX = 16              # radius of the pad of those holes


def _tracks(paths, centre):
    """Tracks along the polylines `paths` (px), each with the pad of the hole it ends on."""
    x0, y0 = centre[0] - FAIRCHILD_W / 2, centre[1] - FAIRCHILD_H / 2
    k = INCH / FAIRCHILD_PX
    out = []
    for path in paths:
        mm = [((x - x0) * k, (y - y0) * k) for x, y in path]
        out.append(LineString(mm).buffer(FAIRCHILD_TRACK_MM / 2, cap_style="flat"))
        out.append(Point(mm[-1]).buffer(FAIRCHILD_HOLE_PX * k))
    return out


def _i_shape(x0, x1, y0, y1, a, b):
    """The I shaped pads of AN-1028: two bars x0..x1 (y0..a and b..y1) joined by the footprint pad, with its pin 2 tongue.
    Returns rectangles; (x0, x1) of the stem are those of the column."""
    stem, tongue = (3401, 3545), (3358, 3545)
    mid = (a + b) // 2
    return [(x0, y0, x1, a), (stem[0], a, stem[1], mid - 21), (tongue[0], mid - 21, tongue[1], mid + 22),
            (stem[0], mid + 22, stem[1], b), (x0, b, x1, y1)]


def _footprint(left, top, mid_bottom, bottom):
    """The 0.066 in² pad under a SOT-223: a rectangle with the tongue of pin 2 on its left."""
    return [(left + 42, top, left + 186, mid_bottom[0]), (left, mid_bottom[0], left + 186, mid_bottom[1]),
            (left + 42, mid_bottom[1], left + 186, bottom)]


def _shift(rects, dx):
    return [(a + dx, b, c + dx, d) for a, b, c, d in rects]


# page 7: top view. Keys are the layout numbers of the drawing
SOT223_TOP = {
    2: _footprint(1309, 1424, (1480, 1525), 1581),
    3: [(1282, 1685, 1523, 1860), (1351, 1860, 1495, 1921), (1309, 1921, 1495, 1964), (1351, 1964, 1495, 2026), (1282, 2026, 1523, 2203)],
    4: [(1220, 2296, 1583, 2528), (1351, 2528, 1495, 2590), (1309, 2590, 1495, 2633), (1351, 2633, 1495, 2694), (1220, 2694, 1583, 2927)],
    5: [(1159, 2997, 1645, 3257), (1351, 3257, 1495, 3318), (1309, 3318, 1495, 3362), (1351, 3362, 1495, 3423), (1159, 3423, 1645, 3683)],
    6: [(3149, 3112, 3754, 3393), (3401, 3393, 3545, 3454), (3358, 3454, 3545, 3498), (3401, 3498, 3545, 3559), (3149, 3559, 3754, 3842)],
    12: _footprint(1308, 3778, (3835, 3879), 3936),
    13: [(3332, 1066, 3572, 1147), (3401, 1147, 3545, 1207), (3358, 1207, 3545, 1251), (3401, 1251, 3545, 1312), (3332, 1312, 3573, 1393)],
    14: [(3270, 1494, 3633, 1603), (3400, 1603, 3544, 1663), (3358, 1663, 3544, 1706), (3400, 1706, 3544, 1767), (3270, 1767, 3633, 1876)],
    15: [(3240, 1980, 3662, 2118), (3400, 2118, 3544, 2179), (3358, 2179, 3544, 2222), (3400, 2222, 3544, 2284), (3240, 2284, 3662, 2423)],
    16: [(3209, 2518, 3693, 2681), (3400, 2681, 3544, 2741), (3358, 2741, 3544, 2785), (3400, 2785, 3544, 2845), (3209, 2845, 3693, 3008)],
    **{n: _footprint(2295, y, (y + 57, y + 101), y + 158) for n, y in ((7, 1284), (8, 1679), (9, 2180), (10, 2775), (11, 3443))},
}
# page 8: bottom view, so mirrored and 75 px higher on its page
SOT223_BOTTOM = [
    (1385, 992, 1626, 1073), (1413, 1073, 1557, 1133), (1413, 1133, 1599, 1177), (1413, 1177, 1557, 1238), (1385, 1238, 1626, 1319),
    (2459, 1179, 2679, 1399), (1325, 1420, 1688, 1528), (1414, 1528, 1557, 1588), (1414, 1588, 1600, 1631), (1414, 1631, 1557, 1693),
    (1325, 1693, 1688, 1802), (2395, 1509, 2744, 1858), (1295, 1905, 1718, 2044), (1414, 2044, 1557, 2104), (1414, 2104, 1600, 2148),
    (1414, 2148, 1557, 2209), (1295, 2209, 1718, 2348), (2348, 1962, 2789, 2404), (1265, 2443, 1748, 2606), (1414, 2606, 1557, 2666),
    (1414, 2666, 1600, 2710), (1414, 2710, 1557, 2770), (1265, 2770, 1748, 2933), (2310, 2521, 2828, 3038), (2277, 3154, 2862, 3739),
    (3463, 3703, 3607, 3759), (3463, 3759, 3649, 3802), (3463, 3802, 3607, 3860)]
SOT223_CENTRE = {1: (1402, 1213), 2: (1402, 1503), 3: (1402, 1943), 4: (1402, 2612), 5: (1402, 3340), 6: (3451, 3476)}
SOT223_AREA_IN2 = {2: 0.066, 3: 0.3, 4: 0.53, 5: 0.76, 6: 1.0}
# px from the centre of the part to the holes of its tracks, along x
SOT223_REACH = {1: 182, 2: 182, 3: 182, 4: 272, 5: 272, 6: 334}


def _sot223_tracks(n):
    cx, cy = SOT223_CENTRE[n]
    reach = SOT223_REACH[n]
    pins = [[(cx - 76, cy + pad), (cx - reach + 12, cy + pad), (cx - reach, cy + hole)]
            for pad, hole in ((-54, -61), (1, 0), (55, 60))]
    return pins + [[(cx + 75, cy), (cx + reach, cy)]]


# AN-1028 fig. 3, top copper curve; LM1117 table 9-2, SOT-223 column
AN1028_THETA = {2: 86.2, 3: 59.8, 4: 49.9, 5: 43.7, 6: 38.9}
LM1117_THETA = {2: 123.0, 3: 84.0, 4: 75.0, 5: 69.0, 6: 66.0}


def _sot223_pads(cx, cy):
    """(tab, pins 1, 2, 3) of the footprint of the drawing, px, around the cross that marks the part."""
    return [(cx + 61, cy - 40, cx + 88, cy + 41)] + [(cx - 90, cy + a, cx - 63, cy + b) for a, b in ((-67, -41), (-12, 14), (42, 68))]


# AN-1026 page 7: layouts 1 to 6 of the SuperSOT-6 board. Centre of the part, pads (three above, three below)
SOT6_CENTRE = {n: (1252, y) for n, y in ((2, 1818), (3, 2243), (4, 2667), (5, 3153), (6, 3745))}


# px from the centre of the part to the holes of its tracks, above and below
SOT6_REACH = {2: (153, 150), 3: (153, 150), 4: (153, 150), 5: (214, 210), 6: (274, 271)}


def _sot6_tracks(n):
    cx, cy = SOT6_CENTRE[n]
    up, down = SOT6_REACH[n]
    out = []
    for side, reach in ((-1, up), (1, down)):
        for pad, hole in ((-23, -61), (0, 0), (23, 60)):
            bend = [(cx + pad, cy + side * (reach - abs(hole - pad)))] if hole != pad else []
            out.append([(cx + pad, cy + side * 33), *bend, (cx + hole, cy + side * reach)])
    return out


def _sot6_h(x0, x1, y0, y1, cy):
    """An H pad of the SuperSOT-6 board: two slabs and the crossbar, with the tongues to the drain pads."""
    return [(x0, y0, 1215, y1), (1290, y0, x1, y1), (1215, cy - 13, 1290, cy + 13), (1245, cy - 43, 1259, cy - 13),
            (1215, cy + 13, 1259, cy + 44)]


SOT6_TOP = {
    2: [(1245, 1774, 1259, 1804), (1217, 1804, 1287, 1831), (1217, 1831, 1259, 1861)],
    3: _sot6_h(1167, 1335, 2168, 2317, 2243), 4: _sot6_h(1139, 1365, 2562, 2773, 2667),
    5: _sot6_h(1071, 1433, 3002, 3303, 3153), 6: _sot6_h(1047, 1456, 3533, 3956, 3745),
}
SOT6_AREA_IN2 = {2: 0.01, 3: 0.05, 4: 0.1, 5: 0.25, 6: 0.4}
AN1026_THETA = {2: 144.2, 3: 117.9, 4: 107.0, 5: 92.8, 6: 85.4}      # fig. 3, top copper curve


def _sot6_pads(cx, cy):
    return [(cx + dx - 3, cy + dy - 7, cx + dx + 3, cy + dy + 7) for dy in (-33, 33) for dx in (-23, 0, 23)]


# --------------------------------------------------------------------------------------------- the solve
def _board(outline, copper, pads, vias=()):
    """What run_scenario reads of a board: copper {layer: [shapes]}, the pads of the heated part, vias (x, y, drill)."""
    layers = list(copper)
    merged = {n: unary_union(g) for n, g in copper.items()}
    part = SimpleNamespace(pads=[SimpleNamespace(shapes={layers[0]: g}, x=g.centroid.x, y=g.centroid.y) for g in pads])
    return SimpleNamespace(bbox=outline.bounds, outline=outline, copper=lambda net, layer: merged[layer],
                           footprint=lambda ref: part, pads=lambda: [],
                           vias=[SimpleNamespace(net="", x=x, y=y, drill=d, layers=(layers[0], layers[-1])) for x, y, d in vias])


def theta(board, copper_um, thickness_mm, watts, theta_jb=0.0, package=None, gaps=None):
    """θJA (K/W) Cuprum gives: the junction temperature of its report for the part, over the power. Returns (θJA, result)."""
    names = list(copper_um)
    gaps = gaps or [(thickness_mm - sum(copper_um.values()) * 1e-3) / (len(names) - 1)] * (len(names) - 1)
    stack = SimpleNamespace(names=names, copper_um=copper_um, gaps_mm=gaps)
    res = run_scenario("main", board, stack, thickness_mm, {"U1": watts}, [], None,
                       {"ambient": AMBIENT, "airflow": "natural", "speed": 0.0}, copper_loss=False,
                       packages={"U1": package} if package else None)
    part = res.parts["U1"]
    junction = part["t_junction"] if package else part["t_board"] + watts * theta_jb
    return (junction - AMBIENT) / watts, res


SOT223_PAGE, SOT223_BACK_PAGE, SOT6_PAGE = (2472, 2499), (2484, 2424.5), (2292, 2604)     # centre of the outline, px


def _fairchild(layouts, at, copper_top, copper_bottom, pads, tracks, bottom_at=SOT223_BACK_PAGE):
    """A Fairchild board: the layouts of the top view on the page centred at `at`, more copper (px), and the pads of the part."""
    width, height = FAIRCHILD_W * INCH / FAIRCHILD_PX, FAIRCHILD_H * INCH / FAIRCHILD_PX
    top = _mm([r for rs in layouts.values() for r in rs] + copper_top, at) + _tracks(tracks, at)
    bottom = [box(width - b.bounds[2], b.bounds[1], width - b.bounds[0], b.bounds[3])
              for b in _mm(copper_bottom, bottom_at)]
    outline = box(0, 0, width, height)
    return _board(outline, {"F.Cu": top + _mm(pads, at), "B.Cu": bottom or [box(0, 0, 0.01, 0.01)]}, _mm(pads, at))


def sot223(layout, um, **kw):
    """θJA of a SOT-223 on layout `layout` of the AN-1028 board with `um` of copper."""
    cx, cy = SOT223_CENTRE[layout]
    every = [r for n in SOT223_CENTRE for r in _sot223_pads(*SOT223_CENTRE[n])]
    at = SOT223_PAGE
    tracks = [t for n in SOT223_CENTRE for t in _sot223_tracks(n)]
    board = _fairchild(SOT223_TOP, at, every, SOT223_BOTTOM, _sot223_pads(cx, cy), tracks)
    # the heat goes into the drain: the tab and pin 2
    pads = _sot223_pads(cx, cy)
    part = SimpleNamespace(pads=[SimpleNamespace(shapes={"F.Cu": g}, x=g.centroid.x, y=g.centroid.y)
                                 for g in _mm([pads[0], pads[2]], at)])
    board.footprint = lambda ref: part
    package = kw.pop("package", None)
    if package:
        body = _mm([(cx - 42, cy - 77, cx + 42, cy + 78)], at)[0]     # 3.5 x 6.5 mm (TO-261) at 606 px/in
        package = dict(package, box=body.bounds, side="F")
    return theta(board, {"F.Cu": um, "B.Cu": um}, FAIRCHILD_T_MM, kw.pop("watts", 1.0), package=package, **kw)


def sot6(layout, watts=0.5):
    """θJA of a SuperSOT-6 (θJC 30 K/W to the drain leads, AN-1026 fig. 1) on layout `layout` of its board."""
    cx, cy = SOT6_CENTRE[layout]
    pads = _sot6_pads(cx, cy)
    at = SOT6_PAGE
    every = [r for c in SOT6_CENTRE.values() for r in _sot6_pads(*c)]
    board = _fairchild(SOT6_TOP, at, every, [], pads, [t for n in SOT6_CENTRE for t in _sot6_tracks(n)])
    # drain: top middle, bottom left and middle (under the copper of the drawing)
    part = SimpleNamespace(pads=[SimpleNamespace(shapes={"F.Cu": g}, x=g.centroid.x, y=g.centroid.y)
                                 for g in _mm([pads[1], pads[3], pads[4]], at)])
    board.footprint = lambda ref: part
    return theta(board, {"F.Cu": 70.0, "B.Cu": 70.0}, FAIRCHILD_T_MM, watts, theta_jb=30.0)


# --------------------------------------------------------------------------------------------- ROHM, JESD51 boards
ROHM_1S = {49: 132.2, 300: 62.0, 600: 46.7, 1200: 35.0}       # mm² of top copper
ROHM_2S = {100: 89.9, 600: 53.8, 1200: 43.1, 5505: 30.6}      # mm² of bottom copper, 2 layers with vias
ROHM_2S2P = 23.2
ROHM_THETA_JC = 3.0                 # K/W, junction to the tab (SOURCES)
ROHM_TOP = {49: (7.0, 7.0), 300: (20.0, 15.0), 600: (30.0, 20.0), 1200: (40.0, 30.0)}   # mm, as drawn in figure 3-1-1-4
ROHM_BOTTOM = {100: 10.0, 600: 24.5, 1200: 34.6, 5505: 74.2}  # mm, side of the square
ROHM_X, ROHM_Y = 38.1, 35.6                                   # centre of the 7 x 7 mm tab pad, from the drawings


def rohm(area, layers=1, watts=1.0):
    """θJA of the TO-252 on the JESD51 board of 76.2 x 114.3 mm. layers: 1 (1s), 2 (vias to a bottom square of `area` mm²)
    or 4 (2s2p)."""
    cx, cy = ROHM_X, ROHM_Y
    tab = box(cx - 3.5, cy - 3.5, cx + 3.5, cy + 3.5)
    leads = [box(cx + s * 2.3 - 0.75, cy + 5.0, cx + s * 2.3 + 0.75, cy + 7.5) for s in (-1, 1)]
    tracks = [box(cx + s * 2.3 - 0.127, cy + 7.5, cx + s * 2.3 + 0.127, 110.0) for s in (-1, 1)]
    w, h = ROHM_TOP[area] if layers == 1 else (7.0, 7.0)
    top = [box(cx - w / 2, cy + 3.5 - h, cx + w / 2, cy + 3.5), tab, *leads, *tracks]
    outline = box(0, 0, 76.2, 114.3)
    via = [(cx - 3.0 + 1.2 * i, cy - 3.0 + 1.2 * j, 0.30) for i in range(6) for j in range(6)]
    plane = box(1.0, 1.0, 75.2, 75.2)
    if layers == 1:
        board = _board(outline, {"F.Cu": top, "B.Cu": [box(0, 0, 0.01, 0.01)]}, [tab])
        return theta(board, {"F.Cu": 70.0, "B.Cu": 0.001}, 1.57, watts, theta_jb=ROHM_THETA_JC)
    if layers == 2:
        side = ROHM_BOTTOM[area]
        bottom = plane if area == 5505 else box(cx - side / 2, cy - side / 2, cx + side / 2, cy + side / 2)
        board = _board(outline, {"F.Cu": top, "B.Cu": [bottom]}, [tab], via)
        return theta(board, {"F.Cu": 70.0, "B.Cu": 70.0}, 1.6, watts, theta_jb=ROHM_THETA_JC)
    # the power plane keeps 0.6 mm or more from the vias (figure 2-4-2)
    copper = {"F.Cu": top, "In1.Cu": [plane], "In2.Cu": [plane.difference(box(cx - 3.8, cy - 3.8, cx + 3.8, cy + 3.8))],
              "B.Cu": [plane]}
    board = _board(outline, copper, [tab], via)
    return theta(board, {"F.Cu": 70.0, "In1.Cu": 35.0, "In2.Cu": 35.0, "B.Cu": 70.0}, 1.6, watts, theta_jb=ROHM_THETA_JC)


def _an1028():
    for n, ref in AN1028_THETA.items():
        yield f"SOT-223 MOSFET, {SOT223_AREA_IN2[n]:g} in² top", ref, sot223(n, 70.0, theta_jb=12.0)[0]


def _lm1117():
    for n, ref in LM1117_THETA.items():
        yield f"SOT-223 LM1117, {SOT223_AREA_IN2[n]:g} in² top", ref, sot223(n, 35.0, package={"theta_jb": 10.4, "theta_jc": 42.5})[0]


def _an1026():
    for n, ref in AN1026_THETA.items():
        yield f"SuperSOT-6, {SOT6_AREA_IN2[n]:g} in² top", ref, sot6(n)[0]


def _rohm():
    for area, ref in ROHM_1S.items():
        yield f"TO-252, JESD51 1 layer, {area} mm² top", ref, rohm(area)[0]
    for area, ref in ROHM_2S.items():
        yield f"TO-252, 2 layers with vias, {area} mm² bottom", ref, rohm(area, 2)[0]
    yield "TO-252, JESD51 2s2p (4 layers)", ROHM_2S2P, rohm(49, 4)[0]


# {source: its cases as (case, reference θJA, Cuprum θJA)}: every one whose geometry the document fixes
GROUPS = {"AN-1028": _an1028, "LM1117": _lm1117, "AN-1026": _an1026, "64AN140E": _rohm}
