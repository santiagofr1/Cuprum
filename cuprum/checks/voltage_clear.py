"""Clearance by voltage: copper distance between nets against IPC-2221B Table 6-1 (B1 internal, B2 external uncoated)."""
from shapely.ops import nearest_points
from shapely.strtree import STRtree

from ..geometry import copper_all_by_net

from . import Check, Finding, Result, fmt, register

MIN_DELTA_V = 15.0
ADJACENT_MM = 0.6
HIGH_V = 30.0
# upper bound of each voltage bin (V) -> minimum spacing (mm)
BINS = [15, 30, 50, 100, 150, 170, 250, 300, 500]
B1 = [0.05, 0.05, 0.1, 0.1, 0.2, 0.2, 0.2, 0.2, 0.25]      # internal conductors
B2 = [0.1, 0.1, 0.6, 0.6, 0.6, 1.25, 1.25, 1.25, 2.5]      # external, uncoated, sea level to 3050 m
B1_PER_V, B2_PER_V = 0.0025, 0.005                         # mm per volt above 500 V, added to the 301-500 V value
PROV = "IPC-2221B Table 6-1"


def required_mm(delta_v, outer):
    """Minimum spacing (mm) between conductors with delta_v volts across them."""
    table, per_v = (B2, B2_PER_V) if outer else (B1, B1_PER_V)
    for edge, mm in zip(BINS, table):
        if delta_v <= edge:
            return mm
    return table[-1] + per_v * (delta_v - 500)


def held_voltage(spacing_mm, outer):
    """Highest voltage a gap of spacing_mm holds by the same table."""
    table, per_v = (B2, B2_PER_V) if outer else (B1, B1_PER_V)
    best = 0.0
    for edge, mm in zip(BINS, table):
        if spacing_mm >= mm:
            best = edge
    if spacing_mm >= table[-1]:
        best = 500 + (spacing_mm - table[-1]) / per_v
    return best


def _layer_geoms(ctx):
    if "layer_geoms" not in ctx.cache:
        ctx.cache["layer_geoms"] = {n: {k: g for k, g in copper_all_by_net(ctx.board, i).items() if not g.is_empty}
                                    for i, n in zip(ctx.stack.ids, ctx.stack.names)}
    return ctx.cache["layer_geoms"]


def _clearance(ctx):
    vmax = {n["name"]: n["v_max"]["value"] for n in ctx.merged["nets"] if n["v_max"]["value"] is not None}
    findings, rows, checked = [], [], 0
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
                va, vb = vmax.get(a), vmax.get(b)
                if va is not None and vb is not None:
                    dv = abs(va - vb)
                    if dv <= MIN_DELTA_V:
                        continue
                    need = required_mm(dv, outer)
                    d = geoms[a].distance(geoms[b])
                    checked += 1
                    rows.append({"layer": layer, "a": a, "b": b, "delta_v": dv, "distance_mm": d, "required_mm": need})
                    if d < need - 1e-3:
                        pa, pb = nearest_points(geoms[a], geoms[b])
                        findings.append(Finding("error",
                            f"{a} and {b} are {fmt(d, 3)} mm apart in {layer} and with {fmt(dv)} V between them {fmt(need, 3)} mm "
                            f"are needed ({PROV}, {'B2 external' if outer else 'B1 internal'})",
                            {"x": round((pa.x + pb.x) / 2, 3), "y": round((pa.y + pb.y) / 2, 3), "layer": layer, "net": a,
                             "refs": [a, b]},
                            [ctx.v_prov(a), ctx.v_prov(b), ctx.prov(PROV, "default")],
                            {"distance_mm": d, "required_mm": need, "delta_v": dv}))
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
    unknown = [f for f in findings if f.severity == "info"]
    summary = (f"{checked} net pairs with more than {MIN_DELTA_V:g} V between them are close enough to matter, all meet {PROV}"
               + (f"; tightest at {fmt(worst * 100, 3)} % of the requirement" if worst else
                  "; no such pair is within the required distance anywhere"))
    if unknown:
        summary += f"; {len(unknown)} nets without a voltage next to nets above {HIGH_V:g} V"
    return Result("pass", summary, findings, [], {"rows": rows})


def _clearance_without(ctx):
    """No voltages known: report the tightest gap between nets and the voltage it holds."""
    findings, rows = [], []
    for layer, geoms in _layer_geoms(ctx).items():
        names = list(geoms)
        tree = STRtree([geoms[n] for n in names])
        best = None
        for i, a in enumerate(names):
            for j in tree.query(geoms[a], predicate="dwithin", distance=2.0):
                if j <= i:
                    continue
                d = geoms[a].distance(geoms[names[j]])
                if best is None or d < best[0]:
                    best = (d, a, names[j])
        if best:
            d, a, b = best
            pa, pb = nearest_points(geoms[a], geoms[b])
            outer = ctx.is_outer(layer)
            hv = held_voltage(d, outer)
            rows.append({"layer": layer, "a": a, "b": b, "distance_mm": d, "holds_v": hv})
            findings.append(Finding("info",
                f"the smallest gap between nets in {layer} is {fmt(d, 3)} mm ({a} / {b}): it holds about {fmt(hv)} V by "
                f"{PROV} ({'B2 external' if outer else 'B1 internal'})",
                {"x": round((pa.x + pb.x) / 2, 3), "y": round((pa.y + pb.y) / 2, 3), "layer": layer, "net": a, "refs": [a, b]},
                [ctx.prov(PROV, "default")], {"distance_mm": d, "holds_v": hv}))
    return Result("info", "no net voltages: reporting how much the tightest gap of each layer holds",
                  findings, [], {"rows": rows})


register(Check("voltage.clearance", "Voltage", "Clearance by voltage", ["v_max"], _clearance, _clearance_without))
