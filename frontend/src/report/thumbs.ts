// A thumbnail of each finding with a position: the board around it. Each layer is drawn once, hidden, and every
// thumbnail points at it; one is drawn when it first comes on screen, and all of them before printing.
import type { Board } from "../api/client";
import { layerColor } from "../board/svg";
import type { Finding } from "../review/logic";

const NS = "http://www.w3.org/2000/svg";
export const THUMB_MM = [12, 9] as const; // of board in one thumbnail

export interface Spot {
  x: number;
  y: number;
  layer: string;
  severity: Finding["severity"];
}

export function spot(board: Board, f: Finding): Spot | null {
  const { x, y, layer } = f.where;
  if (typeof x !== "number" || typeof y !== "number") return null;
  const names = board.layers.map((l) => l.name);
  return { x, y, layer: layer && names.includes(layer) ? layer : (names[0] ?? ""), severity: f.severity };
}

function svg(tag: string, attrs: Record<string, string | number>, parent: Element): Element {
  const n = parent.ownerDocument.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, String(v));
  parent.append(n);
  return n;
}

export class Thumbs {
  private layers = new Set<string>();
  private pending = new Map<Element, () => void>();
  private seen: IntersectionObserver | null = null;

  constructor(private board: Board, private host: () => Element) {}

  private layer(name: string): string {
    const k = this.board.layers.findIndex((l) => l.name === name), id = `thumb-layer-${k}`;
    if (this.layers.has(id)) return id;
    this.layers.add(id);
    const hidden = svg("svg", { width: 0, height: 0, "aria-hidden": "true", style: "position:absolute" }, this.host());
    const g = svg("g", { id, "fill-rule": "evenodd" }, svg("defs", {}, hidden));
    svg("path", { d: this.board.outline, class: "thumb-board" }, g);
    const copper = this.board.copper as Record<string, { d: string }[]>;
    for (const e of copper[name] ?? []) svg("path", { d: e.d, fill: layerColor(name, k) }, g);
    for (const p of this.board.pads) if (p.d && p.layers.includes(name)) svg("path", { d: p.d, class: "thumb-pad" }, g);
    for (const v of this.board.vias) {
      if (!v.layers.includes(name)) continue;
      svg("circle", { cx: v.x, cy: v.y, r: v.dia / 2, class: "thumb-via" }, g);
      svg("circle", { cx: v.x, cy: v.y, r: v.drill / 2, class: "thumb-hole" }, g);
    }
    return id;
  }

  private draw(target: Element, at: Spot): void {
    if (at.layer) svg("use", { href: `#${this.layer(at.layer)}` }, target);
    svg("circle", { cx: at.x, cy: at.y, r: Math.min(...THUMB_MM) / 8, class: `thumb-mark sev-${at.severity}` }, target);
  }

  private done(target: Element): void {
    this.pending.get(target)?.();
    this.pending.delete(target);
    this.seen?.unobserve(target);
  }

  /** Draw `target` (an empty svg) when it comes near the screen. Returns how to forget it. */
  watch(target: Element, at: Spot): () => void {
    this.seen ??= new IntersectionObserver((entries) => {
      for (const e of entries) if (e.isIntersecting) this.done(e.target);
    }, { rootMargin: "300px" });
    this.pending.set(target, () => this.draw(target, at));
    this.seen.observe(target);
    return () => {
      this.pending.delete(target);
      this.seen?.unobserve(target);
    };
  }

  drawAll(): void {
    for (const target of [...this.pending.keys()]) this.done(target);
  }
}
