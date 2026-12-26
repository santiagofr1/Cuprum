"""Test boards of published θJA measurements, rebuilt from the documents and solved by Cuprum's thermal solver (natural
convection and radiation, default constants). Every number here is read from the document named next to it; what a document
does not say is listed in SOURCES under `assumed`.

The geometry of the Fairchild boards comes from their drawings "in actual scale" (page rendered at 600 dpi, 606 px per inch of
board; the copper areas come out within 5 % of the ones their tables declare, tests/test_validation.py checks it)."""
from types import SimpleNamespace

from shapely.geometry import LineString, Point, Polygon, box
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
    "AN-1520": {
        "title": "TI AN-1520 (SNVA183B), LM2652 on four layer 2.65 x 3.4 in boards of 2/1/1/2 oz: table 2, still air",
        "url": "https://www.ti.com/lit/an/snva183b/snva183b.pdf",
        "kind": "measured",
        "assumed": "board 1.6 mm, flat; ambient 22 °C (the note says 20 to 25); the layouts only as photographs: exposed pad "
                   "3 x 5.5 mm with 3 x 7 vias of 0.2 mm, more ground vias of 0.46 mm past the ends of the package, inner planes "
                   "full, cross hatch of 50 % on a 2 mm pitch, pins not wired; θJB 2 and θJC(top) 20 K/W (not in the note); "
                   "emissivity of a solder mask, though the Ideal board has none"},
    "AN50019": {
        "title": "Nexperia AN50019, LFPAK MOSFETs on 70 x 50 x 1.6 mm boards with 1 in² planes of 70 µm: table 2, still air",
        "url": "https://assets.nexperia.com/documents/application-note/AN50019.pdf",
        "kind": "measured",
        "assumed": "power 1 W (not stated; 0.5 to 2 W moves θJA by up to 10 %), flat, plane and part in the middle, vias of "
                   "0.3 mm on a 1.2 mm pitch over the whole plane, sizes of the mounting bases and bodies and θJB from the "
                   "package family, not from a part number; LFPAK56D left out (which die is heated is not stated)"},
    "SLVAE85A": {
        "title": "TI SLVAE85A, three LDOs on 76.2 mm (3 in) four layer boards: table B-1 (power, highest ambient before thermal "
                 "shutdown), figures of appendix A",
        "url": "https://www.ti.com/lit/pdf/slvae85",
        "kind": "measured",
        "assumed": "board 1.6 mm with its layers evenly spaced (thickness not stated), flat in still air; the junction shuts down "
                   "at the ambient of the 0 W point of the same row, and each case is its point of most power, at that ambient; "
                   "copper read from the drawings (±0.15 mm), tracks 0.3 and 0.6 mm, without the wires soldered to the board; "
                   "plating of 25 µm (the note says 17); θJB and θJC(top) of the present datasheets (TPS745 DRV 44.8 and 98.7, "
                   "TPS7B82-Q1 KVU 9.9 and 39.9, TLV755P DBV JEDEC 64.4 and 118.4 K/W), heat under all the pads; other boards of the "
                   "TO-252: planes 1 mm from the edge, 0.5 mm from the plated holes of the signals, 7 x 8 vias under the tab "
                   "(7 x 10 on the last two), stitching vias of the last on a 6.35 mm staggered pitch"},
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


def theta(board, copper_um, thickness_mm, watts, theta_jb=0.0, package=None, gaps=None, ambient=AMBIENT):
    """θJA (K/W) Cuprum gives: the junction temperature of its report for the part, over the power. Returns (θJA, result)."""
    names = list(copper_um)
    gaps = gaps or [(thickness_mm - sum(copper_um.values()) * 1e-3) / (len(names) - 1)] * (len(names) - 1)
    stack = SimpleNamespace(names=names, copper_um=copper_um, gaps_mm=gaps)
    res = run_scenario("main", board, stack, thickness_mm, {"U1": watts}, [], None,
                       {"ambient": ambient, "airflow": "natural", "speed": 0.0}, copper_loss=False,
                       packages={"U1": package} if package else None)
    part = res.parts["U1"]
    junction = part["t_junction"] if package else part["t_board"] + watts * theta_jb
    return (junction - ambient) / watts, res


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


