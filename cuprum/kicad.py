"""A running KiCad over its IPC API (kicad-python): select and zoom to the objects of a finding (cross-probing), and put
the errors and warnings of a run in its DRC markers.

The connection is made from the Cuprum server, so it needs KiCad on the same computer, its API enabled (Preferences >
Plugins) and the board of the project open in the PCB editor. No other board is ever touched. kicad-python is imported when
first used. What the API of KiCad 10 offers, and what it does not, is noted in docs/DECISIONS.md.
"""
import glob
import math
import os
import tempfile
from pathlib import Path

TIMEOUT_MS = 5000
NEAR_MM = 1.0               # copper this close to the point of a finding is what it is about
ZOOM = "common.Control.zoomFitSelection"
DRC_DIALOG = "pcbnew.DRCTool.runDRC"      # opens the dialog; nothing runs until its button is pressed
MARKERS = 100                             # each one is an undo step of the editor
MARKER_ITEMS = 4                          # as many as a violation of KiCad names


class KiCadError(Exception):
    """KiCad cannot do it; the message is for the user."""


def sockets():
    """The addresses a running KiCad may listen on. CUPRUM_KICAD_SOCKET replaces them all."""
    given = os.environ.get("CUPRUM_KICAD_SOCKET")
    if given:
        return [given]
    found = [os.environ.get("KICAD_API_SOCKET")]
    if os.name == "nt":
        found.append(f"ipc://{tempfile.gettempdir()}\\kicad\\api.sock")        # a named pipe: nothing to list
    else:                                   # api.sock, and api-<pid>.sock for a second KiCad
        for folder in (f"{tempfile.gettempdir()}/kicad", "/tmp/kicad",
                       f"{Path.home()}/.var/app/org.kicad.KiCad/cache/tmp/kicad"):
            found += [f"ipc://{p}" for p in sorted(glob.glob(f"{glob.escape(folder)}/api*.sock"))]
    return list(dict.fromkeys(s for s in found if s))


def _client(socket):
    from kipy import KiCad
    return KiCad(socket_path=socket, client_name=f"cuprum-{os.getpid()}", kicad_token="", timeout_ms=TIMEOUT_MS)


def connect(pcb, client=None):
    """(KiCad, its Board) of the KiCad that has `pcb` open. `client(socket)` makes the connection (tests replace it).
    Raises KiCadError."""
    if os.environ.get("CUPRUM_BIND"):
        raise KiCadError("Cuprum runs in a container, which cannot reach KiCad")
    pcb = Path(pcb).resolve()
    if pcb.suffix != ".kicad_pcb":
        raise KiCadError("A snapshot has no board in KiCad")
    others, failed = [], None
    for socket in sockets():
        try:
            from kipy.proto.common.types import DocumentType
            kicad = (client or _client)(socket)
            documents = kicad.get_open_documents(DocumentType.DOCTYPE_PCB)
            for d in documents:
                if (Path(d.project.path) / d.board_filename).resolve() == pcb:
                    return kicad, kicad.get_board()
            others += [d.board_filename for d in documents]
        except ImportError:
            raise KiCadError("kicad-python is not installed") from None
        except Exception as e:          # a socket left behind, KiCad busy, or no board editor open
            failed = e
    if others:
        raise KiCadError(f"KiCad has another board open ({', '.join(others)}), not {pcb.name}")
    if failed is not None and "busy" in str(failed).lower():
        raise KiCadError("KiCad is busy: finish what is open there and try again")
    raise KiCadError(f"No KiCad with {pcb.name} open in its PCB editor was found (its API is enabled in Preferences > Plugins)")


# ---------------------------------------------------------------- what a finding is about
def has_place(finding):
    where, data = finding.get("where") or {}, finding.get("data") or {}
    return bool(where.get("refs") or where.get("net") or data.get("components") or data.get("nets")
                or where.get("x") is not None)


def _segment(p, a, b):
    """Distance from point p to the segment a-b."""
    (px, py), (ax, ay), (bx, by) = p, a, b
    dx, dy = bx - ax, by - ay
    t = 0 if dx == dy == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)


def _mm(v):
    return v.x / 1e6, v.y / 1e6


