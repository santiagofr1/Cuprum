"""Static pictures of the maps for the printed report: a grey board with the overlay on top (PIL, no browser needed)."""
import base64
import io
import re

from PIL import Image, ImageChops, ImageDraw

WIDTH = 900
NUM = re.compile(r"-?\d+(?:\.\d+)?")
PAPER, BOARD, COPPER, PAD, EDGE = "#ffffff", "#e9ebee", "#a9afb7", "#7d848d", "#2b2f36"


def rings(d):
    """Polygon rings [(x, y), ...] of a path made of 'M x y L x y ... Z' pieces."""
    for part in (d or "").split("Z"):
        nums = [float(n) for n in NUM.findall(part)]
        pts = list(zip(nums[0::2], nums[1::2]))
        if len(pts) >= 3:
            yield pts


class Canvas:
    def __init__(self, bbox, width=WIDTH, margin=1.0):
        x0, y0, x1, y1 = bbox
        self.x0, self.y0 = x0 - margin, y0 - margin
        self.scale = width / (x1 - x0 + 2 * margin)
        self.size = (width, max(int((y1 - y0 + 2 * margin) * self.scale), 1))

    def px(self, pts):
        return [((x - self.x0) * self.scale, (y - self.y0) * self.scale) for x, y in pts]

    def fill(self, im, d, color):
        """Even-odd fill of a path: each ring is XOR-ed into a mask, so holes stay empty."""
        mask = Image.new("1", self.size, 0)
        for ring in rings(d):
            one = Image.new("1", self.size, 0)
            ImageDraw.Draw(one).polygon(self.px(ring), fill=1)
            mask = ImageChops.logical_xor(mask, one)
        im.paste(color, mask=mask)


def base_image(board, canvas, layers):
    im = Image.new("RGB", canvas.size, PAPER)
    canvas.fill(im, board["outline"], BOARD)
    for name in reversed([l["name"] for l in board["layers"]]):
        if layers is None or name in layers:
            for e in board["copper"].get(name, []):
                canvas.fill(im, e["d"], COPPER)
    for p in board["pads"]:
        if p.get("d") and (layers is None or any(l in layers for l in p["layers"])):
            canvas.fill(im, p["d"], PAD)
    draw = ImageDraw.Draw(im)
    for ring in rings(board["outline"]):
        draw.line(canvas.px(ring + ring[:1]), fill=EDGE, width=2)
    return im


def _paste(im, canvas, o):
    if o.get("kind") == "svg":
        layer = Image.new("RGBA", im.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        pts = canvas.px(o["points"])
        d.polygon(pts, fill=(255, 176, 32, 90))
        d.line(pts + pts[:1], fill=(214, 130, 0, 255), width=3, joint="curve")
        return Image.alpha_composite(im.convert("RGBA"), layer).convert("RGB")
    over = Image.open(io.BytesIO(base64.b64decode(o["png_base64"]))).convert("RGBA")
    x0, y0, x1, y1 = o["bbox"]
    (ax, ay), (bx, by) = canvas.px([(x0, y0), (x1, y1)])
    over = over.resize((max(int(bx - ax), 1), max(int(by - ay), 1)), Image.NEAREST)
    layer = Image.new("RGBA", im.size, (0, 0, 0, 0))
    layer.paste(over, (int(ax), int(ay)))
    return Image.alpha_composite(im.convert("RGBA"), layer).convert("RGB")


def static_maps(board, results):
    """{overlay id: data URI of a PNG} for every overlay of the results."""
    canvas = Canvas(board["bbox"])
    bases, out = {}, {}
    for row in results["checks"]:
        for o in row["overlays"]:
            key = o.get("layer") or None
            if key not in bases:
                bases[key] = base_image(board, canvas, {key} if key else None)
            buf = io.BytesIO()
            _paste(bases[key].copy(), canvas, o).save(buf, "PNG", optimize=True)
            out[o["id"]] = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    return out


def map_picture(board, overlay, max_side=1400):
    """PNG bytes of one overlay over the board, neither side longer than `max_side` pixels (margins aside)."""
    x0, y0, x1, y1 = board["bbox"]
    canvas = Canvas(board["bbox"], width=max(1, int(min(WIDTH, max_side * (x1 - x0 + 2) / (y1 - y0 + 2)))))
    layer = overlay.get("layer")
    buf = io.BytesIO()
    _paste(base_image(board, canvas, {layer} if layer else None), canvas, overlay).save(buf, "PNG", optimize=True)
    return buf.getvalue()
