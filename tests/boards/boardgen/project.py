"""One KiCad project in memory: parts, nets, copper, outline, sheets and stackup; writes its files."""
import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from . import parts as P
from .sexpr import Sym, dumps, uid, write

PCB_VERSION, SCH_VERSION, SYM_VERSION, GEN_VERSION = 20260206, 20260306, 20251024, "10.0"
NC = "nc"
SHEET_W = 25.4 * 0  # unused, kept for clarity: the sheet size is computed from the layout

LAYERS = [(0, "F.Cu", "signal"), (2, "B.Cu", "signal"), (9, "F.Adhes", "user", "F.Adhesive"), (11, "B.Adhes", "user", "B.Adhesive"),
          (13, "F.Paste", "user"), (15, "B.Paste", "user"), (5, "F.SilkS", "user", "F.Silkscreen"),
          (7, "B.SilkS", "user", "B.Silkscreen"), (1, "F.Mask", "user"), (3, "B.Mask", "user"),
          (17, "Dwgs.User", "user", "User.Drawings"), (19, "Cmts.User", "user", "User.Comments"),
          (21, "Eco1.User", "user", "User.Eco1"), (23, "Eco2.User", "user", "User.Eco2"), (25, "Edge.Cuts", "user"),
          (27, "Margin", "user"), (31, "F.CrtYd", "user", "F.Courtyard"), (29, "B.CrtYd", "user", "B.Courtyard"),
          (35, "F.Fab", "user"), (33, "B.Fab", "user")]


@dataclass
class Part:
    ref: str
    symbol: str
    footprint: str
    value: str
    x: float
    y: float
    rot: float = 0.0
    nets: Dict[str, str] = field(default_factory=dict)    # pin number -> net name ('nc' = no connect)
    fields: Dict[str, str] = field(default_factory=dict)
    desc: str = ""
    sheet: str = ""                                       # '' = root sheet, else the name of a sub-sheet
    variant: int = 0                                      # embed a symbol that differs from the library one

    def fp(self):
        return P.footprint(self.footprint)

    def pad_xy(self, num):
        pad = self.fp().pad_by_num()[str(num)]
        return P.pad_abs(pad, self.x, self.y, self.rot)


def f2(v):
    return round(float(v), 6)


