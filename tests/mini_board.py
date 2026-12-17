"""A minimal board written as text (no pcbnew), for tests that need a project but not a real design."""
from pathlib import Path

LAYERS = """(layers (0 "F.Cu" signal) (2 "B.Cu" signal) (9 "F.Adhes" user "F.Adhesive") (11 "B.Adhes" user "B.Adhesive")
    (13 "F.Paste" user) (15 "B.Paste" user) (5 "F.SilkS" user "F.Silkscreen") (7 "B.SilkS" user "B.Silkscreen")
    (1 "F.Mask" user) (3 "B.Mask" user) (17 "Dwgs.User" user "User.Drawings") (19 "Cmts.User" user "User.Comments")
    (25 "Edge.Cuts" user) (27 "Margin" user) (31 "F.CrtYd" user "F.Courtyard") (29 "B.CrtYd" user "B.Courtyard")
    (35 "F.Fab" user) (33 "B.Fab" user))"""


def _footprint(ref, x, pads):
    out = [f'  (footprint "Mini:{ref}" (layer "F.Cu") (at {x} 10)',
           f'    (property "Reference" "{ref}" (at 0 -2 0) (layer "F.SilkS") (effects (font (size 1 1) (thickness 0.15))))',
           f'    (property "Value" "{ref}" (at 0 2 0) (layer "F.Fab") (effects (font (size 1 1) (thickness 0.15))))',
           '    (attr smd)']
    for number, y, net_id, net in pads:
        out.append(f'    (pad "{number}" smd rect (at 0 {y}) (size 1.5 1.5) (layers "F.Cu" "F.Paste" "F.Mask") (net {net_id} "{net}"))')
    out.append("  )")
    return "\n".join(out)


def write_mini(folder, name="Mini"):
    """Mini.kicad_pcb + Mini.kicad_pro in `folder`: outline 40x20 mm, net "/A" (J1.1 - R1.1, 1 mm track on F.Cu) and net "GND"
    (J1.2 - R1.2, another track). Returns the .kicad_pro path."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    edge = "".join(f'  (gr_line (start {a}) (end {b}) (stroke (width 0.1) (type default)) (layer "Edge.Cuts"))\n'
                   for a, b in (("0 0", "40 0"), ("40 0", "40 20"), ("40 20", "0 20"), ("0 20", "0 0")))
    tracks = ('  (segment (start 10 8) (end 30 8) (width 1) (layer "F.Cu") (net 1))\n'
              '  (segment (start 10 12) (end 30 12) (width 1) (layer "F.Cu") (net 2))\n')
    text = (f'(kicad_pcb (version 20241229) (generator "cuprum-tests") (generator_version "10.0")\n'
            f'  (general (thickness 1.6) (legacy_teardrops no))\n  (paper "A4")\n  {LAYERS}\n'
            f'  (setup (pad_to_mask_clearance 0))\n  (net 0 "")\n  (net 1 "/A")\n  (net 2 "GND")\n'
            + _footprint("J1", 10, [("1", -2, 1, "/A"), ("2", 2, 2, "GND")]) + "\n"
            + _footprint("R1", 30, [("1", -2, 1, "/A"), ("2", 2, 2, "GND")]) + "\n"
            + edge + tracks + ")\n")
    (folder / f"{name}.kicad_pcb").write_text(text, encoding="utf-8")
    pro = folder / f"{name}.kicad_pro"
    pro.write_text("{}\n", encoding="utf-8")
    return pro
