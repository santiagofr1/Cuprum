"""Clearance by voltage: copper distance between nets against IPC-2221C (December 2023) Table 6-1. Inner layers use B1; outer
layers of a bare board use B2 (external, uncoated) towards copper that a solder mask opening exposes and B4 (solder mask)
wherever one of the two conductors is under the mask; two exposed conductors are judged by B2 alone.

[environment] assembly says the board has its parts soldered: the exposed pads of the fitted parts are then terminations
(a lead or terminal is soldered there), judged by A7 (uncoated) or A6 (conformal coating):
- termination to termination: A7 / A6;
- termination to any other copper of the other net (under the mask or exposed): coated, A6; uncoated, the stricter of A7
  and B2, as the other side is not a termination;
- other exposed copper (vias, mask openings on tracks, pads without a fitted part) to the other net: B2, or B5 under a
  conformal coating (edge connector contacts stay B2: they are not coated);
- copper under the mask: B4, as on the bare board.

[insulation] altitude_m above 3050 m: B3 replaces B2 and A8 replaces A7. B1, B4, B5 and A6 hold at any altitude. Without an
altitude, up to 3050 m is assumed.

The standard is not free to read. The values are those of the page of the standard with Table 6-1, reproduced with the
permission of IPC in
https://blogs.sw.siemens.com/electronic-systems-design/2025/04/29/pcb-high-voltage-spacing-what-every-engineer-should-know/
and agree in every cell with the table of revision C typed in
https://resources.altium.com/p/using-an-ipc-2221-calculator-for-high-voltage-design
which also gives what each column is for. Revision B (2012) is what KiCad's calculator has; its column A5 is now B5, A7 is
now A6, A6 is now A7, and A8 is new. Above 500 V the per-volt value of each column is added, for each volt over 500, to the
301-500 V value. Voltages are DC or AC peak."""
from shapely.geometry import MultiPolygon, Point
from shapely.ops import nearest_points, unary_union
from shapely.strtree import STRtree


from ..model.settings import source_of
from . import Check, Finding, Result, filters, fmt, register

MIN_DELTA_V = 15.0
ADJACENT_MM = 0.6
HIGH_V = 30.0
HIGH_ALTITUDE_M = 3050      # above it B3 replaces B2 and A8 replaces A7
# upper bound of each voltage bin (V) -> minimum spacing (mm)
BINS = [15, 30, 50, 100, 150, 170, 250, 300, 500]
B1 = [0.05, 0.05, 0.1, 0.1, 0.2, 0.2, 0.2, 0.2, 0.25]      # internal conductors
B2 = [0.1, 0.1, 0.64, 0.64, 0.64, 1.25, 1.25, 1.25, 2.5]   # external, uncoated, sea level to 3050 m
B3 = [0.1, 0.1, 0.64, 1.5, 3.2, 3.2, 6.4, 12.5, 12.5]      # external, uncoated, over 3050 m
B4 = [0.075, 0.075, 0.3, 0.3, 0.8, 0.8, 0.8, 0.8, 1.6]     # external, covered with solder mask
B5 = [0.075, 0.075, 0.13, 0.13, 0.4, 0.4, 0.4, 0.4, 0.8]   # external, conformal coating over the assembly
A6 = [0.13, 0.13, 0.13, 0.13, 0.4, 0.4, 0.4, 0.4, 0.8]     # component leads, coated
A7 = [0.13, 0.25, 0.4, 0.5, 0.8, 0.8, 0.8, 0.8, 1.5]       # component leads, uncoated, sea level to 3050 m
A8 = [0.13, 0.25, 0.8, 1.0, 1.6, 1.6, 1.6, 1.6, 3.0]       # component leads, uncoated, over 3050 m
# column -> (values up to 500 V, mm per volt above 500 V)
TABLES = {"B1": (B1, 0.0025), "B2": (B2, 0.005), "B3": (B3, 0.025), "B4": (B4, 0.00305),
          "B5": (B5, 0.00305), "A6": (A6, 0.00305), "A7": (A7, 0.00305), "A8": (A8, 0.0061)}
HIGH_ONLY = ("B3", "A8")          # columns that only apply above HIGH_ALTITUDE_M
WHY = {"B1": "B1 internal", "B2": "B2 external uncoated: copper exposed by a mask opening",
       "B3": "B3 external uncoated above 3050 m: copper exposed by a mask opening",
       "B4": "B4 external under solder mask",
       "B5": "B5 external under conformal coating: copper exposed by a mask opening",
       "A6": "A6 component termination with conformal coating", "A7": "A7 component termination uncoated, up to 3050 m",
       "A8": "A8 component termination uncoated, above 3050 m"}
