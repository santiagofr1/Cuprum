// Board viewer: one SVG, draw once, pan/zoom only change the viewBox.
import { buildPanel } from "/static/viewer_panel.js";

const STRINGS = { noNet: "no net" };

const NS = "http://www.w3.org/2000/svg";
const INNER_COLORS = ["#c2a000", "#3fa34d", "#a050c0", "#d07a30", "#30b0b0", "#c05080"];
const REF_MIN_PX_PER_MM = 5;
const REF_SIZE_MM = 1.1;

function el(tag, attrs = {}, parent = null) {
  const n = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  if (parent) parent.appendChild(n);
  return n;
}

function lighten(hex) {
  const n = parseInt(hex.slice(1), 16);
  const f = (c) => Math.round(c + (255 - c) * 0.45);
  return `rgb(${f(n >> 16)},${f((n >> 8) & 255)},${f(n & 255)})`;
}

export function layerColor(name, index, count) {
  if (name === "F.Cu") return "#c83434";
  if (name === "B.Cu") return "#4d7fc4";
  return INNER_COLORS[(index - 1) % INNER_COLORS.length];
}

export class Viewer extends EventTarget {
  constructor(container) {
    super();
    this.container = container;
    this.board = null;
    this.view = { cx: 0, cy: 0, s: 1 }; // display-space centre (mm) and px per mm
    this.flipped = false;
    this.visible = { pads: true, vias: true, footprints: true, references: true, overlays: true };
    this.layerVisible = {};
    this.selectedNet = null;
    this.picker = null;
    this.tool = null;               // a tool on the board (resistance.js): takes the clicks before the picker
    this.overlays = new Map();

    this.svg = el("svg", { xmlns: NS, preserveAspectRatio: "xMidYMid meet" });
    container.appendChild(this.svg);
    this.root = el("g", {}, this.svg);
    this.tooltip = document.createElement("div");
    this.tooltip.className = "tooltip";
    container.appendChild(this.tooltip);
    this._bindEvents();
    new ResizeObserver(() => this._applyView()).observe(container);
  }

  // ---- board ----
  setBoard(board, { keepView = false } = {}) {
    const prev = { view: { ...this.view }, flipped: this.flipped };
    this.board = board;
    this.netName = new Map(board.nets.map((n) => [n.code, n.name]));
    this.layerNames = board.layers.map((l) => l.name);
    this.layerColors = Object.fromEntries(
      board.layers.map((l, i) => [l.name, layerColor(l.name, i, board.layers.length)]));
    for (const l of this.layerNames) if (!(l in this.layerVisible)) this.layerVisible[l] = true;
    this._build();
    if (keepView && prev.view.s > 0) {
      this.flipped = prev.flipped;
      this.view = prev.view;
      this._applyFlip();
      this._applyView();
    } else {
      this.flipped = false;
      this._applyFlip();
      this.fit();
    }
    buildPanel(this); // after the flip state is settled, so "View from below" shows it
    this._applyVisibility();
    if (this.selectedNet !== null) this._renderHighlight();
    this.dispatchEvent(new CustomEvent("board")); // drawn again: the tools put their things back
  }