# --------------------------------------------------------------------------------------------- TI SLVAE85A, 3 x 3 in boards
# Coordinates are pixels of the pages of appendix A rendered at 330 dpi, cropped so that the outline of the top layer of a
# page starts at TI_ORIGIN[part] and is TI_WIDTH[part] wide; the bottom layer is brought to them by its plated holes.
TI_SIDE = 76.2
TI_ORIGIN = {"TPS745": (23, 134), "TPS7B82": (21, 21), "TLV755P": (23, 27)}
TI_WIDTH = {"TPS745": 1012, "TPS7B82": 1022, "TLV755P": 1012}
TI_THIN, TI_THICK, TI_DRILL = 0.3, 0.6, 0.254            # mm
# θJB, θJC(top) K/W; body (mm) of the package, centred on TI_CENTRE
TI_PACKAGE = {"TPS745": (44.8, 98.7, 2.0, 2.0), "TPS7B82": (9.9, 39.9, 6.6, 6.1), "TLV755P": (64.4, 118.4, 1.6, 2.9)}
TI_CENTRE = {"TPS745": (529.5, 639.5), "TPS7B82": (532, 552), "TLV755P": (532, 536)}
# table B-1: (W, ambient of the point of most power, ambient of the 0 W point = junction at shutdown)
TI_POINTS = {"TPS745": (0.90, 23, 175), "TPS7B82": (1.70, 27, 182), "TLV755P": (0.62, 24, 165)}
TI_TO252 = {"internally disconnected": (1.95, 88, 178), "JEDEC high-K": (3.01, 84, 180), "thermally enhanced": (3.51, 84, 178),
            "thermally saturated": (3.62, 82, 177)}


def _ti_mm(part):
    (x0, y0), k = TI_ORIGIN[part], TI_SIDE / TI_WIDTH[part]
    return lambda x, y: ((x - x0) * k, (y - y0) * k)


def _ti_copper(part, pads, thin=(), thick=()):
    mm = _ti_mm(part)
    out = [box(*mm(a, b), *mm(c, d)) for a, b, c, d in pads]
    for paths, width in ((thin, TI_THIN), (thick, TI_THICK)):
        out += [LineString([mm(*p) for p in path]).buffer(width / 2) for path in paths]
    return out


def ti_board(part, top_pads, top_thin, top_thick, part_pads, bottom_thin, vias, layers=None):
    """A board: top and bottom copper of the 1S0P layout, and the plated holes; the inner layers have no copper.
    `layers(top, bottom)` changes them into the four layers of another layout."""
    mm = _ti_mm(part)
    holes = [mm(*v) for v in vias]
    ring = [Point(h).buffer(0.25) for h in holes]
    top = _ti_copper(part, top_pads + part_pads, top_thin, top_thick) + ring
    bottom = _ti_copper(part, [], bottom_thin) + ring
    none = [box(0, 0, 0.01, 0.01)]
    top, inner1, inner2, bottom = layers(top, bottom) if layers else (top, none, none, bottom)
    board = _board(box(0, 0, TI_SIDE, TI_SIDE), {"F.Cu": top, "In1.Cu": inner1, "In2.Cu": inner2, "B.Cu": bottom},
                   _ti_copper(part, part_pads), [(x, y, TI_DRILL) for x, y in holes])
    return board


def ti(part, board, point):
    """(θJA measured, θJA of Cuprum) of a part on a board at a point of table B-1."""
    watts, ambient, shutdown = point
    theta_jb, theta_jc, w, h = TI_PACKAGE[part]
    cx, cy = _ti_mm(part)(*TI_CENTRE[part])
    package = {"theta_jb": theta_jb, "theta_jc": theta_jc, "box": (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2), "side": "F"}
    mine = theta(board, {"F.Cu": 70.0, "In1.Cu": 35.0, "In2.Cu": 35.0, "B.Cu": 70.0}, 1.6, watts,
                 package=package, ambient=float(ambient))[0]
    return (shutdown - ambient) / watts, mine


def _pins(xs, ys, w, h):
    return [(x - w / 2, y - h / 2, x + w / 2, y + h / 2) for x in xs for y in ys]