PROV = "IPC-2221C Table 6-1"
COATING = "B4 assumes the solder mask is a permanent coating"
# [environment] assembly -> what the summary says of it
ASSEMBLED = {"assembled": "assembled board without conformal coating: A7 on component terminations",
             "assembled_coated": "assembled board with conformal coating: A6 on component terminations, which it must cover"}


def required_mm(delta_v, column):
    """Minimum spacing (mm) between conductors with delta_v volts across them, by a column of the table."""
    table, per_v = TABLES[column]
    for edge, mm in zip(BINS, table):
        if delta_v <= edge:
            return mm
    return table[-1] + per_v * (delta_v - 500)


def held_voltage(spacing_mm, column):
    """Highest voltage a gap of spacing_mm holds by the same column."""
    table, per_v = TABLES[column]
    best = 0.0
    for edge, mm in zip(BINS, table):
        if spacing_mm >= mm:
            best = edge
    if spacing_mm >= table[-1]:
        best = 500 + (spacing_mm - table[-1]) / per_v
    return best


def _layer_geoms(ctx):
    if "layer_geoms" not in ctx.cache:
        ctx.cache["layer_geoms"] = {n: ctx.board.copper_by_net(n) for n in ctx.stack.names}
    return ctx.cache["layer_geoms"]


def _solid(g):
    """The polygons of a geometry: copper that only touches the edge of another leaves lines and slivers."""
    return MultiPolygon([p for p in getattr(g, "geoms", [g]) if p.geom_type == "Polygon" and p.area > 1e-6])


def _exposed(ctx, layer, net):
    """Copper of a net on an outer layer that no solder mask covers."""
    key = ("exposed", layer, net)
    if key not in ctx.cache:
        if ("openings", layer) not in ctx.cache:
            ctx.cache[("openings", layer)] = ctx.board.mask_openings(layer)
        ctx.cache[key] = _solid(_layer_geoms(ctx)[layer][net].intersection(ctx.cache[("openings", layer)]))
    return ctx.cache[key]


def _assembly(ctx):
    """The state of the assembled board ([environment] assembly), or None for the bare one."""
    state = ctx.env("assembly")
    return None if state == "bare" else state


def _altitude(ctx):
    """([insulation] altitude_m or None, whether it is above what B2 and A6 hold for)."""
    metres = ctx.declared.insulation.altitude_m
    return metres, metres is not None and metres > HIGH_ALTITUDE_M


def uncoated(ctx):
    """The column of uncoated external conductors at the altitude of the product."""
    return "B3" if _altitude(ctx)[1] else "B2"


def altitude_prov(ctx):
    metres = _altitude(ctx)[0]
    if metres is None:
        return ctx.prov("no [insulation] altitude_m: up to 3050 m assumed", "default")
    return ctx.prov(f"[insulation] altitude_m {fmt(metres)}", source_of(ctx.declared.insulation, "altitude_m"))


def _pad_openings(ctx, layer):
    """({net: openings of the pads that get a part soldered}, {net: openings of edge connector contacts}) of a layer."""
    key = ("pad openings", layer)
    if key not in ctx.cache:
        parts = ctx.netlist.components      # without a schematic nothing says which parts are fitted: all count
        soldered, edge = {}, {}
        for fp in ctx.board.footprints:
            fitted = not parts or (fp.ref in parts and not parts[fp.ref].dnp)
            for p in fp.pads:
                if layer in p.openings and (p.kind == "edge" or fitted):
                    (edge if p.kind == "edge" else soldered).setdefault(p.net, []).append(p.openings[layer])
        ctx.cache[key] = tuple({n: unary_union(g) for n, g in found.items()} for found in (soldered, edge))
    return ctx.cache[key]


def _covered(ctx, layer, net):
    """Copper of a net on an outer layer that is under the solder mask."""
    key = ("covered", layer, net)
    if key not in ctx.cache:
        copper, exposed = _layer_geoms(ctx)[layer][net], _exposed(ctx, layer, net)
        ctx.cache[key] = copper if exposed.is_empty else _solid(copper.difference(exposed.buffer(1e-4)))
    return ctx.cache[key]


