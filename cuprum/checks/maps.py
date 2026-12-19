"""Colour maps rendered as PNG overlays (RGBA, transparent outside the valid cells)."""
import base64
import io
import zipfile

import numpy as np
from PIL import Image

MAX_SIDE = 1500
# (position 0..1, colour)
RATIO_STOPS = [(0.0, "#3fb950"), (0.8 / 1.5, "#d29922"), (1 / 1.5, "#f85149"), (1.0, "#f85149")]
POTENTIAL_STOPS = [(0.0, "#2b3a8f"), (0.5, "#1f9ab0"), (1.0, "#f4e04d")]


def _rgb(h):
    return [int(h[i:i + 2], 16) for i in (1, 3, 5)]


def colorize(values, valid, vmin, vmax, stops, alpha=215):
    t = np.clip((np.nan_to_num(values) - vmin) / (vmax - vmin if vmax > vmin else 1.0), 0, 1)
    pos = [p for p, _ in stops]
    cols = np.array([_rgb(c) for _, c in stops], float)
    img = np.zeros(values.shape + (4,), np.uint8)
    for ch in range(3):
        img[..., ch] = np.interp(t, pos, cols[:, ch]).astype(np.uint8)
    img[..., 3] = np.where(valid, alpha, 0)
    return img


def png_base64(rgba, max_side=MAX_SIDE):
    im = Image.fromarray(rgba, "RGBA")
    if max(im.size) > max_side:
        s = max_side / max(im.size)
        im = im.resize((max(1, round(im.width * s)), max(1, round(im.height * s))), Image.NEAREST)
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    return base64.b64encode(buf.getvalue()).decode()


def npz(values, valid, bbox, max_side=MAX_SIDE):
    """The values of a map as the bytes of an .npz: `values` (not a number where not valid; 4 figures) and `bbox`, at the size of its picture."""
    v = np.where(valid, values, np.nan).astype(np.float32)
    if max(v.shape) > max_side:
        s = max_side / max(v.shape)
        rows, cols = (np.minimum((np.arange(max(1, round(n * s))) + 0.5) * n / max(1, round(n * s)), n - 1).astype(int) for n in v.shape)
        v = v[np.ix_(rows, cols)]
    bits = v.view(np.uint32)
    bits &= np.uint32(0xFFFFF800)                        # 13 bits of fraction: 1 part in 8000, and a third of the size
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=4) as z:
        for name, a in (("values", v), ("bbox", np.asarray(bbox, float))):
            one = io.BytesIO()
            np.save(one, a)
            z.writestr(zipfile.ZipInfo(f"{name}.npy", (1980, 1, 1, 0, 0, 0)), one.getvalue(), zipfile.ZIP_DEFLATED, 4)
    return buf.getvalue()


def overlay(oid, title, layer, case, values, valid, bbox, vmin, vmax, unit, label, stops):
    """A map of `values` where `valid`, coloured by `stops` between vmin and vmax."""
    bbox = [round(float(b), 4) for b in bbox]
    return {"id": oid, "title": title, "kind": "image", "layer": layer, "case": case,
            "png_base64": png_base64(colorize(values, valid, vmin, vmax, stops)), "npz": npz(values, valid, bbox), "bbox": bbox,
            "colorbar": {"min": float(vmin), "max": float(vmax), "unit": unit, "label": label,
                         "stops": [[p, c] for p, c in stops]}}