def _tps745():
    top = [(194, 168, 255, 225), (800, 168, 864, 225), (397, 172, 461, 218), (599, 172, 662, 218), (31, 476, 140, 551),
           (917, 476, 1027, 551), (31, 728, 140, 803), (918, 728, 1027, 803), (44, 597, 92, 614), (84, 630, 130, 648),
           (44, 664, 92, 682), (567, 594, 581, 608), (588, 594, 602, 608), (455, 622, 468, 636), (455, 643, 468, 657),
           (561, 622, 575, 636), (561, 643, 575, 657), (590, 622, 603, 636), (590, 643, 603, 657), (620, 632, 630, 642),
           (620, 652, 630, 662), (475, 742, 488, 760), (475, 767, 488, 781), (956, 848, 974, 888), (989, 896, 1007, 935),
           (194, 1060, 257, 1107), (397, 1060, 460, 1107), (598, 1060, 662, 1107), (801, 1060, 865, 1107)]
    thin = [[(225, 225), (225, 250), (85, 390), (85, 476)], [(428, 218), (428, 455)], [(630, 218), (630, 455)],
            [(832, 225), (832, 248), (972, 388), (972, 476)], [(68, 551), (68, 597)], [(68, 682), (68, 728)],
            [(130, 639), (428, 639), (475, 639), (485, 630), (515, 630)], [(462, 625), (480, 601), (528, 601)],
            [(528, 515), (528, 630)], [(442, 625), (462, 625)], [(515, 639), (482, 639)],
            [(544, 630), (560, 630), (568, 622), (568, 608)], [(544, 639), (580, 639), (597, 622), (597, 600)],
            [(597, 622), (608, 622), (625, 637)], [(517, 650), (517, 938), (428, 1027), (428, 1060)],
            [(542, 650), (542, 940), (630, 1027), (630, 1060)], [(442, 730), (442, 810), (226, 1025), (226, 1060)],
            [(617, 730), (617, 810), (832, 1025), (832, 1060)], [(482, 730), (482, 745)], [(482, 778), (482, 807)],
            [(682, 808), (790, 915), (992, 915)], [(965, 803), (965, 850)]]
    thick = [[(140, 515), (917, 515)], [(100, 765), (173, 765), (287, 650), (515, 650)],
             [(543, 650), (771, 650), (885, 765), (960, 765)]]
    # DRV: the thermal pad and three pins on each side
    part = [(522, 628, 537, 651), *_pins((516.5, 542.5), (630.9, 639.5, 648.1), 6, 4)]
    vias = [(428, 455), (630, 455), (442, 625), (428, 639), (482, 639), (528.5, 634.6), (528.5, 644.4), (567.6, 615),
            (442, 730), (482, 730), (617, 730), (482, 807), (682, 808)]
    bottom = [[(428, 455), (428, 639)], [(442, 625), (442, 730)], [(630, 455), (608, 455), (482, 582), (482, 638)],
              [(482, 639), (482, 730)], [(568, 615), (617, 665), (617, 730)], [(482, 807), (682, 807)]]
    return ti_board("TPS745", top, thin, thick, part, bottom, vias)


def _tps7b82(layers=None, more_vias=()):
    top = [(401, 54, 466, 112), (605, 54, 671, 112), (28, 369, 138, 445), (926, 369, 1036, 445), (28, 625, 138, 702),
           (926, 625, 1036, 702), (42, 492, 89, 509), (81, 526, 128, 544), (42, 561, 89, 578), (443, 556, 465, 574),
           (443, 583, 465, 601), (600, 555, 627, 574), (600, 583, 627, 601), (192, 964, 257, 1011), (398, 964, 462, 1011),
           (603, 964, 667, 1011), (808, 964, 872, 1011)]
    thin = [[(671, 84), (828, 84), (981, 237), (981, 369)], [(432, 112), (432, 145)], [(65, 445), (65, 500)],
            [(65, 570), (65, 625)], [(128, 534), (138, 534)], [(496, 499), (472, 499), (453, 518), (453, 556)],
            [(568, 499), (592, 499), (611, 518), (611, 556)], [(431, 565), (443, 565)], [(627, 565), (636, 565)],
            [(516, 560), (516, 575)], [(501, 605), (501, 857), (431, 927), (431, 964)],
            [(563, 605), (563, 858), (634, 928), (634, 964)], [(430, 690), (430, 721), (225, 926), (225, 964)],
            [(636, 690), (636, 716), (840, 920), (840, 964)]]
    thick = [[(100, 407), (960, 407)], [(100, 663), (188, 663), (258, 592), (507, 592)],
             [(564, 592), (826, 592), (897, 663), (960, 663)]]
    part = [(494, 459, 570, 540), (496, 573, 507, 611), (511, 573, 522, 611), (542, 573, 553, 611), (557, 573, 568, 611)]
    # 7 x 8 thermal vias under the tab, and the ends of the tracks
    vias = [(532 + 10.3 * (i - 3), 499.5 + 10.3 * (j - 3.5)) for i in range(7) for j in range(8)]
    vias += [(430, 140), (138, 534), (430, 565), (516, 560), (636, 565), (430, 690), (636, 690), *more_vias]
    bottom = [[(138, 534), (430, 534)], [(430, 140), (430, 534), (454, 558), (516, 558)], [(430, 565), (430, 690)],
              [(636, 565), (636, 690)]]
    return ti_board("TPS7B82", top, thin, thick, part, bottom, vias, layers)


