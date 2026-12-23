// The board as one SVG: drawn once, pan and zoom only change the viewBox.
import type { BoardDrawing } from "./drawing";
import type {
  Board, Box, ClickInfo, Marker, OverlayContent, Pad, Pin, Severity, Size, View, ViewState, Visibility, Where,
} from "./types";
import {
  displayX, fitView, flipTransform, frameView, toDisplay, viewBox, zoomAt, zoomToView,
} from "./view";

const NO_NET = "no net";
const NS = "http://www.w3.org/2000/svg";
const INNER_COLORS = ["#c2a000", "#3fa34d", "#a050c0", "#d07a30", "#30b0b0", "#c05080"];
const REF_MIN_PX_PER_MM = 5;
const REF_SIZE_MM = 1.1;
const MARK_COLORS: Record<Severity, string> = {
  fail: "#ff4d4d", warn: "#ffb020", info: "#4da6ff", pass: "#4dd06a", in: "#3fb950", out: "#f0883e",
};

type Attrs = Record<string, string | number>;

function el<K extends keyof SVGElementTagNameMap>(tag: K, attrs: Attrs = {}, parent: Element | null = null): SVGElementTagNameMap[K] {
  const n = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, String(v));
  if (parent) parent.appendChild(n);
  return n;
}

const children = (g: SVGGElement) => Array.from(g.children) as SVGElement[];

function lighten(hex: string): string {
  const n = parseInt(hex.slice(1), 16);
  const f = (c: number) => Math.round(c + (255 - c) * 0.45);
  return `rgb(${f(n >> 16)},${f((n >> 8) & 255)},${f(n & 255)})`;
}

export function layerColor(name: string, index: number): string {
  if (name === "F.Cu") return "#c83434";
  if (name === "B.Cu") return "#4d7fc4";
  return INNER_COLORS[(index - 1) % INNER_COLORS.length];
}

interface Overlay {
  content: OverlayContent;
  layer: string | null;
  opacity: number;
}

// half the size of a numbered marker, in pixels; markers on one spot stand side by side
const MARKER_PX = 10;
const MARKER_SHAPES = {
  error: ["rect", { x: -9, y: -9, width: 18, height: 18, rx: 2 }],
  warning: ["path", { d: "M0 -12 L12 9 L-12 9 Z" }],
  info: ["circle", { r: MARKER_PX }],
} as const;

export class SvgBoard extends EventTarget implements BoardDrawing {
  readonly container: HTMLElement;
  readonly svg: SVGSVGElement;
  board: Board | null = null;
  view: View = { cx: 0, cy: 0, s: 1 };
  flipped = false;
  visible: Visibility = { pads: true, vias: true, footprints: true, references: true, overlays: true };
  layerVisible: Record<string, boolean> = {};
  layerNames: string[] = [];
  layerColors: Record<string, string> = {};
  netName = new Map<number, string>();
  selectedNet: number | null = null;

  private picker: ((info: ClickInfo) => void) | null = null;
  private tool: ((info: ClickInfo) => void) | null = null; // a tool on the board: takes the clicks before the picker
  private overlays = new Map<string, Overlay>();
  private root: SVGGElement;
  private tooltip: HTMLDivElement;
  private observer: ResizeObserver;
  private onKey: (e: KeyboardEvent) => void;

  // the groups of the drawing, made by build()
  private gCopper: Record<string, SVGGElement> = {};
  private gHl!: SVGGElement;
  private gVias!: SVGGElement;
  private gPads!: SVGGElement;
  private gFoot!: SVGGElement;
  private gOverlay: SVGGElement | null = null;
  private gRefs!: SVGGElement;
  private gMarks: SVGGElement | null = null;
  private fpHl: SVGGElement | null = null;
  private gMarkers: SVGGElement | null = null;
  private markers: Marker[] = [];
  private markerSelected: string | null = null;
  private gPins: SVGGElement | null = null;
  private pins: Pin[] = [];
  private padEls: SVGPathElement[] = [];
  private padDrilled: boolean[] = [];
  private footEls: SVGPathElement[] = [];
  private refEls: SVGTextElement[] = [];

