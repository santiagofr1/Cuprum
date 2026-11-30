"""Colour maps rendered as PNG overlays (RGBA, transparent outside the valid cells)."""
import base64
import io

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


def overlay(oid, title, layer, case, rgba, bbox, vmin, vmax, unit, label, stops):
    return {"id": oid, "title": title, "kind": "image", "layer": layer, "case": case,
            "png_base64": png_base64(rgba), "bbox": [round(float(b), 4) for b in bbox],
            "colorbar": {"min": float(vmin), "max": float(vmax), "unit": unit, "label": label,
                         "stops": [[p, c] for p, c in stops]}}