def _split(ctx, layer, net):
    """(terminations, other exposed copper, edge contacts among it, all the copper but the terminations) of a net."""
    key = ("split", layer, net)
    if key not in ctx.cache:
        soldered, edge = (d.get(net) for d in _pad_openings(ctx, layer))
        exposed, copper = _exposed(ctx, layer, net), _layer_geoms(ctx)[layer][net]
        term = _solid(exposed.intersection(soldered)) if soldered is not None else MultiPolygon()
        other, rest = exposed, copper
        if not term.is_empty:
            cut = term.buffer(1e-4)      # or a sliver of the pad would stay along its edge
            other, rest = _solid(exposed.difference(cut)), _solid(copper.difference(cut))
        contacts = _solid(other.intersection(edge)) if edge is not None else MultiPolygon()
        ctx.cache[key] = (term, other, contacts, rest)
    return ctx.cache[key]


def _exposed_gap(ctx, layer, a, b):
    """(distance, exposed net, its exposed copper, the other copper) of the closest exposed copper of a pair, or None."""
    geoms = _layer_geoms(ctx)[layer]
    found = [(e.distance(geoms[other]), net, e, geoms[other]) for net, other in ((a, b), (b, a))
             if not (e := _exposed(ctx, layer, net)).is_empty]
    return min(found, key=lambda x: x[0], default=None)


def _options(ctx, layer, a, b):
    """What has to hold between two nets on a layer: (distance, columns that all apply, geometry pair, exposed net or None),
    those of the solder mask first."""
    geoms, outer = _layer_geoms(ctx)[layer], ctx.is_outer(layer)
    if not outer:
        return [(geoms[a].distance(geoms[b]), ("B1",), (geoms[a], geoms[b]), None)]
    out = []

    def add(columns, one, two, net):
        if not one.is_empty and not two.is_empty:
            out.append((one.distance(two), columns, (one, two), net))
    # B4 wherever one side is under the mask: two exposed conductors have their own columns, some of them narrower
    add(("B4",), _covered(ctx, layer, a), geoms[b], None)
    add(("B4",), geoms[a], _covered(ctx, layer, b), None)
    state = _assembly(ctx)
    high = _altitude(ctx)[1]
    bare_column, term_column = uncoated(ctx), "A8" if high else "A7"
    if state is None:
        exp = _exposed_gap(ctx, layer, a, b)
        if exp:
            add((bare_column,), exp[2], exp[3], exp[1])
        return out
    coated = state == "assembled_coated"
    split = {n: _split(ctx, layer, n) for n in (a, b)}
    add(("A6",) if coated else (term_column,), split[a][0], split[b][0], a)
    for net, other in ((a, b), (b, a)):
        term, bare, contacts, _rest = split[net]
        add(("A6",) if coated else (term_column, bare_column), term, split[other][3], net)
        add(("B5",) if coated else (bare_column,), bare, geoms[other], net)
        if coated:
            add((bare_column,), contacts, geoms[other], net)
    return out


def _judge(ctx, layer, a, b, dv):
    """The binding requirement of a pair: among the violated ones (else all), the lowest distance / requirement.
    Returns (row, geometry pair of that distance, exposed net or None)."""
    options = []
    for d, columns, pair, net in _options(ctx, layer, a, b):
        table = max(columns, key=lambda c: required_mm(dv, c))
        why = WHY[table] + "".join(f"; stricter than {c} here" for c in columns
                                   if required_mm(dv, c) < required_mm(dv, table))
        options.append((d, required_mm(dv, table), table, why, pair, net))
    bad = [o for o in options if o[0] < o[1] - 1e-3]
    # on an assembled board a tie names the exposed copper, not what is under the mask
    dist, need, table, why, pair, net = min(bad or options, key=lambda o: (round(o[0] / o[1], 6), bool(_assembly(ctx)) and o[5] is None))
    exposed = min((o[0] for o in options if o[5] is not None), default=None)
    geoms = _layer_geoms(ctx)[layer]
    row = {"layer": layer, "a": a, "b": b, "delta_v": dv, "distance_mm": dist, "required_mm": need, "table": table,
           "why": why, "gap_mm": geoms[a].distance(geoms[b]), "exposed_mm": exposed}
    return row, pair, net