  constructor(container: HTMLElement) {
    super();
    this.container = container;
    this.svg = el("svg", { xmlns: NS, preserveAspectRatio: "xMidYMid meet" });
    container.appendChild(this.svg);
    this.root = el("g", {}, this.svg);
    this.tooltip = document.createElement("div");
    this.tooltip.className = "tooltip";
    container.appendChild(this.tooltip);
    this.bindEvents();
    this.onKey = (e) => {
      if (e.key === "Escape") this.clearSelection();
    };
    window.addEventListener("keydown", this.onKey);
    this.observer = new ResizeObserver(() => this.applyView(false));
    this.observer.observe(container);
  }

  destroy(): void {
    window.removeEventListener("keydown", this.onKey);
    this.observer.disconnect();
    this.svg.remove();
    this.tooltip.remove();
    this.board = null;
  }

  // ---- board ----
  setBoard(board: Board, { keepView = false }: { keepView?: boolean } = {}): void {
    const prev = { view: { ...this.view }, flipped: this.flipped };
    this.board = board;
    this.netName = new Map(board.nets.map((n) => [n.code, n.name]));
    this.layerNames = board.layers.map((l) => l.name);
    this.layerColors = Object.fromEntries(this.layerNames.map((name, i) => [name, layerColor(name, i)]));
    for (const l of this.layerNames) if (!(l in this.layerVisible)) this.layerVisible[l] = true;
    this.build();
    if (keepView && prev.view.s > 0) {
      this.flipped = prev.flipped;
      this.view = prev.view;
      this.applyFlip();
      this.applyView();
    } else {
      this.flipped = false;
      this.applyFlip();
      this.fit();
    }
    this.applyVisibility();
    if (this.selectedNet !== null) this.renderHighlight();
    this.dispatchEvent(new CustomEvent("board")); // drawn again: panels and tools put their things back
  }

  private build(): void {
    const b = this.board!;
    this.root.replaceChildren();
    this.fpHl = null;
    const g = (cls: string) => el("g", { class: cls }, this.root);
    el("path", { class: "outline", d: b.outline, "fill-rule": "evenodd" }, g("outline-g"));

    this.gCopper = {};
    for (const name of [...this.layerNames].reverse()) {
      const grp = g("cu");
      grp.dataset.layer = name;
      grp.setAttribute("fill", this.layerColors[name]);
      grp.setAttribute("fill-rule", "evenodd");
      for (const e of b.copper[name] ?? []) el("path", { d: e.d, "data-net": e.net }, grp);
      this.gCopper[name] = grp;
    }
    this.gHl = g("hl"); // the selected net: above the copper, below vias, pads, outlines and references
    this.gHl.style.pointerEvents = "none";

    this.gVias = g("vias");
    for (const v of b.vias) {
      const c = el("circle", { cx: v.x, cy: v.y, r: v.dia / 2, class: "via-ring" }, this.gVias);
      c.dataset.net = String(v.net);
      c.dataset.layers = v.layers.join(",");
      const h = el("circle", { cx: v.x, cy: v.y, r: v.drill / 2, class: "hole" }, this.gVias);
      h.dataset.layers = v.layers.join(",");
    }

    this.gPads = g("pads");
    this.padEls = [];
    this.padDrilled = [];
    for (const p of b.pads) {
      if (!p.d) continue;
      const path = el("path", { d: p.d, "fill-rule": "evenodd" }, this.gPads);
      path.dataset.id = p.id;
      path.dataset.net = String(p.net);
      path.dataset.layers = p.layers.join(",");
      this.padEls.push(path);
      this.padDrilled.push(p.drill > 0);
      if (p.drill > 0) {
        const h = el("circle", { cx: p.x, cy: p.y, r: p.drill / 2, class: "hole" }, this.gPads);
        h.dataset.layers = p.layers.join(",");
      }
    }

    this.gFoot = g("footprints");
    this.gFoot.style.pointerEvents = "none";
    this.footEls = [];
    for (const f of b.footprints) {
      if (!f.d) continue;
      const path = el("path", { d: f.d, class: "fp-outline" + (f.side === "B" ? " back" : ""), "fill-rule": "evenodd" }, this.gFoot);
      path.dataset.side = f.side;
      this.footEls.push(path);
    }

    this.gOverlay = g("overlays");
    this.gOverlay.style.pointerEvents = "none";
    this.gRefs = g("refs");
    this.gRefs.style.pointerEvents = "none";
    this.refEls = b.footprints.map((f) => {
      const t = el("text", { class: "ref-text", "font-size": REF_SIZE_MM }, this.gRefs);
      t.textContent = f.ref;
      t.dataset.x = String((f.bbox[0] + f.bbox[2]) / 2);
      t.dataset.y = String((f.bbox[1] + f.bbox[3]) / 2);
      return t;
    });
    this.gMarks = g("marks");
    this.gMarks.style.pointerEvents = "none";
    this.gMarkers = g("markers");
    this.drawMarkers();
    this.gPins = g("pins");
    this.gPins.style.pointerEvents = "none";
    this.drawPins();
    for (const [name, overlay] of this.overlays) this.mountOverlay(name, overlay);
  }

