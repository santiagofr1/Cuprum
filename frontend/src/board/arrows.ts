// The arrows of the current on a density map, as SVG in board mm: a pure function of what the run kept.
import type { components } from "../api/schema";

export type Arrows = components["schemas"]["Arrows"];

const LENGTH = 0.95; // of the step: the longest arrow
const HEAD = 0.35; // of its length

const n = (v: number) => +v.toFixed(3);

/** The |J| (A/mm) drawn at full length: the 95th percentile, so one hot spot does not shrink every other arrow. */
export function fullScale(points: Arrows["points"]): number {
  const sizes = points.map(([, , u, v]) => Math.hypot(u, v)).sort((a, b) => a - b);
  return sizes.length ? sizes[Math.floor((sizes.length - 1) * 0.95)] : 0;
}

/** One path for all arrows, each centred on its point, as long as its |J| (up to the full scale). */
export function arrowsPath({ step, points }: Arrows): string {
  const full = fullScale(points);
  let d = "";
  for (const [x, y, u, v] of points) {
    const size = Math.hypot(u, v);
    if (!size || !full) continue;
    const length = step * LENGTH * Math.min(1, size / full);
    const [ux, uy] = [u / size, v / size];
    const [hx, hy] = [x + (ux * length) / 2, y + (uy * length) / 2];
    const head = length * HEAD;
    const [bx, by] = [hx - ux * head, hy - uy * head];
    d += `M${n(x - (ux * length) / 2)} ${n(y - (uy * length) / 2)}L${n(hx)} ${n(hy)}` +
      `M${n(bx - uy * head * 0.6)} ${n(by + ux * head * 0.6)}L${n(hx)} ${n(hy)}L${n(bx + uy * head * 0.6)} ${n(by - ux * head * 0.6)}`;
  }
  return d;
}

/** What the drawing takes as an overlay: white arrows with a dark edge, readable over any colour of the map. */
export function arrowsSvg(arrows: Arrows): string {
  const d = arrowsPath(arrows);
  const line = (colour: string, width: number) => `<path class="arrows" d="${d}" fill="none" stroke="${colour}" ` +
    `stroke-width="${n(arrows.step * width)}" stroke-linecap="round" stroke-linejoin="round"/>`;
  return line("#000000", 0.2) + line("#ffffff", 0.09);
}

/** Why the arrows cannot be drawn on any of these maps; "" when they can. */
export function arrowsWhy(maps: ({ id: string; arrows?: Arrows | null } | null)[]): string {
  if (maps.some((m) => m?.arrows)) return "";
  if (!maps.some((m) => m?.id.startsWith("density:"))) return "Arrows are drawn on current density maps";
  return "This run kept no current directions: run the checks again";
}
