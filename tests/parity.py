"""Compares two BoardModels of the same board item by item."""
import math


def _close(a, b, tol=2e-5):
    return len(a) == len(b) and all(math.isclose(x, y, abs_tol=tol) for x, y in zip(a, b))


def _area(what, a, b, allowed, out):
    """Symmetric difference, relative to the area."""
    diff, size = a.symmetric_difference(b).area, max(a.area, b.area)
    if diff > max(allowed * size, 1e-6):
        out.append(f"{what}: {a.area:.5f} / {b.area:.5f} mm2, differ by {100 * diff / size:.3f} %")


def differences(a, b, allowed=1e-3):
    """Texts with what is not the same in `a` and `b`; areas may differ by the part `allowed`."""
    out = []
    if a.layers != b.layers:
        return [f"layers {a.layers} / {b.layers}"]
    if a.min_spokes != b.min_spokes:
        out.append(f"min spokes {a.min_spokes} / {b.min_spokes}")
    joined = lambda m: sorted((z.net, z.connect, round(z.gap, 4), round(z.spoke_width, 4), tuple(round(v, 3) for v in z.outline.bounds))
                              for z in m.zones)
    if joined(a) != joined(b):
        out.append(f"zone connections {joined(a)} / {joined(b)}")
    used = lambda m: {t.net for t in (*m.tracks, *m.vias, *m.zones, *m.pads())} - {""}
    if used(a) != used(b):
        out.append(f"nets {sorted(used(a) ^ used(b))[:5]}")
    if a.stackup != b.stackup:
        out.append("stackup")
    if not _close(a.bbox, b.bbox, 4e-3):
        out.append(f"bbox {a.bbox} / {b.bbox}")
    _area("outline", a.outline, b.outline, allowed, out)
    key = {"tracks": lambda t: (t.net, t.layer, t.start, t.end, t.width), "vias": lambda v: (v.net, v.x, v.y, v.drill)}
    for kind in key:
        x, y = (sorted(getattr(m, kind), key=lambda i: tuple(round(v, 4) if isinstance(v, float) else tuple(round(c, 4) for c in v)
                                                             if isinstance(v, tuple) else v for v in key[kind](i))) for m in (a, b))
        if len(x) != len(y):
            out.append(f"{len(x)} / {len(y)} {kind}")
        for i, j in zip(x, y):
            same = (_close((*i.start, *i.end, i.width, *(i.mid or ()), *(() if i.open_margin is None else (i.open_margin,))),
                           (*j.start, *j.end, j.width, *(j.mid or ()), *(() if j.open_margin is None else (j.open_margin,))))
                    if kind == "tracks" else _close((i.x, i.y, i.drill, *i.diameter.values(), *i.open_margin.values()),
                                                    (j.x, j.y, j.drill, *j.diameter.values(), *j.open_margin.values()))
                    and (i.layers, list(i.open_margin)) == (j.layers, list(j.open_margin)))
            if not same:
                out.append(f"{i} / {j}")
    x, y = (sorted(m.footprints, key=lambda f: (f.ref, round(f.x, 4), round(f.y, 4))) for m in (a, b))
    if [f.ref for f in x] != [f.ref for f in y]:
        return out + [f"footprints {len(x)} / {len(y)}"]
    for f, g in zip(x, y):
        if (f.value, f.fpid, f.side, f.smd, f.silkscreen) != (g.value, g.fpid, g.side, g.smd, g.silkscreen) or not _close((f.x, f.y), (g.x, g.y)):
            out.append(f"footprint {f.ref}: {(f.value, f.fpid, f.side, f.smd, f.silkscreen)} / {(g.value, g.fpid, g.side, g.smd, g.silkscreen)}")
        if (f.fab_box is None) != (g.fab_box is None) or (f.fab_box and not _close(f.fab_box, g.fab_box, 4e-3)):
            out.append(f"fab box of {f.ref}: {f.fab_box} / {g.fab_box}")
        _area(f"courtyard of {f.ref}", f.courtyard, g.courtyard, max(allowed, 3e-3), out)
        pads = [sorted(q.pads, key=lambda p: (p.number, round(p.x, 4), round(p.y, 4), p.layers)) for q in (f, g)]
        if len(pads[0]) != len(pads[1]):
            out.append(f"{f.ref}: {len(pads[0])} / {len(pads[1])} pads")
        for p, q in zip(*pads):
            if round(p.die_mm - q.die_mm, 4):
                out.append(f"pad {p.id} has {p.die_mm} / {q.die_mm} mm of pad-to-die length")
            if (p.connect, p.gap, p.spoke_width) != (q.connect, q.gap, q.spoke_width):
                out.append(f"pad {p.id} joins zones as {(p.connect, p.gap, p.spoke_width)} / {(q.connect, q.gap, q.spoke_width)}")
            if (p.id, p.net, p.kind, p.layers, list(p.openings)) != (q.id, q.net, q.kind, q.layers, list(q.openings)) or \
                    not _close((p.x, p.y, *p.size, *p.drill), (q.x, q.y, *q.size, *q.drill)):
                out.append(f"pad {p.id}: {(p.net, p.kind, p.layers, list(p.openings), p.x, p.y, p.size, p.drill)} / "
                           f"{(q.net, q.kind, q.layers, list(q.openings), q.x, q.y, q.size, q.drill)}")
                continue
            for layer in p.layers:
                _area(f"pad {p.id} on {layer}", p.shapes[layer], q.shapes[layer], allowed, out)
            for layer in p.openings:
                _area(f"mask of pad {p.id} on {layer}", p.openings[layer], q.openings[layer], allowed, out)
    for layer in a.layer_names:
        x, y = a.copper_by_net(layer), b.copper_by_net(layer)
        if set(x) != set(y):
            out.append(f"nets with copper on {layer}: {sorted(set(x) ^ set(y))[:5]}")
        for net in set(x) & set(y):
            _area(f"copper of {net} on {layer}", x[net], y[net], allowed, out)
    for layer in a.mask_drawings:
        _area(f"mask drawings on {layer}", a.mask_drawings[layer], b.mask_drawings[layer], max(allowed, 6e-3), out)
    return out