  // Bottom view draws B.Cu last (on top); top view draws F.Cu last.
  private drawOrder(): string[] {
    return this.flipped ? [...this.layerNames] : [...this.layerNames].reverse();
  }

  private applyVisibility(): void {
    if (!this.board) return;
    for (const [name, grp] of Object.entries(this.gCopper)) grp.style.display = this.layerVisible[name] ? "" : "none";
    const anyLayer = (csv = "") => csv.split(",").some((l) => this.layerVisible[l]);
    this.gPads.style.display = this.visible.pads ? "" : "none";
    this.gVias.style.display = this.visible.vias ? "" : "none";
    this.gFoot.style.display = this.visible.footprints ? "" : "none";
    for (const n of children(this.gPads)) n.style.display = anyLayer(n.dataset.layers) ? "" : "none";
    for (const n of children(this.gVias)) n.style.display = anyLayer(n.dataset.layers) ? "" : "none";
    this.gOverlay!.style.display = this.visible.overlays ? "" : "none";
    for (const n of children(this.gOverlay!)) this.applyOverlayLayer(n);
    this.updateRefs();
    if (this.selectedNet !== null) this.renderHighlight();
  }

  setLayerVisible(name: string, on: boolean): void {
    this.layerVisible[name] = on;
    this.applyVisibility();
    this.viewChanged();
  }

  setVisible(key: keyof Visibility, on: boolean): void {
    this.visible[key] = on;
    this.applyVisibility();
    this.viewChanged();
  }

  viewState(): ViewState {
    return { view: { ...this.view }, flipped: this.flipped, visible: { ...this.visible }, layerVisible: { ...this.layerVisible } };
  }

  setView({ view, flipped, visible, layerVisible }: ViewState): void {
    if (!this.board) return;
    const turned = flipped !== this.flipped;
    const other = JSON.stringify([visible, layerVisible]) !== JSON.stringify([this.visible, this.layerVisible]);
    this.view = { ...view };
    this.flipped = flipped;
    if (turned) this.applyFlip();
    if (other) {
      this.visible = { ...visible };
      this.layerVisible = { ...layerVisible };
      this.applyVisibility();
    }
    this.applyView(false);
    if (turned && this.selectedNet !== null) this.renderHighlight();
  }

  private viewChanged(): void {
    if (this.board) this.dispatchEvent(new CustomEvent("view", { detail: this.viewState() }));
  }

  // an overlay of one copper layer hides with that layer; the others stay
  private applyOverlayLayer(g: SVGElement): void {
    const layer = g.dataset.layer;
    g.style.display = layer && this.layerNames.includes(layer) && !this.layerVisible[layer] ? "none" : "";
  }

  // pads and footprint outlines found only on the side facing away are faded and drawn below the others
  private applySide(): void {
    const side = this.flipped ? "F" : "B";
    for (const n of this.footEls) n.classList.toggle("far", n.dataset.side === side);
    const far = this.padEls.filter((n, i) => n.classList.toggle("far", !this.padDrilled[i] && n.dataset.layers === `${side}.Cu`));
    this.gPads.prepend(...far); // far pads have no drill, so no hole has to move with them
  }