def _tlv755p():
    top = [(195, 64, 258, 111), (398, 64, 461, 111), (601, 64, 665, 111), (805, 64, 869, 111), (31, 371, 141, 446),
           (923, 371, 1033, 446), (31, 625, 141, 701), (923, 625, 1033, 701), (84, 493, 131, 510), (44, 526, 91, 545),
           (84, 561, 131, 578), (457, 511, 471, 531), (457, 537, 470, 556), (588, 511, 607, 531), (588, 537, 606, 556),
           (398, 960, 461, 1007), (601, 960, 665, 1007)]
    thin = [[(225, 111), (225, 145), (485, 405), (485, 443)], [(430, 111), (430, 145), (509, 224), (509, 522)],
            [(632, 111), (632, 145), (554, 224), (554, 522)], [(836, 111), (836, 145), (577, 405), (577, 443)],
            [(107, 449), (107, 495)], [(107, 595), (107, 625)], [(91, 535), (142, 535)], [(532, 536), (532, 663)],
            [(513, 536), (577, 536), (590, 548)], [(463, 548), (475, 548), (485, 537), (508, 537)],
            [(485, 558), (497, 548), (508, 548)], [(430, 927), (430, 960)],
            [(665, 984), (800, 984), (978, 805), (978, 701)]]
    thick = [[(100, 408), (200, 408), (313, 522), (510, 522)], [(553, 522), (751, 522), (865, 408), (960, 408)],
             [(100, 663), (960, 663)]]
    part = [*_pins((513, 550), (523, 548), 14, 8), *_pins((513,), (536,), 14, 8)]
    vias = [(486, 443), (577, 443), (485, 537), (577, 537), (485, 558), (142, 535), (430, 927)]
    bottom = [[(486, 443), (486, 535)], [(577, 443), (577, 535)], [(142, 535), (463, 535), (486, 558)],
              [(486, 558), (486, 871), (430, 927)]]
    return ti_board("TLV755P", top, thin, thick, part, bottom, vias)


