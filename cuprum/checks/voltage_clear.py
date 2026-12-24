"""Clearance by voltage: copper distance between nets against IPC-2221B Table 6-1. Inner layers use B1; outer layers use
B2 (external, uncoated) towards copper that a solder mask opening exposes and B4 (permanent polymer coating) between
coppers that are both under the mask."""
from shapely.geometry import MultiPolygon, Point
from shapely.ops import nearest_points
from shapely.strtree import STRtree


from . import Check, Finding, Result, filters, fmt, register

MIN_DELTA_V = 15.0
ADJACENT_MM = 0.6
HIGH_V = 30.0
# upper bound of each voltage bin (V) -> minimum spacing (mm)
BINS = [15, 30, 50, 100, 150, 170, 250, 300, 500]
B1 = [0.05, 0.05, 0.1, 0.1, 0.2, 0.2, 0.2, 0.2, 0.25]      # internal conductors
B2 = [0.1, 0.1, 0.6, 0.6, 0.6, 1.25, 1.25, 1.25, 2.5]      # external, uncoated, sea level to 3050 m
B4 = [0.05, 0.05, 0.13, 0.13, 0.4, 0.4, 0.4, 0.4, 0.8]     # external, permanent polymer coating (solder mask)
TABLES = {"B1": (B1, 0.0025), "B2": (B2, 0.005), "B4": (B4, 0.00305)}   # mm per volt above 500 V, added to the 301-500 V value
WHY = {"B1": "B1 internal", "B2": "B2 external uncoated: copper exposed by a mask opening",
       "B4": "B4 external coated: both coppers under solder mask"}
PROV = "IPC-2221B Table 6-1"
COATING = "B4 assumes the solder mask is a permanent coating"


def _table(outer, coated):
    return "B1" if not outer else "B4" if coated else "B2"


def required_mm(delta_v, outer, coated=False):
    """Minimum spacing (mm) between conductors with delta_v volts across them; `coated`: under the solder mask."""
    table, per_v = TABLES[_table(outer, coated)]
    for edge, mm in zip(BINS, table):
        if delta_v <= edge:
            return mm
    return table[-1] + per_v * (delta_v - 500)


def held_voltage(spacing_mm, outer, coated=False):
    """Highest voltage a gap of spacing_mm holds by the same table."""
    table, per_v = TABLES[_table(outer, coated)]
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


def _exposed(ctx, layer, net):
    """Copper of a net on an outer layer that no solder mask covers."""
    key = ("exposed", layer, net)
    if key not in ctx.cache:
        if ("openings", layer) not in ctx.cache:
            ctx.cache[("openings", layer)] = ctx.board.mask_openings(layer)
        g = _layer_geoms(ctx)[layer][net].intersection(ctx.cache[("openings", layer)])
        # copper that only touches the edge of an opening leaves lines and slivers: not exposed
        ctx.cache[key] = MultiPolygon([p for p in getattr(g, "geoms", [g]) if p.geom_type == "Polygon" and p.area > 1e-6])
    return ctx.cache[key]


def _exposed_gap(ctx, layer, a, b):
    """(distance, exposed net, its exposed copper, the other copper) of the closest exposed copper of a pair, or None."""
    geoms = _layer_geoms(ctx)[layer]
    found = [(e.distance(geoms[other]), net, e, geoms[other]) for net, other in ((a, b), (b, a))
             if not (e := _exposed(ctx, layer, net)).is_empty]
    return min(found, key=lambda x: x[0], default=None)


def _judge(ctx, layer, a, b, dv):
    """The binding requirement of a pair: among the violated ones (else all), the lowest distance / requirement.
    Returns (row, geometry pair of that distance, exposed net or None)."""
    geoms, outer = _layer_geoms(ctx)[layer], ctx.is_outer(layer)
    d = geoms[a].distance(geoms[b])
    options = [(d, required_mm(dv, outer, True), _table(outer, True), (geoms[a], geoms[b]), None)]
    exp = _exposed_gap(ctx, layer, a, b) if outer else None
    if exp:
        options.append((exp[0], required_mm(dv, True), "B2", (exp[2], exp[3]), exp[1]))
    bad = [o for o in options if o[0] < o[1] - 1e-3]
    dist, need, table, pair, net = min(bad or options, key=lambda o: o[0] / o[1])
    row = {"layer": layer, "a": a, "b": b, "delta_v": dv, "distance_mm": dist, "required_mm": need, "table": table,
           "why": WHY[table], "gap_mm": d, "exposed_mm": exp[0] if exp else None}
    return row, pair, net


def _prov(ctx, outer):
    return [ctx.prov(PROV, "default")] + ([ctx.prov(f"{COATING}; mask openings read from the board", "default")] if outer else [])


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
    reach = max(required_mm(top, True), ADJACENT_MM) + 0.05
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
        return Result("fail", f"{len(fails)} net pairs below {PROV}", findings, [], {"rows": rows})
    unknown = [f for f in findings if f.severity == "info" and f.message.startswith("voltage of ")]
    low = sum(1 for f in findings if f.severity == "warning") - len(missing)
    summary = (f"{checked} net pairs with more than {MIN_DELTA_V:g} V between them are close enough to matter, all meet {PROV}"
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
            outer = ctx.is_outer(layer)
            exp = _exposed_gap(ctx, layer, a, b) if outer else None
            table = _table(outer, not (exp and exp[0] <= d + 1e-3))     # is exposed copper part of this gap?
            hv = held_voltage(d, outer, table == "B4")
            rows.append({"layer": layer, "a": a, "b": b, "distance_mm": d, "holds_v": hv, "table": table, "why": WHY[table]})
            findings.append(Finding("info",
                f"the smallest gap between nets in {layer} is {fmt(d, 3)} mm ({a} / {b}): it holds about {fmt(hv)} V by "
                f"{PROV} ({WHY[table]})",
                {"x": round((pa.x + pb.x) / 2, 3), "y": round((pa.y + pb.y) / 2, 3), "layer": layer, "net": a, "refs": [a, b]},
                _prov(ctx, outer), {"distance_mm": d, "holds_v": hv, "table": table}))
    return Result("info", "no net voltages: reporting how much the tightest gap of each layer holds",
                  findings, [], {"rows": rows})


def _copper_nets(ctx):
    return sorted(ctx.board.nets)


register(Check("voltage.clearance", "Voltage", "Clearance by voltage", ["v_max"], _clearance, _clearance_without,
               ("board", "settings.nets", "settings.stackup", "settings.accepted"), scope=filters.nets(_copper_nets)))