  private updateRefs(): void {
    const show = this.visible.references && this.view.s >= REF_MIN_PX_PER_MM;
    const sx = this.flipped ? -1 : 1;
    for (const t of this.refEls) {
      t.style.display = show ? "" : "none";
      if (show) t.setAttribute("transform", `translate(${t.dataset.x} ${t.dataset.y}) scale(${sx} 1)`);
    }
  }

  // ---- view ----
  private size(): Size {
    const r = this.container.getBoundingClientRect();
    return { w: Math.max(r.width, 1), h: Math.max(r.height, 1) };
  }

  private bbox(): Box {
    return this.board!.bbox as Box;
  }

  fit(): void {
    if (!this.board) return;
    this.view = fitView(this.bbox(), this.size());
    this.applyView();
  }

  private applyFlip(): void {
    this.root.setAttribute("transform", flipTransform(this.bbox(), this.flipped));
    for (const name of this.drawOrder()) this.root.insertBefore(this.gCopper[name], this.gHl);
    this.applySide();
    this.placeMarkers();
  }

  private applyView(tell = true): void {
    if (!this.board) return;
    this.svg.setAttribute("viewBox", viewBox(this.view, this.size()));
    this.updateRefs();
    this.placeMarkers();
    if (tell) this.viewChanged();
  }

  isShown(x: number, y: number): boolean {
    if (!this.board) return false;
    const { w, h } = this.size();
    const dx = Math.abs(displayX(this.bbox(), this.flipped, x) - this.view.cx);
    return dx * this.view.s < w / 2 && Math.abs(y - this.view.cy) * this.view.s < h / 2;
  }

  // ---- numbered markers ----
  setMarkers(markers: Marker[], selected: string | null = null): void {
    this.markers = markers;
    this.markerSelected = selected;
    this.drawMarkers();
  }

  private drawMarkers(): void {
    if (!this.gMarkers) return;
    this.gMarkers.replaceChildren();
    const spots = new Map<string, number>();
    // the selected one last, on top
    for (const m of [...this.markers].sort((a, b) => Number(a.id === this.markerSelected) - Number(b.id === this.markerSelected))) {
      const spot = `${m.x.toFixed(1)},${m.y.toFixed(1)}`;
      const g = el("g", { class: `marker sev-${m.severity}${m.state ? ` cmp-${m.state}` : ""}${m.id === this.markerSelected ? " sel" : ""}` },
        this.gMarkers);
      g.dataset.marker = m.id;
      g.dataset.x = String(m.x);
      g.dataset.y = String(m.y);
      g.dataset.beside = String(spots.get(spot) ?? 0);
      spots.set(spot, (spots.get(spot) ?? 0) + 1);
      const [tag, attrs] = MARKER_SHAPES[m.severity];
      el(tag, attrs, g);
      el("text", { y: m.severity === "warning" ? 2 : 0 }, g).textContent = String(m.n);
      if (m.state === "fixed") el("path", { class: "tick", d: "M 6 -9 l 3 3 l 6 -7" }, g);
      if (m.state) el("text", { class: "state", y: MARKER_PX + 8 }, g).textContent = m.state;
      el("title", {}, g).textContent = `Finding ${m.n}: ${m.severity}${m.state ? `, ${m.state}` : ""}`;
    }
    this.placeMarkers();
  }

  // ---- numbered pins ----
  setPins(pins: Pin[]): void {
    this.pins = pins;
    this.drawPins();
  }

  private drawPins(): void {
    if (!this.gPins) return;
    this.gPins.replaceChildren();
    for (const p of this.pins) {
      const g = el("g", { class: "pin" }, this.gPins);
      g.dataset.pin = String(p.n);
      g.dataset.x = String(p.x);
      g.dataset.y = String(p.y);
      el("path", { d: "M0 0 L-6 -12 A 10 10 0 1 1 6 -12 Z" }, g); // its tip is on the point
      el("text", { y: -19 }, g).textContent = String(p.n);
    }
    this.placeMarkers();
  }