class Board:
    """What a finding can name on a kipy board, read once. Positions in mm."""

    def __init__(self, board):
        self.board = board
        self.footprints = {f.reference_field.text.value: f for f in board.get_footprints()}
        self.tracks, self.vias, self.pads = list(board.get_tracks()), list(board.get_vias()), list(board.get_pads())

    def copper(self):
        """(item, net, layer or None for all of them, distance from a point to it)."""
        from kipy.util.board_layer import canonical_name
        for t in self.tracks:
            points = [_mm(t.start)] + ([_mm(t.mid)] if hasattr(t, "mid") else []) + [_mm(t.end)]
            yield t, t.net.name, canonical_name(t.layer), lambda p, pts=points, w=t.width / 2e6: max(
                0.0, min(_segment(p, a, b) for a, b in zip(pts, pts[1:])) - w)
        for v in self.vias:
            yield v, v.net.name, None, lambda p, c=_mm(v.position), r=v.diameter / 2e6: max(0.0, math.dist(p, c) - r)
        for pad in self.pads:
            layers = pad.padstack.copper_layers
            r = max(layers[0].size.x, layers[0].size.y) / 2e6 if layers else 0.0
            yield pad, pad.net.name, None, lambda p, c=_mm(pad.position), r=r: max(0.0, math.dist(p, c) - r)

    def find(self, finding, layers=None):
        """(items, (x, y) or None) of a finding. In order: its parts; the copper at its point (of each of its nets); all the
        copper of its nets. `layers` maps the layer names of the board to KiCad's own."""
        where, data = finding.get("where") or {}, finding.get("data") or {}
        names = [str(n) for n in [*(where.get("refs") or []), *(data.get("components") or [])]]
        parts = [self.footprints[n] for n in dict.fromkeys(names) if n in self.footprints]
        point = (where["x"], where["y"]) if where.get("x") is not None and where.get("y") is not None else None
        if parts:
            return parts, point or _mm(parts[0].position)
        copper = list(self.copper())
        known = {net for _i, net, _l, _d in copper}
        # some checks name nets among the refs (the two nets of a clearance)
        nets = [n for n in dict.fromkeys([where.get("net"), *(data.get("nets") or []), *names]) if n in known and n]
        if point:
            layer = (layers or {}).get(where.get("layer"), where.get("layer"))
            here = [(d(point), net, item) for item, net, on, d in copper if on is None or layer is None or on == layer]
            near = []
            for net in nets or [None]:
                candidates = [(dist, n, item) for dist, n, item in here if dist <= NEAR_MM and net in (None, n)]
                if candidates:
                    best = min(c[0] for c in candidates)
                    near += [item for dist, _n, item in candidates if dist <= best + 0.05]
            if near:
                return near, point
        if nets:
            items = [item for item, net, _l, _d in copper if net in nets]
            first = items[0]
            return items, point or _mm(first.position if hasattr(first, "position") else first.start)
        return [], point


def show(kicad, board, finding, layers=None):
    """Select the objects of `finding` in KiCad and zoom to them; returns how many. Raises KiCadError when it has none."""
    try:
        items, point = Board(board).find(finding, layers)
        if not items:
            at = f" at ({point[0]:.3f}, {point[1]:.3f}) mm" if point else ""
            raise KiCadError(f"Nothing to select in KiCad{at}")
        board.clear_selection()
        board.add_to_selection(items)
        kicad.run_action(ZOOM)
    except KiCadError:
        raise
    except Exception as e:              # busy (a tool or dialog is active), closed meanwhile
        raise KiCadError(f"KiCad did not answer: {e}") from None
    return len(items)


# ---------------------------------------------------------------- DRC markers
def _inject(kicad, board, severity, message, point, items):
    from kipy.proto.board import board_commands_pb2 as commands
    command = commands.InjectDrcError()
    command.board.CopyFrom(board.document)
    command.severity = commands.DRS_ERROR if severity == "error" else commands.DRS_WARNING
    command.message = message
    command.position.x_nm, command.position.y_nm = (round(v * 1e6) for v in point)
    for item in items:
        command.items.add().value = item.id.value
    # kicad-python 0.9 has the message and no method of its own for it
    return kicad._client.send(command, commands.InjectDrcErrorResponse).marker.value


def unmark(board, markers):
    """Delete the markers with these ids; those that are gone already are left out by KiCad. Returns how many were asked."""
    from kipy.proto.common.types import KIID
    try:
        if markers:
            board.remove_items_by_id([KIID(value=m) for m in markers])
    except Exception as e:
        raise KiCadError(f"KiCad did not answer: {e}") from None
    return len(markers)


def mark(kicad, board, findings, layers=None, previous=(), added=None):
    """Put the errors and warnings of `findings` in KiCad's DRC markers, the errors first, in place of the markers
    `previous`, and open the DRC dialog: {added, without_place, left_out}. The new ids are appended to `added` as they are
    made, so that they are known even when KiCad stops answering halfway."""
    added = [] if added is None else added
    problems = sorted((f for f in findings if f["severity"] in ("error", "warning")), key=lambda f: f["severity"] != "error")
    unmark(board, list(previous))
    without = 0
    try:
        where = Board(board)
        for n, f in enumerate(problems):
            if len(added) >= MARKERS:
                return _done(kicad, added, without, len(problems) - n)
            items, point = where.find(f, layers) if has_place(f) else ([], None)
            if point is None:
                without += 1
                continue
            added.append(_inject(kicad, board, f["severity"], f"Cuprum {f.get('check', '')}: {f['message']}", point,
                                 items[:MARKER_ITEMS]))
    except Exception as e:
        raise KiCadError(f"KiCad did not answer: {e}") from None
    return _done(kicad, added, without, 0)


def _done(kicad, added, without, left_out):
    if added:
        try:
            kicad.run_action(DRC_DIALOG)
        except Exception:                   # the markers are there
            pass
    return {"added": len(added), "without_place": without, "left_out": left_out}