  _build() {
    const b = this.board;
    this.root.replaceChildren();
    const g = (cls) => el("g", { class: cls }, this.root);
    this.gOutline = g("outline-g");
    el("path", { class: "outline", d: b.outline, "fill-rule": "evenodd" }, this.gOutline);

    this.gCopper = {};
    for (const name of [...this.layerNames].reverse()) {
      const grp = g("cu");
      grp.dataset.layer = name;
      grp.setAttribute("fill", this.layerColors[name]);
      grp.setAttribute("fill-rule", "evenodd");
      for (const e of b.copper[name] || []) {
        el("path", { d: e.d, "data-net": e.net }, grp);
      }
      this.gCopper[name] = grp;
    }
    this.gHl = g("hl"); // the selected net: above the copper, below vias, pads, outlines and references
    this.gHl.style.pointerEvents = "none";

    this.gVias = g("vias");
    for (const v of b.vias) {
      const c = el("circle", { cx: v.x, cy: v.y, r: v.dia / 2, class: "via-ring" }, this.gVias);
      c.dataset.net = v.net;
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
      path.dataset.net = p.net;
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
    this.refTexts = [];
    for (const f of b.footprints) {
      if (f.d) {
        const path = el("path", { d: f.d, class: "fp-outline" + (f.side === "B" ? " back" : ""), "fill-rule": "evenodd" }, this.gFoot);
        path.dataset.side = f.side;
        this.footEls.push(path);
      }
      this.refTexts.push({ ref: f.ref, x: (f.bbox[0] + f.bbox[2]) / 2, y: (f.bbox[1] + f.bbox[3]) / 2 });
    }

    this.gOverlay = g("overlays");
    this.gOverlay.style.pointerEvents = "none";
    this.gRefs = g("refs");
    this.gRefs.style.pointerEvents = "none";
    this.refEls = this.refTexts.map(({ ref, x, y }) => {
      const t = el("text", { class: "ref-text", "font-size": REF_SIZE_MM }, this.gRefs);
      t.textContent = ref;
      t.dataset.x = x; t.dataset.y = y;
      return t;
    });
    this.gMarks = g("marks");
    this.gMarks.style.pointerEvents = "none";
    for (const [name, overlay] of this.overlays) this._mountOverlay(name, overlay);
  }

  // Bottom view draws B.Cu last (on top); top view draws F.Cu last.
  _orderLayers() {
    const order = this.flipped ? [...this.layerNames] : [...this.layerNames].reverse();
    for (const name of order) this.root.insertBefore(this.gCopper[name], this.gHl);
  }

  _applyVisibility() {
    for (const [name, grp] of Object.entries(this.gCopper)) {
      grp.style.display = this.layerVisible[name] ? "" : "none";
    }
    const anyLayer = (csv) => csv.split(",").some((l) => this.layerVisible[l]);
    this.gPads.style.display = this.visible.pads ? "" : "none";
    this.gVias.style.display = this.visible.vias ? "" : "none";
    this.gFoot.style.display = this.visible.footprints ? "" : "none";
    for (const n of this.gPads.children) n.style.display = anyLayer(n.dataset.layers) ? "" : "none";
    for (const n of this.gVias.children) n.style.display = anyLayer(n.dataset.layers) ? "" : "none";
    this.gOverlay.style.display = this.visible.overlays ? "" : "none";
    for (const n of this.gOverlay.children) this._applyOverlayLayer(n);
    this._updateRefs();
    if (this.selectedNet !== null) this._renderHighlight();
  }

  // an overlay of one copper layer hides with that layer; the others stay
  _applyOverlayLayer(g) {
    const layer = g.dataset.layer;
    g.style.display = this.layerNames.includes(layer) && !this.layerVisible[layer] ? "none" : "";
  }

  // pads and footprint outlines found only on the side facing away are faded and drawn below the others
  _applySide() {
    const side = this.flipped ? "F" : "B";
    for (const n of this.footEls) n.classList.toggle("far", n.dataset.side === side);
    const far = this.padEls.filter((n, i) => n.classList.toggle("far", !this.padDrilled[i] && n.dataset.layers === `${side}.Cu`));
    this.gPads.prepend(...far); // far pads have no drill, so no hole has to move with them
  }

  _updateRefs() {
    const show = this.visible.references && this.view.s >= REF_MIN_PX_PER_MM;
    const sx = this.flipped ? -1 : 1;
    for (const t of this.refEls) {
      t.style.display = show ? "" : "none";
      if (show) t.setAttribute("transform", `translate(${t.dataset.x} ${t.dataset.y}) scale(${sx} 1)`);
    }
  }

  // ---- view ----
  _size() {
    const r = this.container.getBoundingClientRect();
    return { w: Math.max(r.width, 1), h: Math.max(r.height, 1) };
  }

  _bounds() {
    const [x0, y0, x1, y1] = this.board.bbox;
    return { x0, y0, x1, y1, w: x1 - x0, h: y1 - y0 };
  }

  fit() {
    if (!this.board) return;
    const { w, h } = this._size();
    const b = this._bounds();
    const s = Math.min(w / b.w, h / b.h) * 0.92;
    this.view = { cx: (b.x0 + b.x1) / 2, cy: (b.y0 + b.y1) / 2, s };
    this._applyView();
  }

  _applyFlip() {
    const b = this._bounds();
    this.root.setAttribute("transform",
      this.flipped ? `translate(${b.x0 + b.x1} 0) scale(-1 1)` : "");
    this._orderLayers();
    this._applySide();
  }

  _applyView() {
    if (!this.board) return;
    const { w, h } = this._size();
    const { cx, cy, s } = this.view;
    this.svg.setAttribute("viewBox", `${cx - w / (2 * s)} ${cy - h / (2 * s)} ${w / s} ${h / s}`);
    this._updateRefs();
  }

  // pixel (relative to the container) -> display-space mm
  _toDisplay(px, py) {
    const { w, h } = this._size();
    const { cx, cy, s } = this.view;
    return [cx + (px - w / 2) / s, cy + (py - h / 2) / s];
  }

  _toBoard(x, y) {
    const b = this._bounds();
    return [this.flipped ? b.x0 + b.x1 - x : x, y];
  }

  zoomAt(px, py, factor) {
    const [x, y] = this._toDisplay(px, py);
    const { w, h } = this._size();
    const s = Math.min(Math.max(this.view.s * factor, 0.5), 400);
    this.view = { s, cx: x - (px - w / 2) / s, cy: y - (py - h / 2) / s };
    this._applyView();
  }

  setFlipped(flag) {
    if (flag === this.flipped || !this.board) return;
    const b = this._bounds();
    this.view.cx = b.x0 + b.x1 - this.view.cx;
    this.flipped = flag;
    this._applyFlip();
    this._applyView();
    if (this.selectedNet !== null) this._renderHighlight();
  }

  _bindEvents() {
    let drag = null;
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
        drag.x = e.clientX; drag.y = e.clientY;
        this._applyView();
        this._hideTip();
        return;
      }
      this._hover(e);
    });
    this.svg.addEventListener("pointerup", (e) => {
      if (!drag || e.button !== 0) return; // only a press of the main button that started here is a click
      const { moved, target } = drag; // pointer capture retargets pointerup to the svg
      drag = null;
      this.svg.classList.remove("dragging");
      if (!moved) this._click(e, target);
    });
    this.svg.addEventListener("pointerleave", () => this._hideTip());
    window.addEventListener("keydown", (e) => {
      if (e.key === "Escape") this.clearSelection();
    });
  }

  _padAt(e, t = e.target) {
    if (t && t.parentNode === this.gPads && t.dataset.id) return t;
    return null;
  }

  _padInfo(el_) {
    const net = Number(el_.dataset.net);
    return { id: el_.dataset.id, net, netName: this.netName.get(net) || STRINGS.noNet };
  }

  _hover(e) {
    const p = this._padAt(e);
    if (!p) return this._hideTip();
    const info = this._padInfo(p);
    const r = this.container.getBoundingClientRect();
    this.tooltip.textContent = `${info.id} · ${info.netName}`;
    this.tooltip.style.display = "block";
    this.tooltip.style.left = `${e.clientX - r.left + 14}px`;
    this.tooltip.style.top = `${e.clientY - r.top + 14}px`;
  }

  _hideTip() { this.tooltip.style.display = "none"; }

  // Picker: while set, clicks go to fn({kind, pad, net, netName, x, y, layer}) instead of selecting.
  setPicker(fn) {
    this.picker = fn || null;
    this.svg.classList.toggle("picking", !!(fn || this.tool));
  }

  setTool(fn) {
    this.tool = fn || null;
    this.svg.classList.toggle("picking", !!(fn || this.picker));
  }

  _clickInfo(e, t) {
    const r = this.container.getBoundingClientRect();
    const [dx, dy] = this._toDisplay(e.clientX - r.left, e.clientY - r.top);
    const [x, y] = this._toBoard(dx, dy);
    const info = { kind: "none", x: Math.round(x * 1000) / 1000, y: Math.round(y * 1000) / 1000 };
    if (t && t.parentNode === this.gPads && t.dataset.id) {
      const order = this.flipped ? [...this.layerNames].reverse() : this.layerNames;
      const layers = t.dataset.layers.split(",");
      Object.assign(info, this._padInfo(t), { kind: "pad", pad: t.dataset.id,
        layer: order.find((l) => layers.includes(l) && this.layerVisible[l]) || layers[0] });
    } else if (t && t.parentNode && t.parentNode.dataset && t.parentNode.dataset.layer && t.dataset.net) {
      const net = Number(t.dataset.net);
      Object.assign(info, { kind: "copper", net, netName: this.netName.get(net) || STRINGS.noNet,
        layer: t.parentNode.dataset.layer });
    }
    return info;
  }

  _click(e, target) {
    const take = this.tool || this.picker;
    if (take) {
      take(this._clickInfo(e, target));
      return;
    }
    const p = this._padAt(e, target);
    if (!p) return this.clearSelection(); // copper, bare board or outside it
    const info = this._padInfo(p);
    this.selectNet(info.net);
    const pad = this.board.pads.find((q) => q.id === info.id);
    this.dispatchEvent(new CustomEvent("pad-click", { detail: { pad: info.id, net: info.net, padData: pad } }));
    this.container.dispatchEvent(new CustomEvent("pad-click", { detail: { pad: info.id, net: info.net }, bubbles: true }));
  }

  // ---- selection ----
  selectNet(code) {
    this.selectedNet = code;
    this.svg.classList.add("sel-active");
    this._renderHighlight();
    this.dispatchEvent(new CustomEvent("net-select", { detail: { net: code } }));
  }

  footprintsOf(refs) {
    return this.board ? this.board.footprints.filter((f) => refs.includes(f.ref)) : [];
  }

  // outline one footprint or a list of them and frame them all; refs that are not on the board are ignored
  selectFootprint(refs) {
    const found = this.footprintsOf([].concat(refs));
    this.clearFootprint();
    if (!found.length) return;
    const pad = 1.5;
    this.fpHl = el("g", { class: "fp-hl" }, this.gMarks);
    for (const { ref, bbox: [x0, y0, x1, y1] } of found) {
      el("rect", { x: x0 - pad, y: y0 - pad, width: x1 - x0 + 2 * pad, height: y1 - y0 + 2 * pad,
        class: "fp-hl-rect", "data-ref": ref }, this.fpHl);
    }
    const edge = (i, pick) => pick(...found.map((f) => f.bbox[i]));
    const x0 = edge(0, Math.min), y0 = edge(1, Math.min), x1 = edge(2, Math.max), y1 = edge(3, Math.max);
    const { w, h } = this._size();
    const size = Math.max(x1 - x0, y1 - y0) + 2 * pad + 6;
    this.view = { cx: this.flipped ? this._bounds().x0 + this._bounds().x1 - (x0 + x1) / 2 : (x0 + x1) / 2,
      cy: (y0 + y1) / 2, s: Math.min(w, h) / size };
    this._applyView();
  }

  // show what a finding points at: its position, or else its footprints, and its net; what was shown before is cleared
  showFinding(where, mark) {
    this.clearMarks();
    this.clearSelection();
    const net = where.net && this.board.nets.find((n) => n.name === where.net);
    if (net) this.selectNet(net.code);
    if (typeof where.x === "number" && typeof where.y === "number") {
      this.zoomTo(where.x, where.y, 6);
      this.mark("finding", where.x, where.y, mark, 0.8);
    } else if (where.refs) this.selectFootprint(where.refs);
  }

  // a finding of the schematic with nothing to show on the board
  schematicOnly(where) {
    return where.sheet !== undefined && typeof where.x !== "number" && !this.footprintsOf(where.refs || []).length &&
      !(this.board && this.board.nets.some((n) => n.name === where.net));
  }

  clearFootprint() {
    if (this.fpHl) this.fpHl.remove();
    this.fpHl = null;
  }

  clearSelection() {
    this.clearFootprint();
    if (this.selectedNet === null) return;
    this.selectedNet = null;
    this.svg.classList.remove("sel-active");
    this.gHl.replaceChildren();
    for (const n of this.root.querySelectorAll(".pad-hi, .via-hi")) n.classList.remove("pad-hi", "via-hi");
    this.dispatchEvent(new CustomEvent("net-select", { detail: { net: null } }));
  }

  _renderHighlight() {
    if (!this.board) return;
    const net = String(this.selectedNet);
    this.gHl.replaceChildren();
    const order = this.flipped ? [...this.layerNames] : [...this.layerNames].reverse();
    for (const name of order) {
      if (!this.layerVisible[name]) continue;
      for (const e of this.board.copper[name] || []) {
        if (String(e.net) !== net) continue;
        el("path", { d: e.d, fill: this.layerColors[name], stroke: lighten(this.layerColors[name]), "fill-rule": "evenodd" }, this.gHl);
      }
    }
    for (const n of this.gPads.children) n.classList.toggle("pad-hi", n.dataset.net === net);
    for (const n of this.gVias.children) n.classList.toggle("via-hi", n.dataset.net === net);
  }

  // ---- overlay API (used by the results tab, later) ----
  // layer: the copper layer the overlay belongs to, if it is only one
  setOverlay(name, content, layer = null) {
    this.clearOverlay(name);
    this.overlays.set(name, { content, layer });
    if (this.board) this._mountOverlay(name, { content, layer });
  }

  _mountOverlay(name, { content, layer }) {
    const g = el("g", { "data-overlay": name }, this.gOverlay);
    if (layer) g.dataset.layer = layer;
    if (typeof content === "string") {
      g.innerHTML = content;
    } else {
      const [x0, y0, x1, y1] = content.bbox;
      el("image", { href: content.image, x: x0, y: y0, width: x1 - x0, height: y1 - y0,
        preserveAspectRatio: "none", style: "image-rendering: pixelated" }, g);
    }
    this._applyOverlayLayer(g);
  }

  clearOverlay(name) {
    this.overlays.delete(name);
    if (!this.gOverlay) return;
    for (const g of this.gOverlay.querySelectorAll(`[data-overlay="${name}"]`)) g.remove();
  }

  zoomTo(x, y, mm) {
    const { w, h } = this._size();
    const b = this._bounds();
    this.view = { cx: this.flipped ? b.x0 + b.x1 - x : x, cy: y, s: Math.min(w, h) / mm };
    this._applyView();
  }

  mark(id, x, y, severity = "warn", r = 1.5) {
    const colors = { fail: "#ff4d4d", warn: "#ffb020", info: "#4da6ff", pass: "#4dd06a",
      in: "#3fb950", out: "#f0883e" };
    const old = this.gMarks.querySelector(`[data-mark="${id}"]`);
    if (old) old.remove();
    el("circle", { class: "mark", "data-mark": id, cx: x, cy: y, r,
      stroke: colors[severity] || colors.warn }, this.gMarks);
  }

  clearMarks() {
    if (!this.gMarks) return;
    for (const m of this.gMarks.querySelectorAll("[data-mark]")) m.remove();
  }
}