def _to252_layout(layout):
    """The other four boards of the TO-252: the top traces of the 1S0P one, and planes read from the figures (mm). Planes keep
    1 mm from the edge and 0.5 mm from the plated holes of the signals."""
    mm = _ti_mm("TPS7B82")
    ends = [mm(*v) for v in ((430, 140), (138, 534), (430, 565), (516, 560), (636, 565), (430, 690), (636, 690))]
    anti = unary_union([Point(h).buffer(0.75) for h in ends])
    plane = box(0.95, 0.95, 75.25, 75.25)
    routes = [[mm(*p) for p in path] for path in
              ([(138, 534), (430, 534)], [(430, 140), (430, 534), (454, 558), (516, 558)], [(430, 565), (430, 690)],
               [(636, 565), (636, 690)])]
    routed = [plane.difference(unary_union([LineString(r).buffer(0.45) for r in routes]).union(anti)),
              *[LineString(r).buffer(TI_THIN / 2) for r in routes]]           # the signals on inner layer 2
    medium = box(21.5, 21.3, 54.7, 53.1).difference(anti)
    array = box(35.6, 32.6, 40.9, 38.6)
    above = [(532 + 10.3 * (i - 3), 499.5 + 10.3 * (j - 3.5)) for i in range(7) for j in (-2, -1)]     # two more rows
    more = []
    if layout == "internally disconnected":
        cuts = [box(x - 0.1, 0, x + 0.1, TI_SIDE) for x in (10.4, 19.7, 29.0, 38.3, 47.6, 56.9, 66.3)]
        strips = [plane.difference(unary_union([*cuts, box(0, 38.2, TI_SIDE, 38.4), array, anti]))]
        layers = lambda top, bottom: (top, strips, strips, bottom + [box(35.5, 31.7, 41.2, 39.8)])
    elif layout == "JEDEC high-K":
        layers = lambda top, bottom: (top, [plane.difference(anti)], [routed[0].difference(array), *routed[1:]], [medium])
    elif layout == "thermally enhanced":
        small = box(35.3, 30.7, 41.2, 38.8)
        halves = plane.difference(unary_union([box(38.1, 0, 38.3, TI_SIDE), small.buffer(0.2), anti]))
        layers = lambda top, bottom: (top + [box(31.1, 30.8, 46.1, 40.9)], [halves, small], routed, [medium])
        more = above
    else:       # thermally saturated: planes on every layer and vias all over the board, on a staggered 6.35 mm pitch
        k = TI_SIDE / 1030                                                          # px of this page's top layer to mm
        at = lambda x, y: ((x - 16) * k, (y - 22) * k)
        gaps = [LineString([at(*p) for p in path]).buffer(0.125) for path in
                ([(28, 576), (505, 576)], [(555, 576), (1033, 576)], [(139, 708), (262, 708), (499, 622)],
                 [(565, 622), (798, 708), (925, 708)])]
        gaps += [LineString([at(*p) for p in path]).buffer(0.4) for path in
                 ([(427, 698), (427, 726), (220, 933), (220, 968)], [(499, 697), (499, 862), (427, 934), (427, 968)],
                  [(560, 697), (560, 862), (634, 934), (634, 968)], [(633, 697), (633, 726), (838, 933), (838, 968)])]
        pour = plane.difference(unary_union([*gaps, anti]))
        stitch = [at(95 + 86 * i + 43 * (j % 2), 95 + 86 * j) for i in range(11) for j in range(11) if 95 + 86 * i + 43 * (j % 2) < 1010]
        keep_off = unary_union([*gaps, anti, box(30, 28, 47, 48)])
        (x0, y0), s = TI_ORIGIN["TPS7B82"], TI_WIDTH["TPS7B82"] / TI_SIDE
        more = above + [(x * s + x0, y * s + y0) for x, y in stitch if not keep_off.intersects(Point(x, y))]
        layers = lambda top, bottom: (top + [pour], [plane.difference(anti)], routed, [plane.difference(anti)])
    return _tps7b82(layers, more)


TI_BOARDS = {"TPS745": _tps745, "TPS7B82": _tps7b82, "TLV755P": _tlv755p}


def _slvae85():
    for part, package in (("TPS745", "WSON 2x2"), ("TPS7B82", "TO-252"), ("TLV755P", "SOT-23")):
        reference, mine = ti(part, TI_BOARDS[part](), TI_POINTS[part])
        yield f"{part} ({package}), 1S0P", reference, mine
    for layout, point in TI_TO252.items():
        reference, mine = ti("TPS7B82", _to252_layout(layout), point)
        yield f"TPS7B82 (TO-252), {layout}", reference, mine


# TI AN-1520 (SNVA183B), table 2 in still air: LM2652 (28 pin exposed pad TSSOP) on 2.65 x 3.4 in four layer boards, {W: θJA}
AN1520_SIZE = (2.65 * INCH, 3.4 * INCH)
AN1520 = {"Ideal": {0.5: 27.7, 1.0: 26.7, 1.5: 25.9, 2.0: 25.5}, "Real#3": {0.5: 26.4, 1.0: 25.9, 1.5: 25.4, 2.0: 25.0}}