def _prov(ctx, outer):
    out = [ctx.prov(PROV, "default")]
    if not outer:
        return out
    out += [ctx.prov(f"{COATING}; mask openings read from the board", "default"), altitude_prov(ctx)]
    if _assembly(ctx):
        fitted = ("the exposed pads of the fitted parts of the schematic" if ctx.netlist.components
                  else "every exposed pad (no schematic says which parts are fitted)")
        out += [ctx.env_prov("assembly", "board assembly:"), ctx.prov(f"component terminations: {fitted}", "default")]
    return out


def _altitude_note(ctx):
    if not _altitude(ctx)[1]:
        return ""
    return f" (above 3050 m: B3{' and A8' if _assembly(ctx) == 'assembled' else ''} for uncoated copper)"


def _clearance(ctx):
    vmax = {n["name"]: n["v_max"]["value"] for n in ctx.merged["nets"] if n["v_max"]["value"] is not None}
    findings, rows, checked = [], [], 0
    for n in ctx.merged["nets"]:
        low = ctx.v_low(n["name"])
        reason = low and ctx.accepted("voltage.low", nets=[n["name"]])
        if reason and ctx.judges_net(n["name"]):      # accepted: the declared value stands
            findings.append(Finding("info",
                f"accepted ({reason}): {n['name']} is declared at {fmt(vmax[n['name']])} V though {low['why']} could put "
                f"{fmt(low['value'])} V on it", {"net": n["name"]},
                [ctx.v_prov(n["name"]), ctx.prov("accepted in cuprum.toml", "declared")]))
        elif low and not reason:                      # distances are judged with what the circuit can put there
            if ctx.judges_net(n["name"]):
                findings.append(Finding("warning",
                    f"{n['name']} is declared at {fmt(vmax[n['name']])} V but can reach {fmt(low['value'])} V "
                    f"({low['why']}): distances are judged with {fmt(low['value'])} V",
                    {"net": n["name"]}, [ctx.v_prov(n["name"])]))
            vmax[n["name"]] = low["value"]
    missing = [n["name"] for n in ctx.merged["nets"] if n["v_max"]["value"] is None
               and n["kind"]["value"] in ("power", "switching") and not n["name"].startswith("unconnected-")
               and ctx.judges_net(n["name"])]
    for name in missing:
        findings.append(Finding("warning", f"voltage of {name} is missing: its distances to other nets are not checked",
                                {"net": name}, [ctx.v_prov(name)]))
    top = max(vmax.values()) - min(vmax.values())
    columns = [c for c in TABLES if c not in HIGH_ONLY or _altitude(ctx)[1]]
    reach = max(*(required_mm(top, c) for c in columns), ADJACENT_MM) + 0.05
    unknown_seen = set()
    for layer, geoms in _layer_geoms(ctx).items():
        ctx.progress(f"Distances between nets in {layer}")
        outer = ctx.is_outer(layer)
        names = list(geoms)
        tree = STRtree([geoms[n] for n in names])
        done = set()
        for ai, a in enumerate(names):
            for bi in tree.query(geoms[a], predicate="dwithin", distance=reach):
                b = names[bi]
                if a == b or (b, a) in done:
                    continue
                done.add((a, b))
                if not ctx.judges_net(a, b):
                    continue
                va, vb = vmax.get(a), vmax.get(b)
                if va is not None and vb is not None:
                    dv = abs(va - vb)
                    if dv <= MIN_DELTA_V:
                        continue
                    row, pair, exposed = _judge(ctx, layer, a, b, dv)
                    d, need = row["distance_mm"], row["required_mm"]
                    checked += 1
                    rows.append(row)
                    if d < need - 1e-3:
                        pa, pb = nearest_points(*pair)
                        at = pa if exposed else Point((pa.x + pb.x) / 2, (pa.y + pb.y) / 2)          # B2: on the exposed copper
                        findings.append(Finding("error",
                            f"{a} and {b} are {fmt(d, 3)} mm apart in {layer} and with {fmt(dv)} V between them {fmt(need, 3)} mm "
                            f"are needed ({PROV}, {row['why']}" + (f", on {exposed})" if exposed else ")"),
                            {"x": round(at.x, 3), "y": round(at.y, 3), "layer": layer, "net": exposed or a, "refs": [a, b]},
                            [ctx.v_prov(a), ctx.v_prov(b)] + _prov(ctx, outer),
                            {k: row[k] for k in ("distance_mm", "required_mm", "delta_v", "table", "why")} | {"exposed_net": exposed}))
                else:
                    other, known = (a, b) if va is None else (b, a)
                    if vmax.get(known, 0) > HIGH_V and other not in unknown_seen and not other.startswith("unconnected-") \
                            and geoms[a].distance(geoms[b]) < ADJACENT_MM:
                        unknown_seen.add(other)
                        pa, pb = nearest_points(geoms[a], geoms[b])
                        findings.append(Finding("info",
                            f"voltage of {other} is missing: it is {fmt(geoms[a].distance(geoms[b]), 2)} mm from {known} "
                            f"({fmt(vmax[known])} V) in {layer}",
                            {"x": round((pa.x + pb.x) / 2, 3), "y": round((pa.y + pb.y) / 2, 3), "layer": layer, "net": other},
                            [ctx.v_prov(known)]))
    fails = [f for f in findings if f.severity == "error"]
    worst = min((r["distance_mm"] / r["required_mm"] for r in rows), default=None)
    if fails:
        return Result("fail", f"{len(fails)} net pairs below {PROV}{_altitude_note(ctx)}", findings, [], {"rows": rows})
    unknown = [f for f in findings if f.severity == "info" and f.message.startswith("voltage of ")]
    low = sum(1 for f in findings if f.severity == "warning") - len(missing)
    summary = (f"{checked} net pairs with more than {MIN_DELTA_V:g} V between them are close enough to matter, all meet {PROV}"
               + (f" ({ASSEMBLED[_assembly(ctx)]})" if _assembly(ctx) else "") + _altitude_note(ctx)
               + (f" ({COATING})" if any(r["table"] == "B4" for r in rows) else "")
               + (f"; tightest at {fmt(worst * 100, 3)} % of the requirement" if worst else
                  "; no such pair is within the required distance anywhere"))
    if unknown:
        summary += f"; {len(unknown)} nets without a voltage next to nets above {HIGH_V:g} V"
    if missing:
        summary += f"; not checked, voltage missing on {', '.join(missing)}"
    if low:
        summary += f"; {low} nets declared lower than the circuit allows"
    return Result("warn" if missing or low else "pass", summary, findings, [], {"rows": rows})


