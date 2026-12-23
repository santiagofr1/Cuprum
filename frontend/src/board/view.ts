// Geometry of the view, without DOM. "Display" space is board mm after the flip; pixels are relative to the container.
import type { Box, Size, View } from "./types";

export const FIT_MARGIN = 0.92;
export const MIN_SCALE = 0.5;
export const MAX_SCALE = 400;

export function fitView(bbox: Box, size: Size): View {
  const [x0, y0, x1, y1] = bbox;
  const s = Math.min(size.w / (x1 - x0), size.h / (y1 - y0)) * FIT_MARGIN;
  return { cx: (x0 + x1) / 2, cy: (y0 + y1) / 2, s };
}

export function toDisplay(view: View, size: Size, px: number, py: number): [number, number] {
  return [view.cx + (px - size.w / 2) / view.s, view.cy + (py - size.h / 2) / view.s];
}

/** Zoom by `factor`, keeping the point under the pixel (px, py) where it is. */
export function zoomAt(view: View, size: Size, px: number, py: number, factor: number): View {
  const [x, y] = toDisplay(view, size, px, py);
  const s = Math.min(Math.max(view.s * factor, MIN_SCALE), MAX_SCALE);
  return { s, cx: x - (px - size.w / 2) / s, cy: y - (py - size.h / 2) / s };
}

/** x mirrored about the middle of the board: board <-> display when the view is from below (its own inverse). */
export function mirrorX(bbox: Box, x: number): number {
  return bbox[0] + bbox[2] - x;
}

export function displayX(bbox: Box, flipped: boolean, x: number): number {
  return flipped ? mirrorX(bbox, x) : x;
}

export function flipTransform(bbox: Box, flipped: boolean): string {
  return flipped ? `translate(${bbox[0] + bbox[2]} 0) scale(-1 1)` : "";
}

export function viewBox(view: View, size: Size): string {
  const { cx, cy, s } = view;
  return `${cx - size.w / (2 * s)} ${cy - size.h / (2 * s)} ${size.w / s} ${size.h / s}`;
}

/** Centre the board point (x, y) with `mm` millimetres across the shorter side. */
export function zoomToView(bbox: Box, flipped: boolean, size: Size, x: number, y: number, mm: number): View {
  return { cx: displayX(bbox, flipped, x), cy: y, s: Math.min(size.w, size.h) / mm };
}

/** Frame all the boxes, each grown by `pad`, with 3 mm more on every side. */
export function frameView(bbox: Box, flipped: boolean, size: Size, boxes: Box[], pad: number): View {
  const x0 = Math.min(...boxes.map((b) => b[0])), y0 = Math.min(...boxes.map((b) => b[1]));
  const x1 = Math.max(...boxes.map((b) => b[2])), y1 = Math.max(...boxes.map((b) => b[3]));
  const span = Math.max(x1 - x0, y1 - y0) + 2 * pad + 6;
  return { cx: displayX(bbox, flipped, (x0 + x1) / 2), cy: (y0 + y1) / 2, s: Math.min(size.w, size.h) / span };
}