def _an1520_board(kind):
    width, height = AN1520_SIZE
    cx, cy = width / 2, height / 2
    pad = box(cx - 1.5, cy - 2.75, cx + 1.5, cy + 2.75)
    pins = [box(cx + s * 2.85 - 0.75, cy - 4.425 + 0.65 * i, cx + s * 2.85 + 0.75, cy - 4.025 + 0.65 * i)
            for s in (-1, 1) for i in range(14)]
    clear = unary_union(pins).buffer(0.25)
    plane = box(1, 1, width - 1, height - 1)
    vias = [(cx + 0.8 * (i - 1), cy + 0.75 * (j - 3), 0.2) for i in range(3) for j in range(7)]
    if kind == "Ideal":
        top = bottom = None
        vias += [(cx + 1.2 * (i - 1.5), cy + s * (5.0 + 1.2 * j), 0.46) for s in (-1, 1) for i in range(4) for j in range(3)]
    else:       # ground of 2 x 0.0663 in² with the pad, half beyond each end of the package; 50 % cross hatch elsewhere
        reach = 2.75 + 2.1 + (85.5 - 16.5) / 2 / 6.0
        bones = [box(cx - 3, cy + 2.75, cx + 3, cy + reach).difference(clear), box(cx - 3, cy - reach, cx + 3, cy - 2.75).difference(clear)]
        pitch, wide = 2.0, 0.586
        hatch = unary_union([box(1 + pitch * i, 1, 1 + pitch * i + wide, height - 1) for i in range(int((width - 2) / pitch))]
                            + [box(1, 1 + pitch * i, width - 1, 1 + pitch * i + wide) for i in range(int((height - 2) / pitch))])
        top = bottom = [hatch.difference(box(cx - 4, cy - 5.5, cx + 4, cy + 5.5)), pad, *bones]
        vias += [(cx + 1.2 * (i - 1.5), cy + s * (5.4 + 1.2 * j), 0.46) for s in (-1, 1) for i in range(4) for j in range(4)]
    if top is None:
        top, bottom = [plane.difference(clear), pad], [plane]
    return _board(box(0, 0, width, height), {"F.Cu": top, "In1.Cu": [plane], "In2.Cu": [plane], "B.Cu": bottom}, [pad], vias)


def _an1520():
    cx, cy = AN1520_SIZE[0] / 2, AN1520_SIZE[1] / 2
    for kind, points in AN1520.items():
        board = _an1520_board(kind)
        for watts, reference in points.items():
            mine, _ = theta(board, {"F.Cu": 70.0, "In1.Cu": 35.0, "In2.Cu": 35.0, "B.Cu": 70.0}, 1.6, watts, ambient=22.0,
                            package={"theta_jb": 2.0, "theta_jc": 20.0, "box": (cx - 2.2, cy - 4.85, cx + 2.2, cy + 4.85), "side": "F"})
            yield f"LM2652, {kind} board, {watts:g} W", reference, mine


# Nexperia AN50019, table 2 (still air): {package: (mounting base w, h, body side mm, θJB K/W, {layers: θJA})}
AN50019 = {"LFPAK33": (2.6, 2.4, 3.3, 1.5, {1: 48, 2: 41, 4: 36}),
           "LFPAK56": (4.7, 4.3, 5.5, 0.9, {1: 42, 2: 36, 4: 34}),
           "LFPAK88": (7.0, 6.0, 8.0, 0.4, {1: 36, 2: 32, 4: 30}),
           "CCPAK1212": (9.0, 9.0, 12.0, 0.3, {1: 32, 2: 30, 4: 28})}


def _an50019():
    cx, cy, side = 35.0, 25.0, INCH                     # a 1 in² plane in the middle of a 70 x 50 mm board
    plane = box(cx - side / 2, cy - side / 2, cx + side / 2, cy + side / 2)
    names = ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"]
    count = int((side - 1.2) / 1.2) + 1
    array = [(cx + 1.2 * (i - (count - 1) / 2), cy + 1.2 * (j - (count - 1) / 2), 0.3) for i in range(count) for j in range(count)]
    for package, (w, h, body, theta_jb, values) in AN50019.items():
        for layers, reference in values.items():
            have = {1: names[:1], 2: ["F.Cu", "B.Cu"], 4: names}[layers]
            board = _board(box(0, 0, 70, 50), {n: [plane if n in have else Polygon()] for n in names},
                           [box(cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)], array if layers > 1 else [])
            mine, _ = theta(board, dict.fromkeys(names, 70.0), 1.6, 1.0, package={
                "theta_jb": theta_jb, "theta_jc": 20.0, "box": (cx - body / 2, cy - body / 2, cx + body / 2, cy + body / 2), "side": "F"})
            yield f"{package}, FR4 {layers} layer", reference, mine


# {source: its cases as (case, reference θJA, Cuprum θJA)}: every one whose geometry the document fixes
GROUPS = {"AN-1028": _an1028, "LM1117": _lm1117, "AN-1026": _an1026, "64AN140E": _rohm, "SLVAE85A": _slvae85,
          "AN-1520": _an1520, "AN50019": _an50019}