  private placeMarkers(): void {
    const k = 1 / (this.view.s || 1);
    for (const g of this.gPins ? children(this.gPins) : []) {
      g.setAttribute("transform", `translate(${g.dataset.x} ${g.dataset.y}) scale(${this.flipped ? -k : k} ${k})`);
    }
    if (!this.gMarkers) return;
    for (const g of children(this.gMarkers)) {
      const x = Number(g.dataset.x) + (this.flipped ? -1 : 1) * Number(g.dataset.beside) * MARKER_PX * 1.6 * k;
      g.setAttribute("transform", `translate(${x} ${g.dataset.y}) scale(${this.flipped ? -k : k} ${k})`);
    }
  }

  zoomAt(px: number, py: number, factor: number): void {
    this.view = zoomAt(this.view, this.size(), px, py, factor);
    this.applyView();
  }

  zoomTo(x: number, y: number, mm: number): void {
    if (!this.board) return;
    this.view = zoomToView(this.bbox(), this.flipped, this.size(), x, y, mm);
    this.applyView();
  }

  setFlipped(flag: boolean): void {
    if (flag === this.flipped || !this.board) return;
    this.view.cx = displayX(this.bbox(), true, this.view.cx);
    this.flipped = flag;
    this.applyFlip();
    this.applyView();
    if (this.selectedNet !== null) this.renderHighlight();
  }

  private bindEvents(): void {
    let drag: { x: number; y: number; moved: boolean; target: EventTarget | null } | null = null;
    this.svg.addEventListener("wheel", (e) => {
      e.preventDefault();
      const r = this.container.getBoundingClientRect();
      this.zoomAt(e.clientX - r.left, e.clientY - r.top, e.deltaY < 0 ? 1.15 : 1 / 1.15);
    }, { passive: false });
    this.svg.addEventListener("pointerdown", (e) => {
      if (e.button !== 0) return;
      drag = { x: e.clientX, y: e.clientY, moved: false, target: e.target };
      this.svg.setPointerCapture(e.pointerId);
    });
    this.svg.addEventListener("pointermove", (e) => {
      if (drag) {
        const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
        if (!drag.moved && Math.hypot(dx, dy) < 4) return;
        drag.moved = true;
        this.svg.classList.add("dragging");
        this.view.cx -= dx / this.view.s;
        this.view.cy -= dy / this.view.s;
        drag.x = e.clientX;
        drag.y = e.clientY;
        this.applyView();
        this.hideTip();
        return;
      }
      this.hover(e);
    });
    this.svg.addEventListener("pointerup", (e) => {
      if (!drag || e.button !== 0) return; // only a press of the main button that started here is a click
      const { moved, target } = drag; // pointer capture retargets pointerup to the svg
      drag = null;
      this.svg.classList.remove("dragging");
      if (!moved) this.click(e, target);
    });
    this.svg.addEventListener("pointerleave", () => this.hideTip());
  }

  private padAt(t: EventTarget | null): SVGElement | null {
    return t instanceof SVGElement && t.parentNode === this.gPads && t.dataset.id ? t : null;
  }

  private padInfo(n: SVGElement): { id: string; net: number; netName: string } {
    const net = Number(n.dataset.net);
    return { id: n.dataset.id!, net, netName: this.netName.get(net) || NO_NET };
  }

  private hover(e: PointerEvent): void {
    const p = this.padAt(e.target);
    if (!p) return this.hideTip();
    const info = this.padInfo(p);
    const r = this.container.getBoundingClientRect();
    this.tooltip.textContent = `${info.id} · ${info.netName}`;
    this.tooltip.style.display = "block";
    this.tooltip.style.left = `${e.clientX - r.left + 14}px`;
    this.tooltip.style.top = `${e.clientY - r.top + 14}px`;
  }

  private hideTip(): void {
    this.tooltip.style.display = "none";
  }

  // Picker: while set, clicks go to fn instead of selecting.
  setPicker(fn: ((info: ClickInfo) => void) | null): void {
    this.picker = fn;
    this.svg.classList.toggle("picking", !!(fn || this.tool));
  }

