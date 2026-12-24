"""Colour maps rendered as PNG overlays (RGBA, transparent outside the valid cells)."""
import base64
import io
import math
import zipfile

import numpy as np
from PIL import Image

MAX_SIDE = 1500
# (position 0..1, colour)
RATIO_STOPS = [(0.0, "#3fb950"), (0.8 / 1.5, "#d29922"), (1 / 1.5, "#f85149"), (1.0, "#f85149")]
POTENTIAL_STOPS = [(0.0, "#2b3a8f"), (0.5, "#1f9ab0"), (1.0, "#f4e04d")]
# what a map can be coloured with besides its own stops ("default"); colour-blind safe, sampled from matplotlib
_PALETTES = {
    "inferno": "000004 210c4a 57106e 8a226a bc3754 e45a31 f98e09 f9cb35 fcffa4",
    "viridis": "440154 472d7b 3b528b 2c728e 21918c 28ae80 5ec962 addc30 fde725",
    "cividis": "00224e 1a386f 434e6c 61656f 7d7c78 9b9476 bcae6c dec958 fee838",
}
PALETTES = {name: [(i / 8, "#" + c) for i, c in enumerate(colours.split())] for name, colours in _PALETTES.items()}
LOG_DECADES = 1000          # a log scale over values that start at zero or below starts this far under its maximum
ARROWS = 500                # the most current arrows kept of one map
ARROW_STEP_MM = 0.6         # never closer than this
ARROW_FLOOR = 0.01          # weaker than this part of the strongest: no arrow
HIDE_SLACK = 1 / 4000       # the stored values keep 13 bits: a value this close to an end is not out of range


def _rgb(h):
    return [int(h[i:i + 2], 16) for i in (1, 3, 5)]


def colorize(values, valid, vmin, vmax, stops, alpha=215, log=False, hide=False):
    """RGBA picture of `values`: out of range takes the colour of the end, or nothing with `hide`. `log` needs vmin > 0."""
    v = np.nan_to_num(values)
    if hide:
        valid = valid & (v >= vmin - abs(vmin) * HIDE_SLACK - 1e-9) & (v <= vmax + abs(vmax) * HIDE_SLACK + 1e-9)
    if log:
        span = np.log(vmax / vmin) if vmax > vmin else 1.0
        t = np.clip(np.log(np.maximum(v, vmin) / vmin) / span, 0, 1)
    else:
        t = np.clip((v - vmin) / (vmax - vmin if vmax > vmin else 1.0), 0, 1)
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


def arrows(jx, jy, valid, x0, y0, step, limit=ARROWS):
    """The current of a layer on a coarse grid: {step (mm between arrows), points: [[x, y, jx, jy]]} with mm and A/mm, or
    None where nothing flows. An arrow is the mean current of the valid cells of one block of k x k, on the one of them
    nearest their middle, so it is on the copper."""
    ii, jj = np.nonzero(valid)
    if not len(ii):
        return None
    k = max(1, math.ceil(ARROW_STEP_MM / step))
    while True:
        key = (ii // k) * (valid.shape[1] // k + 1) + jj // k
        used = np.bincount(key) > 0                     # the blocks with cells: much quicker than sorting them out
        if used.sum() <= limit:
            break
        k = max(k + 1, int(k * 1.2))
    of = (np.cumsum(used) - 1)[key]
    n = np.bincount(of)
    mean = lambda a: np.bincount(of, a) / n
    ax, ay, ci, cj = mean(jx[ii, jj]), mean(jy[ii, jj]), mean(ii), mean(jj)
    order = np.lexsort(((ii - ci[of]) ** 2 + (jj - cj[of]) ** 2, of))
    near = order[np.r_[0, np.cumsum(n)[:-1]]]
    size = np.hypot(ax, ay)
    keep = (size > 0) & (size >= ARROW_FLOOR * size.max())
    points = [[round(float(x0 + jj[c] * step), 3), round(float(y0 + ii[c] * step), 3), float(f"{u:.3g}"), float(f"{v:.3g}")]
              for c, u, v in zip(near[keep], ax[keep], ay[keep])]
    return {"step": round(k * step, 4), "points": points} if points else None


def overlay(oid, title, layer, case, values, valid, bbox, vmin, vmax, unit, label, stops, alpha=215):
    """A map of `values` where `valid`, coloured by `stops` between vmin and vmax; `alpha` of the picture, one number or one per cell."""
    bbox = [round(float(b), 4) for b in bbox]
    return {"id": oid, "title": title, "kind": "image", "layer": layer, "case": case,
            "png_base64": png_base64(colorize(values, valid, vmin, vmax, stops, alpha)), "npz": npz(values, valid, bbox), "bbox": bbox,
            "colorbar": {"min": float(vmin), "max": float(vmax), "unit": unit, "label": label,
                         "stops": [[p, c] for p, c in stops]}}
