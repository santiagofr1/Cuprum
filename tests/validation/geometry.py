"""Cuprum's geometry against KiCad's DRC (kicad_drc.py), on the boards of tests/boards, on variants made for one
measurement and on the demo boards that come with KiCad, where they are installed. accuracy.py runs these groups."""
import math
import re
import tempfile
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

from shapely.ops import nearest_points
from shapely.strtree import STRtree

import kicad_drc as K
from boardgen.cases import _box, _P
from boardgen.project import write_libs
from boards_common import copy_board

DEMOS = Path("/usr/share/kicad/demos")          # read only: every comparison works on copies
AGAINST = "KiCad 10 DRC"
DISTANCE_TOL = 0.01                             # mm
PAD = "TestPad_Rect_3x3mm"


def _board(path):
    from cuprum.ingest import load_board
    return load_board(path)


def _ours(tmp, name):
    return copy_board(Path(tmp), name) / f"{name}.kicad_pcb"


def _demo(folder, name):
    path = DEMOS / folder / f"{name}.kicad_pcb"
    return path if path.is_file() else None


def _count(Row, check, case, total, agree, unit):
    """A row that passes when every one of `total` items KiCad and Cuprum were asked about comes out the same."""
    return Row(check, case, AGAINST, unit, total, agree, 0.0, absolute=True)