class Project:
    def __init__(self, name, outline, stackup=None, clearance=0.15, via=(0.6, 0.3), width=0.3, edge_clearance=0.5,
                 ignore=("silk_over_copper", "silk_overlap", "silk_edge_clearance", "text_height", "text_thickness",
                         "lib_footprint_mismatch", "lib_footprint_issues", "starved_thermal"), toml=None):
        self.name = name
        self.outline = [tuple(p) for p in outline]       # polygon of the board edge (mm)
        self.cutouts = []                                # polygons milled out of the board (mm)
        self.stackup = stackup                             # None: no stackup block; else {'copper_um': 70, 'board_mm': 1.6}
        self.clearance, self.via_size, self.via_drill, self.width = clearance, via[0], via[1], width
        self.edge_clearance = edge_clearance
        self.ignore = tuple(ignore)
        self.toml = toml
        self.parts: Dict[str, Part] = {}
        self.tracks = []        # (net, layer, [(x, y)...], width)
        self.vias = []          # (net, x, y, size, drill)
        self.zones = []         # dict
        self.sheets: List[str] = []
        self.autoroute = False
        self.extra_labels = []   # (ref, pin, text): a second, local label on a pin that already has a net

    # ---------------------------------------------------------------- building
    def add(self, ref, symbol, footprint, value, x, y, rot=0, nets=None, fields=None, desc="", sheet="", variant=0):
        if ref in self.parts:
            raise ValueError(f"{self.name}: duplicate reference {ref}")
        p = Part(ref, symbol, footprint, value, x, y, rot, dict(nets or {}), dict(fields or {}), desc, sheet, variant)
        sym = P.SYMBOLS[symbol]
        pins = {pin.number for _u, pin in sym.all_pins()}
        if set(p.nets) - pins:
            raise ValueError(f"{self.name}: {ref} has no pins {sorted(set(p.nets) - pins)}")
        if pins - set(p.nets):
            raise ValueError(f"{self.name}: {ref} has pins without a net: {sorted(pins - set(p.nets))}")
        if sheet and sheet not in self.sheets:
            self.sheets.append(sheet)
        self.parts[ref] = p
        return p

    def track(self, net, layer, pts, width=None):
        self.tracks.append((net, layer, [(f2(x), f2(y)) for x, y in pts], width or self.width))

    def via(self, net, x, y, size=None, drill=None):
        self.vias.append((net, f2(x), f2(y), size or self.via_size, drill or self.via_drill))

    def zone(self, net, layer, pts, priority=0, name="", connect="thermal", clearance=0.5, min_thickness=0.25,
             thermal_gap=0.5, bridge=0.5):
        self.zones.append(dict(net=net, layer=layer, pts=[(f2(x), f2(y)) for x, y in pts], priority=priority,
                               name=name or f"{net} {layer}", connect=connect, clearance=clearance,
                               min_thickness=min_thickness, thermal_gap=thermal_gap, bridge=bridge))

    # ---------------------------------------------------------------- nets
    def pcb_net(self, part, pin, net):
        """Net name as the schematic gives it to the pcb."""
        if net != NC:
            return net
        sym = P.SYMBOLS[part.symbol]
        pname = next(p.name for _u, p in sym.all_pins() if p.number == pin)
        pname = "" if pname in ("~", "") else pname + "-"
        return f"unconnected-({part.ref}-{pname}Pad{pin})"

    def pad_net(self, part, num):
        net = part.nets.get(str(num))
        return self.pcb_net(part, str(num), net) if net is not None else ""

    def net_names(self):
        names = set()
        for p in self.parts.values():
            for pad in p.fp().pads:
                n = self.pad_net(p, pad.num)
                if n:
                    names.add(n)
        for t in self.tracks:
            names.add(t[0])
        for v in self.vias:
            names.add(v[0])
        for z in self.zones:
            names.add(z["net"])
        return sorted(names)

    def pads(self):
        """[{ref, num, net, x, y, w, h, kind, drill, layers}] of every pad, on the board."""
        out = []
        for p in self.parts.values():
            for pad in p.fp().pads:
                x, y = P.pad_abs(pad, p.x, p.y, p.rot)
                w, h = P.pad_size_abs(pad, p.rot)
                out.append(dict(ref=p.ref, num=pad.num, net=self.pad_net(p, pad.num), x=x, y=y, w=w, h=h, kind=pad.kind,
                                drill=pad.drill, shape=pad.shape, layers=["F.Cu", "B.Cu"] if pad.kind == "thru" else ["F.Cu"]))
        return out

    # ---------------------------------------------------------------- pcb
    def _pad_node(self, part, pad):
        layers = ["*.Cu", "*.Mask"] if pad.kind == "thru" else ["F.Cu", "F.Mask", "F.Paste"]
        node = ["pad", pad.num, Sym("thru_hole" if pad.kind == "thru" else "smd"), Sym(pad.shape),
                ["at", pad.x, pad.y] + ([part.rot] if part.rot else []), ["size", pad.w, pad.h]]
        if pad.kind == "thru":
            node.append(["drill", pad.drill])
        node.append(["layers"] + layers)
        if pad.shape == "roundrect":
            node.append(["roundrect_rratio", 0.25])
        net = self.pad_net(part, pad.num)
        if net:
            node.append(["net", net])
        if pad.solid:
            node.append(["zone_connect", 2])
        node.append(["uuid", uid(self.name, "pad", part.ref, pad.num, pad.x, pad.y)])
        return node

    def _fp_graphics(self, fp, ref, owner):
        """Lines of silkscreen, fab and courtyard of a footprint."""
        out = []
        n = [0]

        def line(layer, a, b, width):
            n[0] += 1
            out.append(["fp_line", ["start", a[0], a[1]], ["end", b[0], b[1]], ["stroke", ["width", width], ["type", Sym("solid")]],
                        ["layer", layer], ["uuid", uid(self.name, "fp", ref, owner, n[0])]])

        def box(layer, c, width):
            x0, y0, x1, y1 = c
            for a, b in (((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))):
                line(layer, a, b, width)
        box("F.CrtYd", fp.court, 0.05)
        box("F.Fab", fp.body, 0.1)
        x0, y0, x1, y1 = fp.body
        sx0, sy0, sx1, sy1 = x0 - 0.2, y0 - 0.2, x1 + 0.2, y1 + 0.2
        if fp.circle:
            n[0] += 1
            cx = (x0 + x1) / 2
            out.append(["fp_circle", ["center", cx, 0], ["end", cx + fp.circle + 0.2, 0], ["stroke", ["width", 0.12], ["type", Sym("solid")]],
                        ["fill", Sym("no")], ["layer", "F.SilkS"], ["uuid", uid(self.name, "fp", ref, owner, "c")]])
        else:
            box("F.SilkS", (sx0, sy0, sx1, sy1), 0.12)
        for a in fp.silk:
            line("F.SilkS", a[:2], a[2:], 0.12)
        if fp.mark:
            mx, my = fp.mark
            line("F.SilkS", (mx - 0.3, my), (mx + 0.3, my), 0.2)
        return out

    def _footprint(self, part, lib_only=False):
        fp = part.fp()
        ref = part.ref
        pos = ["at", part.x, part.y] + ([part.rot] if part.rot else [])
        font = lambda s: ["effects", ["font", ["size", s, s], ["thickness", 0.15]]]
        top = fp.court[1] - 1.0
        node = ["footprint", f"{P.LIB}:{fp.name}", ["layer", "F.Cu"], ["uuid", uid(self.name, "fp", ref)], pos,
                ["descr", fp.descr],
                ["property", "Reference", ref, ["at", 0, top, 0], ["layer", "F.SilkS"], ["uuid", uid(self.name, "ref", ref)], font(1)],
                ["property", "Value", part.value, ["at", 0, fp.court[3] + 1.0, 0], ["layer", "F.Fab"],
                 ["uuid", uid(self.name, "val", ref)], font(1)],
                ["property", "Datasheet", "", ["at", 0, 0, 0], ["layer", "F.Fab"], ["hide", True],
                 ["uuid", uid(self.name, "ds", ref)], font(1.27)],
                ["property", "Description", part.desc, ["at", 0, 0, 0], ["layer", "F.Fab"], ["hide", True],
                 ["uuid", uid(self.name, "desc", ref)], font(1.27)]]
        node.append(["path", "/" + (self.sheet_uuid(part.sheet) + "/" if part.sheet else "") + self.sym_uuid(part)])
        node.append(["sheetname", "/" + (part.sheet + "/" if part.sheet else "")])
        node.append(["sheetfile", (part.sheet or self.name) + ".kicad_sch"])
        node.append(["attr", Sym(fp.attr)])
        node += self._fp_graphics(fp, ref, "g")
        node.append(["fp_text", Sym("user"), "${REFERENCE}", ["at", 0, 0, 0], ["layer", "F.Fab"], ["uuid", uid(self.name, "fab", ref)],
                     font(0.8)])
        for pad in fp.pads:
            pn = self._pad_node(part, pad)
            node.append(pn)
        return node

    def sheet_uuid(self, sheet):
        return uid(self.name, "sheet", sheet)

    def root_uuid(self):
        return uid(self.name, "root")

    def sym_uuid(self, part, unit=1):
        return uid(self.name, "sym", part.ref, unit)

    def _stackup_node(self):
        if not self.stackup:
            return None
        cu, total = self.stackup["copper_um"] / 1000.0, self.stackup["board_mm"]
        core = round(total - 2 * cu - 0.02, 4)
        return ["stackup",
                ["layer", "F.SilkS", ["type", "Top Silk Screen"]], ["layer", "F.Paste", ["type", "Top Solder Paste"]],
                ["layer", "F.Mask", ["type", "Top Solder Mask"], ["thickness", 0.01]],
                ["layer", "F.Cu", ["type", "copper"], ["thickness", cu]],
                ["layer", "dielectric 1", ["type", "core"], ["thickness", core], ["material", "FR4"], ["epsilon_r", 4.5],
                 ["loss_tangent", 0.02]],
                ["layer", "B.Cu", ["type", "copper"], ["thickness", cu]],
                ["layer", "B.Mask", ["type", "Bottom Solder Mask"], ["thickness", 0.01]],
                ["layer", "B.Paste", ["type", "Bottom Solder Paste"]], ["layer", "B.SilkS", ["type", "Bottom Silk Screen"]],
                ["copper_finish", "None"], ["dielectric_constraints", False]]

    def pcb_node(self):
        layers = ["layers"]
        for l in LAYERS:
            layers.append([l[0], l[1], Sym(l[2])] + ([l[3]] if len(l) > 3 else []))
        setup = ["setup"]
        st = self._stackup_node()
        if st:
            setup.append(st)
        setup += [["pad_to_mask_clearance", 0], ["allow_soldermask_bridges_in_footprints", False],
                  ["tenting", ["front", True], ["back", True]]]
        thickness = self.stackup["board_mm"] if self.stackup else 1.6
        node = ["kicad_pcb", ["version", PCB_VERSION], ["generator", "cuprum_boardgen"], ["generator_version", GEN_VERSION],
                ["general", ["thickness", thickness], ["legacy_teardrops", False]], ["paper", "A3"], layers, setup]
        for ref in sorted(self.parts):
            node.append(self._footprint(self.parts[ref]))
        n = 0
        for net, layer, pts, width in self.tracks:
            for a, b in zip(pts, pts[1:]):
                n += 1
                node.append(["segment", ["start", *a], ["end", *b], ["width", width], ["layer", layer], ["net", net],
                             ["uuid", uid(self.name, "seg", n)]])
        for i, (net, x, y, size, drill) in enumerate(self.vias):
            node.append(["via", ["at", x, y], ["size", size], ["drill", drill], ["layers", "F.Cu", "B.Cu"], ["net", net],
                         ["uuid", uid(self.name, "via", i)]])
        for i, z in enumerate(self.zones):
            zn = ["zone", ["net", z["net"]], ["layer", z["layer"]], ["uuid", uid(self.name, "zone", i)], ["name", z["name"]],
                  ["hatch", Sym("edge"), 0.5]]
            if z["priority"]:
                zn.append(["priority", z["priority"]])
            zn.append(["connect_pads"] + ([Sym("yes")] if z["connect"] == "solid" else []) + [["clearance", z["clearance"]]])
            zn += [["min_thickness", z["min_thickness"]],
                   ["fill", Sym("yes"), ["thermal_gap", z["thermal_gap"]], ["thermal_bridge_width", z["bridge"]],
                    ["island_removal_mode", 0]],
                   ["polygon", ["pts"] + [["xy", x, y] for x, y in z["pts"]]]]
            node.append(zn)
        for i, (a, b) in enumerate(zip(self.outline, self.outline[1:] + self.outline[:1])):
            node.append(["gr_line", ["start", *a], ["end", *b], ["stroke", ["width", 0.1], ["type", Sym("default")]],
                         ["layer", "Edge.Cuts"], ["uuid", uid(self.name, "edge", i)]])
        for n, cut in enumerate(self.cutouts):
            for i, (a, b) in enumerate(zip(cut, cut[1:] + cut[:1])):
                node.append(["gr_line", ["start", *a], ["end", *b], ["stroke", ["width", 0.1], ["type", Sym("default")]],
                             ["layer", "Edge.Cuts"], ["uuid", uid(self.name, f"cutout{n}", i)]])
        node.append(["embedded_fonts", False])
        return node

    # ---------------------------------------------------------------- schematic
    def _layout(self, sheet):
        """{ref: (x, y)} origin of every symbol of a sheet: rows of cells on a 2.54 grid; also the paper size."""
        refs = sorted((r for r, p in self.parts.items() if p.sheet == sheet), key=lambda r: (P.SYMBOLS[self.parts[r].symbol].prefix, r))
        pos, x, y, rowh = {}, 30.48, 30.48, 0.0
        maxw = 270.0
        for r in refs:
            sym = P.SYMBOLS[self.parts[r].symbol]
            rows = max(sym.box(u)[0] for u in range(1, len(sym.units) + 1))
            nunits = len(sym.units)
            w = (sym.width + 2 * 2.54 + 30.48) * (1 if nunits == 1 else nunits)
            h = rows * 2.54 + 17.78
            if x + w > maxw:
                x, y, rowh = 30.48, y + rowh, 0.0
            pos[r] = (round(x + (sym.width / 2 + 2.54 + 5.08) // 2.54 * 2.54, 2), round(y + h / 2 // 2.54 * 2.54, 2))
            x += w
            rowh = max(rowh, h)
        return pos, (maxw + 30.48, y + rowh + 30.48)

    def _unit_pins(self, part):
        """[(unit, pin)] of a part with the net of each pin."""
        sym = P.SYMBOLS[part.symbol]
        return [(u, pin) for u, pin in sym.all_pins()]

    def _flags(self):
        """Nets that only have power_in pins get a PWR_FLAG: [(net)]."""
        kinds = {}
        for p in self.parts.values():
            sym = P.SYMBOLS[p.symbol]
            for _u, pin in sym.all_pins():
                net = p.nets[pin.number]
                if net == NC:
                    continue
                kinds.setdefault(net, set()).add(pin.etype)
        return sorted(n for n, k in kinds.items() if "power_in" in k and not ({"power_out", "output"} & k))

    def _label(self, net, x, y, ang, tag):
        eff = ["effects", ["font", ["size", 1.27, 1.27]], ["justify", Sym("left" if ang == 0 else "right"), Sym("bottom")]]
        if net.startswith("/"):
            return ["label", net[1:], ["at", x, y, ang], eff, ["uuid", uid(self.name, "label", tag)]]
        shape = Sym("passive")
        return ["global_label", net, ["shape", shape], ["at", x, y, ang], ["fields_autoplaced", True],
                ["effects", ["font", ["size", 1.27, 1.27]], ["justify", Sym("left" if ang == 0 else "right")]],
                ["uuid", uid(self.name, "glabel", tag)],
                ["property", "Intersheetrefs", "${INTERSHEET_REFS}", ["at", x, y, 0], ["hide", True],
                 ["effects", ["font", ["size", 1.27, 1.27]]]]]

    def sch_node(self, sheet=""):
        pos, (w, h) = self._layout(sheet)
        root = self.root_uuid()
        mine = [p for p in self.parts.values() if p.sheet == sheet]
        used = {}
        for p in mine:
            used.setdefault(p.symbol + (":v" if p.variant else ""), p)
        libsyms = ["lib_symbols"]
        flags = self._flags() if not sheet else []
        if flags:
            libsyms.append(P.symbol_node(P.SYMBOLS["PWR_FLAG"], f"{P.LIB}:PWR_FLAG"))
        done = set()
        for p in sorted(mine, key=lambda p: p.ref):
            key = (p.symbol, p.variant)
            if key in done:
                continue
            done.add(key)
            sym = P.SYMBOLS[p.symbol]
            if p.variant:
                sym = P.Symbol(**{**sym.__dict__, "variant": p.variant})
            libsyms.append(P.symbol_node(sym, f"{P.LIB}:{p.symbol}" + ("_1" if p.variant else "")))
        node = ["kicad_sch", ["version", SCH_VERSION], ["generator", "cuprum_boardgen"], ["generator_version", GEN_VERSION],
                ["uuid", root if not sheet else self.sheet_uuid(sheet + "/file")], ["paper", "User", round(w), round(h)],
                libsyms]
        labels, ncs, syms = [], [], []
        path = f"/{root}" + (f"/{self.sheet_uuid(sheet)}" if sheet else "")
        for p in sorted(mine, key=lambda p: p.ref):
            sym = P.SYMBOLS[p.symbol]
            ox, oy = pos[p.ref]
            units = range(1, len(sym.units) + 1)
            for u in units:
                uox = ox + (u - 1) * (sym.width + 2 * 2.54 + 30.48)
                uox = round(uox, 2)
                props = [["property", "Reference", p.ref, ["at", uox, round(oy - sym.box(u)[0] * 1.27 - 2.54, 2), 0],
                          ["effects", ["font", ["size", 1.27, 1.27]]]],
                         ["property", "Value", p.value, ["at", uox, round(oy + sym.box(u)[0] * 1.27 + 2.54, 2), 0],
                          ["effects", ["font", ["size", 1.27, 1.27]]]],
                         ["property", "Footprint", f"{P.LIB}:{p.footprint}", ["at", uox, oy, 0], ["hide", True],
                          ["effects", ["font", ["size", 1.27, 1.27]]]],
                         ["property", "Datasheet", "", ["at", uox, oy, 0], ["hide", True], ["effects", ["font", ["size", 1.27, 1.27]]]],
                         ["property", "Description", p.desc, ["at", uox, oy, 0], ["hide", True],
                          ["effects", ["font", ["size", 1.27, 1.27]]]]]
                for k, v in p.fields.items():
                    props.append(["property", k, v, ["at", uox, oy, 0], ["hide", True], ["effects", ["font", ["size", 1.27, 1.27]]]])
                snode = ["symbol"] + ([["lib_name", f"{P.LIB}:{p.symbol}_1"]] if p.variant else []) + [["lib_id", f"{P.LIB}:{p.symbol}"], ["at", uox, oy, 0], ["unit", u], ["body_style", 1],
                         ["exclude_from_sim", False], ["in_bom", True], ["on_board", True], ["in_pos_files", True], ["dnp", False],
                         ["uuid", self.sym_uuid(p, u)] if u == 1 else ["uuid", uid(self.name, "symunit", p.ref, u)]] + props
                for pin in sym.units[u - 1]:
                    snode.append(["pin", pin.number, ["uuid", uid(self.name, "pin", p.ref, pin.number)]])
                    px, py, ang = sym.pin_pos(u, pin)
                    ax, ay = round(uox + px, 2), round(oy - py, 2)
                    net = p.nets[pin.number]
                    if net == NC:
                        ncs.append(["no_connect", ["at", ax, ay], ["uuid", uid(self.name, "nc", p.ref, pin.number)]])
                    else:
                        ang = 180 if pin.side == "L" else 0 if pin.side == "R" else 90
                        labels.append(self._label(net, ax, ay, ang, f"{p.ref}.{pin.number}"))
                        for ref, num, text in self.extra_labels:
                            if (ref, num) == (p.ref, pin.number):
                                labels.append(self._label("/" + text, ax, ay, ang, f"{p.ref}.{pin.number}.extra"))
                snode.append(["instances", ["project", self.name, ["path", path, ["reference", p.ref], ["unit", u]]]])
                syms.append(snode)
        # power flags
        fx = 30.48
        for i, net in enumerate(flags):
            ox, oy = 30.48 + i * 17.78, h - 25.4
            ref = f"#FLG{i + 1:02d}"
            sym = P.SYMBOLS["PWR_FLAG"]
            px, py, ang = sym.pin_pos(1, sym.units[0][0])
            syms.append(["symbol", ["lib_id", f"{P.LIB}:PWR_FLAG"], ["at", ox, oy, 0], ["unit", 1], ["body_style", 1],
                         ["exclude_from_sim", False], ["in_bom", False], ["on_board", False], ["in_pos_files", False], ["dnp", False],
                         ["uuid", uid(self.name, "flag", net)],
                         ["property", "Reference", ref, ["at", ox, oy - 3.81, 0], ["hide", True], ["effects", ["font", ["size", 1.27, 1.27]]]],
                         ["property", "Value", "PWR_FLAG", ["at", ox, oy + 3.81, 0], ["effects", ["font", ["size", 1.27, 1.27]]]],
                         ["property", "Footprint", "", ["at", ox, oy, 0], ["hide", True], ["effects", ["font", ["size", 1.27, 1.27]]]],
                         ["property", "Datasheet", "", ["at", ox, oy, 0], ["hide", True], ["effects", ["font", ["size", 1.27, 1.27]]]],
                         ["pin", "1", ["uuid", uid(self.name, "flagpin", net)]],
                         ["instances", ["project", self.name, ["path", path, ["reference", ref], ["unit", 1]]]]])
            labels.append(self._label(net, round(ox + px, 2), round(oy - py, 2), 90, f"flag.{net}"))
        extra = []
        if not sheet:
            for k, s in enumerate(self.sheets):
                extra.append(["sheet", ["at", 30.48, round(h - 12.7 - k * 15.24, 2)], ["size", 25.4, 7.62], ["exclude_from_sim", False],
                              ["in_bom", True], ["on_board", True], ["dnp", False],
                              ["stroke", ["width", 0.1524], ["type", Sym("solid")]], ["fill", ["color", 0, 0, 0, 0]],
                              ["uuid", self.sheet_uuid(s)],
                              ["property", "Sheetname", s, ["at", 30.48, round(h - 13.5 - k * 15.24, 2), 0],
                               ["effects", ["font", ["size", 1.27, 1.27]], ["justify", Sym("left"), Sym("bottom")]]],
                              ["property", "Sheetfile", s + ".kicad_sch", ["at", 30.48, round(h - 4.5 - k * 15.24, 2), 0],
                               ["effects", ["font", ["size", 1.27, 1.27]], ["justify", Sym("left"), Sym("top")]]],
                              ["instances", ["project", self.name, ["path", f"/{root}", ["page", str(k + 2)]]]]])
        node += ncs + labels + syms + extra
        if not sheet:
            node.append(["sheet_instances", ["path", "/", ["page", "1"]]])
        node.append(["embedded_fonts", False])
        return node

    # ---------------------------------------------------------------- libraries and project files
    def pro_json(self):
        sev = {k: "ignore" for k in self.ignore}
        return {"board": {"design_settings": {"defaults": {"board_outline_line_width": 0.1, "copper_line_width": 0.2},
                                              "rules": {"min_clearance": 0.0, "min_copper_edge_clearance": self.edge_clearance,
                                                        "min_track_width": 0.15, "min_via_diameter": 0.5,
                                                        "min_through_hole_diameter": 0.3, "min_via_annular_width": 0.1},
                                              "rule_severities": sev}},
                "meta": {"filename": f"{self.name}.kicad_pro", "version": 3},
                "net_settings": {"classes": [{"name": "Default", "clearance": self.clearance, "track_width": self.width,
                                              "via_diameter": self.via_size, "via_drill": self.via_drill}],
                                 "meta": {"version": 4}},
                "sheets": [], "text_variables": {}}

    def write(self, folder):
        folder = Path(folder) / self.name
        folder.mkdir(parents=True, exist_ok=True)
        write(folder / f"{self.name}.kicad_pcb", self.pcb_node())
        write(folder / f"{self.name}.kicad_sch", self.sch_node(""))
        for s in self.sheets:
            write(folder / f"{s}.kicad_sch", self.sch_node(s))
        (folder / f"{self.name}.kicad_pro").write_text(json.dumps(self.pro_json(), indent=2, sort_keys=True) + "\n")
        (folder / "sym-lib-table").write_text(
            '(sym_lib_table\n\t(version 7)\n\t(lib (name "Test")(type "KiCad")(uri "${KIPRJMOD}/../Libs/Test.kicad_sym")(options "")'
            '(descr "Symbols of the test boards"))\n)\n')
        (folder / "fp-lib-table").write_text(
            '(fp_lib_table\n\t(version 7)\n\t(lib (name "Test")(type "KiCad")(uri "${KIPRJMOD}/../Libs/Test.pretty")(options "")'
            '(descr "Footprints of the test boards"))\n)\n')
        if self.toml:
            (folder / "cuprum.toml").write_text(self.toml)
        return folder


def write_libs(root, footprints):
    """Libs/Test.kicad_sym and Libs/Test.pretty/*.kicad_mod, with the footprints named in `footprints`."""
    libs = Path(root) / "Libs"
    (libs / "Test.pretty").mkdir(parents=True, exist_ok=True)
    node = ["kicad_symbol_lib", ["version", SYM_VERSION], ["generator", "cuprum_boardgen"], ["generator_version", GEN_VERSION]]
    node += [P.symbol_node(s) for _n, s in sorted(P.SYMBOLS.items())]
    write(libs / "Test.kicad_sym", node)
    for name in sorted(footprints):
        fp = P.footprint(name)
        dummy = Project("lib", [(0, 0), (1, 0), (1, 1)])
        part = Part("REF**", "R", name, name, 0, 0)
        part.nets = {}
        fpn = dummy._footprint(part)
        # a library footprint has no board position, path or nets
        keep = [x for x in fpn if not (isinstance(x, list) and x[0] in ("path", "sheetname", "sheetfile", "at", "uuid") and x is not None)]
        keep[1] = name
        out = [x for x in keep if not (isinstance(x, list) and x[0] == "layer" and x[1] == "F.Cu" and len(x) == 2) or True]
        lib = ["footprint", name, ["version", PCB_VERSION], ["generator", "cuprum_boardgen"], ["generator_version", GEN_VERSION],
               ["layer", "F.Cu"], ["descr", fp.descr]]
        for x in fpn:
            if isinstance(x, list) and x[0] in ("property", "attr", "fp_line", "fp_circle", "fp_text", "pad"):
                x = [i for i in x if not (isinstance(i, list) and i[0] in ("net", "uuid"))]
                lib.append(x)
        write(libs / "Test.pretty" / f"{name}.kicad_mod", lib)
