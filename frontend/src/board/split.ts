// Two views of one board side by side: they move together, and two maps of one quantity share their colour scale.
import type { components } from "../api/schema";
import type { BoardDrawing } from "./drawing";

type ColorBar = components["schemas"]["ColorBar"];
type Overlay = components["schemas"]["Overlay"];

export interface Scale {
  min: number;
  max: number;
}

/**
 * The wider of the two ranges, when both maps are pictures of stored values in the same unit and colours; null when
 * each has to keep its own.
 */
export function sharedScale(a: Overlay | null | undefined, b: Overlay | null | undefined): Scale | null {
  const x = a?.colorbar, y = b?.colorbar;
  if (!x || !y || a!.kind !== "image" || b!.kind !== "image") return null;
  if (x.unit !== y.unit || JSON.stringify(x.stops) !== JSON.stringify(y.stops)) return null;
  return { min: Math.min(x.min, y.min), max: Math.max(x.max, y.max) };
}

export const withScale = (bar: ColorBar, scale: Scale | null): ColorBar => (scale ? { ...bar, ...scale } : bar);

/** Draw a map of a run on a board; `image` is the picture of one that is not a drawing. */
export function putMap(d: BoardDrawing, name: string, map: Overlay, image: string, opacity = 1): void {
  if (map.kind === "svg") d.setOverlay(name, map.svg!, map.layer || null);
  else d.setOverlay(name, { image, bbox: [...map.bbox] }, map.layer || null, opacity);
}

/**
 * `b` follows `a` and the other way round; `linked` once `b` has its board. Each takes the other's view without saying
 * so, which is why nothing loops. Returns how to undo it.
 */
export function linkViews(a: BoardDrawing, b: BoardDrawing, linked: () => void = () => {}): () => void {
  const toB = () => b.setView(a.viewState());
  const toA = () => a.setView(b.viewState());
  let done = false;
  // only once `b` has a board: the view it fits when it is drawn must not move `a`
  const start = () => {
    if (done || !b.board) return;
    done = true;
    toB();
    a.addEventListener("view", toB);
    b.addEventListener("view", toA);
    linked();
  };
  b.addEventListener("board", start);
  start();
  return () => {
    b.removeEventListener("board", start);
    a.removeEventListener("view", toB);
    b.removeEventListener("view", toA);
  };
}