  setTool(fn: ((info: ClickInfo) => void) | null): void {
    this.tool = fn;
    this.svg.classList.toggle("picking", !!(fn || this.picker));
    this.dispatchEvent(new CustomEvent("tool", { detail: fn }));
  }

  get activeTool(): ((info: ClickInfo) => void) | null {
    return this.tool;
  }

  private clickInfo(e: PointerEvent, t: EventTarget | null): ClickInfo {
    const r = this.container.getBoundingClientRect();
    const [dx, dy] = toDisplay(this.view, this.size(), e.clientX - r.left, e.clientY - r.top);
    const x = displayX(this.bbox(), this.flipped, dx);
    const info: ClickInfo = { kind: "none", x: Math.round(x * 1000) / 1000, y: Math.round(dy * 1000) / 1000 };
    const pad = this.padAt(t);
    if (pad) {
      const order = this.flipped ? [...this.layerNames].reverse() : this.layerNames;
      const layers = pad.dataset.layers!.split(",");
      Object.assign(info, this.padInfo(pad), {
        kind: "pad", pad: pad.dataset.id,
        layer: order.find((l) => layers.includes(l) && this.layerVisible[l]) || layers[0],
      });
    } else if (t instanceof SVGElement && t.parentNode instanceof SVGElement && t.parentNode.dataset.layer && t.dataset.net) {
      const net = Number(t.dataset.net);
      Object.assign(info, { kind: "copper", net, netName: this.netName.get(net) || NO_NET, layer: t.parentNode.dataset.layer });
    }
    return info;
  }

  private click(e: PointerEvent, target: EventTarget | null): void {
    if (!this.board) return;
    const take = this.tool || this.picker;
    if (take) {
      take(this.clickInfo(e, target));
      return;
    }
    const marker = target instanceof SVGElement ? target.closest<SVGElement>("[data-marker]") : null;
    if (marker) {
      this.dispatchEvent(new CustomEvent("marker-click", { detail: { id: marker.dataset.marker! } }));
      return;
    }
    const p = this.padAt(target);
    if (!p) return this.clearSelection(); // copper, bare board or outside it
    const info = this.padInfo(p);
    this.selectNet(info.net);
    const padData: Pad | undefined = this.board.pads.find((q) => q.id === info.id);
    this.dispatchEvent(new CustomEvent("pad-click", { detail: { pad: info.id, net: info.net, padData } }));
    this.container.dispatchEvent(new CustomEvent("pad-click", { detail: { pad: info.id, net: info.net }, bubbles: true }));
  }

  // ---- selection ----
  selectNet(code: number): void {
    this.selectedNet = code;
    this.svg.classList.add("sel-active");
    this.renderHighlight();
    this.dispatchEvent(new CustomEvent("net-select", { detail: { net: code } }));
  }

  footprintsOf(refs: string[]): Board["footprints"] {
    return this.board ? this.board.footprints.filter((f) => refs.includes(f.ref)) : [];
  }

  // outline one footprint or a list of them and frame them all; refs that are not on the board are ignored
  selectFootprint(refs: string | string[]): void {
    const found = this.footprintsOf(([] as string[]).concat(refs));
    this.clearFootprint();
    if (!found.length) return;
    const pad = 1.5;
    this.fpHl = el("g", { class: "fp-hl" }, this.gMarks);
    for (const { ref, bbox } of found) {
      const [x0, y0, x1, y1] = bbox as Box;
      el("rect", { x: x0 - pad, y: y0 - pad, width: x1 - x0 + 2 * pad, height: y1 - y0 + 2 * pad,
        class: "fp-hl-rect", "data-ref": ref }, this.fpHl);
    }
    this.view = frameView(this.bbox(), this.flipped, this.size(), found.map((f) => f.bbox as Box), pad);
    this.applyView();
  }