def _clearance_without(ctx):
    """No voltages known: report the tightest gap between nets and the voltage it holds."""
    findings, rows = [], []
    for layer, geoms in _layer_geoms(ctx).items():
        names = list(geoms)
        tree = STRtree([geoms[n] for n in names])
        best = None
        for i, a in enumerate(names):
            for j in tree.query(geoms[a], predicate="dwithin", distance=2.0):
                if j <= i or not ctx.judges_net(a, names[j]):
                    continue
                d = geoms[a].distance(geoms[names[j]])
                if best is None or d < best[0]:
                    best = (d, a, names[j])
        if best:
            d, a, b = best
            pa, pb = nearest_points(geoms[a], geoms[b])
            # of what applies to this gap, the column that holds the least
            hv, table = min(((held_voltage(d, c), c) for dist, columns, _pair, _net in reversed(_options(ctx, layer, a, b))
                             if dist <= d + 1e-3 for c in columns), key=lambda x: x[0])          # a tie names the exposed copper
            rows.append({"layer": layer, "a": a, "b": b, "distance_mm": d, "holds_v": hv, "table": table, "why": WHY[table]})
            findings.append(Finding("info",
                f"the smallest gap between nets in {layer} is {fmt(d, 3)} mm ({a} / {b}): it holds about {fmt(hv)} V by "
                f"{PROV} ({WHY[table]})",
                {"x": round((pa.x + pb.x) / 2, 3), "y": round((pa.y + pb.y) / 2, 3), "layer": layer, "net": a, "refs": [a, b]},
                _prov(ctx, ctx.is_outer(layer)), {"distance_mm": d, "holds_v": hv, "table": table}))
    return Result("info", "no net voltages: reporting how much the tightest gap of each layer holds"
                  + (f" ({ASSEMBLED[_assembly(ctx)]})" if _assembly(ctx) else "") + _altitude_note(ctx),
                  findings, [], {"rows": rows})


def _copper_nets(ctx):
    return sorted(ctx.board.nets)


INPUTS = ("board", "netlist", "settings.environment", "settings.insulation", "settings.nets", "settings.stackup",
          "settings.accepted")
register(Check("voltage.clearance", "Voltage", "Clearance by voltage", ["v_max"], _clearance, _clearance_without, INPUTS,
               scope=filters.nets(_copper_nets)))