# ---------------------------------------------------------------- copper to copper
def _pairs(board, reach=1.0, limit=100):
    """[(mm, layer, net, net)] of the nets within `reach` of each other: the closest third of `limit`, the rest spread."""
    found = []
    for layer in board.layer_names:
        copper = board.copper_by_net(layer)
        names = list(copper)
        tree = STRtree([copper[n] for n in names])
        for i, a in enumerate(names):
            for j in tree.query(copper[a], predicate="dwithin", distance=reach):
                if j <= i or (d := copper[a].distance(copper[names[j]])) <= 0.0005:       # touching copper is a short
                    continue
                if not _pour_to_pour(board, layer, a, names[j], copper):
                    found.append((d, layer, a, names[j]))
    found.sort()
    if len(found) <= limit:
        return found
    head, rest = found[:limit // 3], found[limit // 3:]
    left = limit - len(head)
    return head + rest[::max(1, len(rest) // left)][:left]


def _pour_to_pour(board, layer, a, b, copper):
    """Whether the closest copper of the two nets is pour on both sides: KiCad's DRC does not measure that gap exactly."""
    points = nearest_points(copper[a], copper[b])
    return all(all(t.net != net or t.layer != layer or t.shape().distance(point) > 0.002 for t in board.tracks)
               and all(p.net != net or layer not in p.shapes or p.shapes[layer].distance(point) > 0.002 for p in board.pads())
               and all(v.net != net or layer not in v.layers or v.shape(layer).distance(point) > 0.002 for v in board.vias)
               for net, point in zip((a, b), points))


def _kicad_distances(pcb, pairs, slack=0.02, batch=40):
    """{index of the pair: mm KiCad measures}, asked with one rule per pair a little above Cuprum's distance. KiCad stops
    listing after a few hundred violations, so a pair that a batch left out is asked again alone."""
    def run(indices):
        rules = '(rule "off" (constraint clearance (min 0mm)))\n'
        for i in indices:
            d, layer, a, b = pairs[i]
            rules += (f'(rule "p{i}" (layer "{layer}") (constraint clearance (min {d + slack:.4f}mm)) (condition '
                      f'"A.NetName == \'{K.quoted(a)}\' && B.NetName == \'{K.quoted(b)}\'"))\n')
        out = {}
        for v in K.drc(pcb, rules, severities={"clearance": "error"}, constraints={"min_clearance": 0.0},
                       flags=("--all-track-errors",), local_clearances=False):
            rule = K.rule_of(v)
            if v["type"] == "clearance" and rule and rule.startswith("p"):
                i, d = int(rule[1:]), K.actual(v)
                out[i] = min(d, out.get(i, d))
        return out
    found = {}
    for start in range(0, len(pairs), batch):
        found.update(run(range(start, min(start + batch, len(pairs)))))
    for i, pair in enumerate(pairs):
        if i not in found or abs(found[i] - pair[0]) > DISTANCE_TOL:
            alone = run([i]).get(i)
            if alone is not None:
                found[i] = min(alone, found.get(i, alone))
    return found


def clearance(Row, tmp):
    boards = [("`Load`", _ours(tmp, "Load")), ("`kelvin`", _ours(tmp, "kelvin")), ("`pairs`", _ours(tmp, "pairs"))]
    boards += [(f"demo {name}", path) for folder, name in (("interf_u", "interf_u"), ("stickhub", "StickHub"),
                                                        ("complex_hierarchy", "complex_hierarchy"),
                                                        ("pic_programmer", "pic_programmer"))
               if (path := _demo(folder, name))]
    for case, pcb in boards:
        pairs = _pairs(_board(pcb))
        found = _kicad_distances(pcb, pairs)
        agree = sum(1 for i, p in enumerate(pairs) if i in found and abs(found[i] - p[0]) <= DISTANCE_TOL)
        yield _count(Row, "Clearance by voltage", f"{case}: copper distance between two nets on a layer", len(pairs), agree, "pairs")


# ---------------------------------------------------------------- creepage
def _creepage_variants():
    """(name, what it tries, Project): /L and /SELV 4 mm apart, with something in between."""
    two = [("J1", "/L", 14, 15), ("J2", "/SELV", 21, 15)]
    hole = [(17.5 + 1.2 * math.cos(i * math.pi / 16), 15 + 1.2 * math.sin(i * math.pi / 16)) for i in range(32)]

    def make(name, pads, cutouts=(), tracks=()):
        p = _P(name, 40, 30)
        for ref, net, x, y in pads:
            p.add(ref, "Conn_01x01", PAD, net.strip("/"), x, y, nets={"1": net})
        p.cutouts.extend(cutouts)
        for net, layer, points in tracks:
            p.track(net, layer, points, 1.0)
        return p
    back = [("/L", "B.Cu", [(14, 8), (14, 22)]), ("/SELV", "B.Cu", [(19, 8), (19, 22)])]
    return [("plain", "nothing between", make("plain", two)),
            ("slot", "a slot between", make("slot", two, [_box(16.9, 11, 18.1, 19)])),
            ("off_centre", "a slot off centre", make("off_centre", two, [_box(16, 10, 17.2, 17)])),
            ("two_slots", "two staggered slots", make("two_slots", two, [_box(16, 9, 17.2, 18), _box(17.8, 12, 19, 21)])),
            ("round", "a round cutout that does not block", make("round", two, [hole])),
            ("diagonal", "pads on a diagonal", make("diagonal", [("J1", "/L", 10, 10), ("J2", "/SELV", 22, 19)])),
            ("diagonal_slot", "pads on a diagonal and a slot",
             make("diagonal_slot", [("J1", "/L", 10, 10), ("J2", "/SELV", 22, 19)], [_box(15, 8, 16.5, 18)])),
            ("back", "tracks on the back", make("back", [], tracks=back)),
            ("back_slot", "tracks on the back and a slot", make("back_slot", [], [_box(16, 6, 17.5, 24)], back))]


def creepage_path(board, a, b, groove=1.0, thickness=1.6):
    """mm of Cuprum's creepage from net `a` to net `b`."""
    from cuprum import surface_path as S
    from cuprum.checks.creepage import _Faces
    ctx = SimpleNamespace(board=board, stack=SimpleNamespace(names=list(board.layer_names)),
                          merged={"board_stack": {"board_thickness_mm": thickness}})
    faces = _Faces(ctx)
    one, other, floating, barrels = faces.sides(SimpleNamespace(a=[a], b=[b]))
    return S.shortest(one, other, floating, faces.air, faces.wall(groove), thickness, 100.0, barrels).length


def _kicad_creepage(pcb, a, b, above):
    rules = f'(rule "c" (constraint creepage (min {above:.4f}mm)) (condition "A.NetName == \'{a}\' && B.NetName == \'{b}\'"))\n'
    found = [K.actual(v) for v in K.drc(pcb, rules, severities={"creepage": "error"}, constraints={"min_clearance": 0.0})
             if v["type"] == "creepage"]
    return min(found, default=math.inf)


def creepage(Row, tmp):
    out = Path(tmp)
    cases = []
    for name, what, project in _creepage_variants():
        project.write(out)
        cases.append((f"{what}", out / name / f"{name}.kicad_pcb"))
    write_libs(out, {PAD})
    cases += [(f"`{name}`", _ours(out / name, name)) for name in ("creepage", "creepage_ok")]
    for case, pcb in cases:
        mine = creepage_path(_board(pcb), "/L", "/SELV")
        yield Row("Creepage", case, AGAINST, "mm", _kicad_creepage(pcb, "/L", "/SELV", mine + 2), mine, DISTANCE_TOL, absolute=True)


# ---------------------------------------------------------------- thermal reliefs
ITEM = re.compile(r"[Pp]ad(?: (\S+))?(?: \[[^\]]*\])? of (\S+)")
ISLAND = "isolated island"


def _kicad_spokes(pcb):
    """{(ref, number): [spokes per layer]} from KiCad's starved thermal test, on a copy without tracks, which it counts
    as spokes too. None for a pad where it only says what hangs from an isolated island: that is not its count."""
    found = {}
    for v in K.drc(pcb, '(rule "s" (constraint min_resolved_spokes 20))\n', severities={"starved_thermal": "error"}, tracks=False):
        if v["type"] != "starved_thermal":
            continue
        pad = next((m.group(2), m.group(1)) for i in v["items"] if (m := ITEM.search(i["description"])))
        found.setdefault(pad, []).append(None if ISLAND in v["description"] else int(K.actual(v)))
    return found


# pads where KiCad counts a tongue of pour that enters half the gap and stops short of the pad: it connects nothing
TONGUES = {"`Load`": {("Q3", "2"), ("U3", "1")}}


def reliefs(Row, tmp):
    from cuprum.checks.reliefs import reliefs as measure
    boards = [(f"`{n}`", _ours(tmp, n)) for n in ("relief", "relief_ok", "Load")]
    boards += [(f"demo {name}", path) for folder, name in (("multichannel", "multichannel_mixer"), ("video", "video"),
                                                        ("interf_u", "interf_u"), ("pic_programmer", "pic_programmer"))
               if (path := _demo(folder, name))]
    for case, pcb in boards:
        board, kicad = _board(pcb), _kicad_spokes(pcb)
        single = Counter((p.ref, p.number) for p in board.pads())       # pads that share a number are one relief to Cuprum
        total = agree = 0
        for r in measure(board)[0]:
            key = r.ref, r.id.split(".")[-1]
            counts = kicad.get(key, [])
            mine = sorted(c for layer in r.gaps if (c := sum(1 for b in r.spokes if b.layer == layer)))
            if single[key] != 1 or None in counts or key in TONGUES.get(case, ()) or not (counts or mine):
                continue
            total += 1
            agree += mine == sorted(counts)
        yield _count(Row, "Thermal reliefs", f"{case}: spokes of pour per pad", total, agree, "pads")


# ---------------------------------------------------------------- solder mask bridges
def _pad_name(item):
    m = ITEM.search(item["description"])
    if m:
        return f"{m.group(2)}.{m.group(1)}" if m.group(1) else m.group(2)
    return f"via({item['pos']['x']:.2f},{item['pos']['y']:.2f})" if item["description"].startswith("Via") else None


def _opening_name(label):
    m = re.match(r"via at \(([-\d.]+), ([-\d.]+)\)", label)
    return f"via({float(m.group(1)):.2f},{float(m.group(2)):.2f})" if m else label


def _bridge_pairs(pcb, width):
    """(pairs of openings Cuprum finds, the same of KiCad) with less than `width` of mask between them. Openings that run
    into each other are DRC's alone."""
    from cuprum.checks.dfm import TOUCH, _openings, mask_bridges
    found = K.drc(pcb, severities={"solder_mask_bridge": "error"}, mask_web=width)
    board = _board(pcb)
    names = {layer.std: layer.name for layer in board.layers}
    mine, theirs = set(), set()
    for std, word in (("F.Cu", "Front"), ("B.Cu", "Rear")):
        shapes = {}
        for shape, label, _ref, _net in _openings(board, names[std]):
            shapes.setdefault(_opening_name(label), []).append(shape)
        mine |= {(std, frozenset((_opening_name(h[3][1]), _opening_name(h[4][1])))) for h in mask_bridges(board, names[std], width)}
        for v in found:
            if v["type"] != "solder_mask_bridge" or not v["description"].startswith(word):
                continue
            pair = frozenset(_pad_name(i) for i in v["items"])
            if len(pair) != 2 or None in pair:
                continue
            a, b = tuple(pair)
            if a in shapes and b in shapes and min(x.distance(y) for x in shapes[a] for y in shapes[b]) <= TOUCH:
                continue
            theirs.add((std, pair))
    return mine, theirs


def mask_bridges(Row, tmp):
    # widths away from the round gaps of the footprints, and small enough for KiCad to list every violation (199 at most)
    boards = [("`Load`", _ours(tmp, "Load"), 0.253)]
    boards += [(f"demo {name}", path, width) for folder, name, width in (("stickhub", "StickHub", 0.253),
                                                                      ("openair-max", "One-Air-Max", 0.253),
                                                                      ("cm5_minima", "CM5_MINIMA_3", 0.153))
               if (path := _demo(folder, name))]
    for case, pcb, width in boards:
        mine, theirs = _bridge_pairs(pcb, width)
        yield _count(Row, "Solder mask bridges", f"{case}: pairs of openings closer than {width:g} mm",
                     len(mine | theirs), len(mine & theirs), "pairs")


# ---------------------------------------------------------------- dangling tracks
def dangling(Row, tmp):
    from cuprum.checks.routing import NetTracks, dead_ends
    boards = [("`stubs`", _ours(tmp, "stubs")), ("`Load`", _ours(tmp, "Load"))]
    boards += [(f"demo {name}", path) for folder, name in (("stickhub", "StickHub"), ("openair-max", "One-Air-Max"),
                                                        ("multichannel", "multichannel_mixer-unrouted"),
                                                        ("ecc83", "ecc83-pp"))
               if (path := _demo(folder, name))]
    for case, pcb in boards:
        board = _board(pcb)
        said = [(i["pos"]["x"], i["pos"]["y"]) for v in K.drc(pcb, severities={"track_dangling": "warning", "via_dangling": "warning"},
                                                             flags=("--all-track-errors",))
                if v["type"] in ("track_dangling", "via_dangling") for i in v["items"][:1]]
        ends = [path for net in sorted({t.net for t in board.tracks if t.net})
                for _node, path, _mm in dead_ends(SimpleNamespace(board=board), NetTracks(board, net))]
        agree = sum(1 for path in ends if any(math.dist(n[1:], p) <= 0.05 for n in path if n[0] not in ("via", "pad") for p in said))
        yield _count(Row, "Stubs", f"{case}: dead ends of Cuprum that KiCad calls dangling too", len(ends), agree, "ends")


# ---------------------------------------------------------------- courtyards
def courtyards(Row, tmp):
    from cuprum.checks.assembly import OVERLAP_MIN_MM2
    boards = [("`Load`", _ours(tmp, "Load"))]
    boards += [(f"demo {name}", path) for folder, name in (("stickhub", "StickHub"), ("tiny_tapeout", "tinytapeout-demo"),
                                                        ("royalblue54L_feather", "RoyalBlue54L-Feather"),
                                                        ("cm5_minima", "CM5_MINIMA_3"))
               if (path := _demo(folder, name))]
    for case, pcb in boards:
        theirs = {frozenset(m for i in v["items"] for m in re.findall(r"Footprint (\S+)", i["description"]))
                  for v in K.drc(pcb, severities={"courtyards_overlap": "error"}) if v["type"] == "courtyards_overlap"}
        mine = set()
        for side in "FB":
            parts = [(f.ref, f.courtyard) for f in _board(pcb).footprints if f.side == side and not f.courtyard.is_empty]
            tree = STRtree([c for _r, c in parts])
            for i, (ref, shape) in enumerate(parts):
                mine |= {frozenset((ref, parts[j][0])) for j in tree.query(shape, predicate="intersects")
                         if j > i and shape.intersection(parts[j][1]).area > OVERLAP_MIN_MM2}
        yield _count(Row, "Courtyard overlap", f"{case}: overlapping pairs", len(mine | theirs), len(mine & theirs), "pairs")


# ---------------------------------------------------------------- differential pairs
def _kicad_lengths(pcb, nets):
    """({net: mm}, uncoupled mm or None) from KiCad's length and uncoupled length rules, without via height and pad-to-die
    lengths, which Cuprum does not count."""
    rules = "".join(f'(rule "L{i}" (constraint length (max 0.001mm)) (condition "A.NetName == \'{K.quoted(n)}\'"))\n'
                    for i, n in enumerate(nets))
    rules += ('(rule "u" (constraint diff_pair_gap (min 0.01mm) (opt 0.2mm) (max 5mm)) (constraint diff_pair_uncoupled '
              '(max 0.0001mm)) (condition "A.inDiffPair(\'*\')"))\n')
    lengths, uncoupled = {}, None
    for v in K.drc(pcb, rules, severities={"length_out_of_range": "error", "diff_pair_uncoupled_length_too_long": "error"},
                   constraints={"use_height_for_length_calcs": False}, flags=("--all-track-errors",), die_lengths=False):
        if v["type"] == "length_out_of_range":
            lengths[nets[int(K.rule_of(v)[1:])]] = K.actual(v)
        elif v["type"] == "diff_pair_uncoupled_length_too_long":
            uncoupled = K.actual(v)
    return lengths, uncoupled


def pairs(Row, tmp):
    """Only pairs whose nets have two pads each: with a branch KiCad adds up all the copper of a net, Cuprum measures the
    path between the two pads farthest apart."""
    from cuprum.checks.routing import pair_shape
    from cuprum.checks.signals import _name_pairs
    boards = [("`pairs`", _ours(tmp, "pairs")), ("`pairs_ok`", _ours(tmp, "pairs_ok"))]
    boards += [(f"demo {name}", path) for folder, name in (("cm5_minima", "CM5_MINIMA_3"), ("openair-max", "One-Air-Max"))
               if (path := _demo(folder, name))]
    for case, pcb in boards:
        board = _board(pcb)
        pads = Counter(p.net for p in board.pads())
        found = [p for p in _name_pairs(sorted({t.net for t in board.tracks if t.net})) if pads[p[0]] == pads[p[1]] == 2]
        lengths = _kicad_lengths(pcb, [n for p in found for n in p])[0]
        worst = None
        for a, b in found:
            for net, mine in zip((a, b), pair_shape(board, a, b)["lengths"]):
                diff = abs(mine - lengths.get(net, math.inf))
                if worst is None or diff > worst[0]:
                    worst = diff, lengths.get(net, math.inf), mine
        yield Row("Differential pair length", f"{case}: the net that differs most of {2 * len(found)}", AGAINST, "mm",
                  worst[1], worst[2], DISTANCE_TOL, absolute=True)


NOTES = """
## Geometry against KiCad's DRC

`tests/validation/geometry.py` asks `kicad-cli pcb drc` the same question with its own rules, on the same zone fill. The demo
boards are the ones KiCad installs; their rows are left out where they are not there. What the two define differently is
not compared, or is prepared so that it means the same:

- Clearance: gaps with pour on both sides are not asked (on `Load` KiCad says 0.713 and 0.741 mm between two fills made
  0.700 mm apart, which is the clearance of the zone and what Cuprum measures); footprint and pad local clearances are removed from the copy (no rule judges such a pad). The columns of
  IPC-2221B for exposed copper and terminations have no counterpart in KiCad: only the distances are compared.
- Creepage: KiCad 10.0.9 measures on one face at a time (no path over an edge or the wall of a slot), counts floating copper
  between the two sides as insulation or finds no path (IEC 60664-1 subtracts it), and its minimum groove width had no
  effect on the result (it does not bridge a slot of 0.8 mm at 1 mm). No comparison covers those three.
- Thermal reliefs: KiCad also counts tracks that leave the pad as spokes (the copy has no tracks), and pour that enters half
  the gap without reaching the pad (the two such pads of `Load` are left out). Pads it only reports for an isolated island are
  left out.
- Mask bridges: only openings that do not touch; KiCad lists at most 199.
- Stubs: one direction only. KiCad also reports vias, and tracks of a fraction of a millimetre hidden under other copper,
  which Cuprum leaves to it.
- Differential pairs: lengths of two-pad nets, without pad-to-die length and via height, which KiCad adds by default and
  Cuprum does not. The uncoupled length is defined differently (KiCad counts whatever does not run parallel, the fan-out at
  the pads included; Cuprum what is farther than the usual gap of the pair): on `pairs` KiCad gives 20.9 mm, Cuprum 20.0 mm,
  and on short pairs the two differ by several millimetres. It is not compared.

Without a reference tool: copper slivers (KiCad's sliver test looks for sharp spikes with its own fixed tolerances and
found none of the narrow copper made for it), acid traps, the reference plane checks (return path, plane edge, plane
changes), decoupling distance, hot loop, switch node proximity, return under sensing, polarity marks, fiducials, test
points, mechanics. Silkscreen to pad and drill to copper are KiCad's own DRC run with the rules of the fab, so there is
nothing to compare them against; the distances of those rules are the fabs' and are not checked here.
"""


def groups(Row):
    """{name: group(tmp)} for accuracy.py."""
    def bind(f):
        return lambda tmp: f(Row, tmp)
    return {f"kicad_{f.__name__}": bind(f) for f in (clearance, creepage, reliefs, mask_bridges, dangling, courtyards, pairs)}