  // show what a finding points at: its position, or else its footprints, and its net; what was shown before is cleared
  showFinding(where: Where, mark?: Severity): void {
    if (!this.board) return;
    this.clearMarks();
    this.clearSelection();
    const net = where.net ? this.board.nets.find((n) => n.name === where.net) : undefined;
    if (net) this.selectNet(net.code);
    if (typeof where.x === "number" && typeof where.y === "number") {
      this.zoomTo(where.x, where.y, 6);
      this.mark("finding", where.x, where.y, mark, 0.8);
    } else if (where.refs) this.selectFootprint(where.refs);
  }

  // a finding of the schematic with nothing to show on the board
  schematicOnly(where: Where): boolean {
    return where.sheet !== undefined && typeof where.x !== "number" && !this.footprintsOf(where.refs || []).length &&
      !(this.board && this.board.nets.some((n) => n.name === where.net));
  }

  clearFootprint(): void {
    this.fpHl?.remove();
    this.fpHl = null;
  }

  clearSelection(): void {
    this.clearFootprint();
    if (this.selectedNet === null) return;
    this.selectedNet = null;
    this.svg.classList.remove("sel-active");
    this.gHl.replaceChildren();
    for (const n of this.root.querySelectorAll(".pad-hi, .via-hi")) n.classList.remove("pad-hi", "via-hi");
    this.dispatchEvent(new CustomEvent("net-select", { detail: { net: null } }));
  }

  private renderHighlight(): void {
    if (!this.board) return;
    const net = String(this.selectedNet);
    this.gHl.replaceChildren();
    for (const name of this.drawOrder()) {
      if (!this.layerVisible[name]) continue;
      for (const e of this.board.copper[name] ?? []) {
        if (String(e.net) !== net) continue;
        el("path", { d: e.d, fill: this.layerColors[name], stroke: lighten(this.layerColors[name]), "fill-rule": "evenodd" }, this.gHl);
      }
    }
    for (const n of children(this.gPads)) n.classList.toggle("pad-hi", n.dataset.net === net);
    for (const n of children(this.gVias)) n.classList.toggle("via-hi", n.dataset.net === net);
  }

  // ---- overlay API (used by the results views) ----
  // layer: the copper layer the overlay belongs to, if it is only one
  setOverlay(name: string, content: OverlayContent, layer: string | null = null, opacity = 1): void {
    this.clearOverlay(name);
    this.overlays.set(name, { content, layer, opacity });
    if (this.board) this.mountOverlay(name, { content, layer, opacity });
  }

  setOverlayOpacity(name: string, opacity: number): void {
    const overlay = this.overlays.get(name);
    if (!overlay) return;
    overlay.opacity = opacity;
    const g = this.gOverlay?.querySelector<SVGGElement>(`[data-overlay="${name}"]`);
    if (g) g.style.opacity = String(opacity);
  }

  private mountOverlay(name: string, { content, layer, opacity }: Overlay): void {
    const g = el("g", { "data-overlay": name }, this.gOverlay);
    g.style.opacity = String(opacity);
    if (layer) g.dataset.layer = layer;
    if (typeof content === "string") {
      g.innerHTML = content;
    } else {
      const [x0, y0, x1, y1] = content.bbox;
      el("image", { href: content.image, x: x0, y: y0, width: x1 - x0, height: y1 - y0,
        preserveAspectRatio: "none", style: "image-rendering: pixelated" }, g);
    }
    this.applyOverlayLayer(g);
  }

  clearOverlay(name: string): void {
    this.overlays.delete(name);
    if (!this.gOverlay) return;
    for (const g of this.gOverlay.querySelectorAll(`[data-overlay="${name}"]`)) g.remove();
  }

  mark(id: string, x: number, y: number, severity: Severity = "warn", r = 1.5): void {
    if (!this.gMarks) return;
    this.gMarks.querySelector(`[data-mark="${id}"]`)?.remove();
    el("circle", { class: "mark", "data-mark": id, cx: x, cy: y, r, stroke: MARK_COLORS[severity] ?? MARK_COLORS.warn }, this.gMarks);
  }

  clearMark(id: string): void {
    this.gMarks?.querySelector(`[data-mark="${id}"]`)?.remove();
  }

  clearMarks(): void {
    if (!this.gMarks) return;
    for (const m of this.gMarks.querySelectorAll("[data-mark]")) m.remove();
  }
}
