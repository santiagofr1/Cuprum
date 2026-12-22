// Right-hand panel: provenance legend, tabs Environment/Nets/Currents/Parts, sticky save footer.
import { canon, h, setSource, SOURCES } from "./form_common.js";
import { renderCurrents } from "./form_currents.js";
import { renderEnv } from "./form_env.js";
import { renderNets } from "./form_nets.js";
import { renderParts } from "./form_parts.js";

const STRINGS = {
  legend: { declared: "declared", field: "schematic field", proposed: "proposed", inferred: "inferred", default: "default",
    missing: "missing" },
  save: "Save",
  confirmAll: "Confirm all visible",
  dirty: "Unsaved changes",
  clean: "All saved",
  saving: "Saving…",
  saved: (path) => `Saved to ${path}`,
  loadError: "Could not read the settings",
  saveError: "Could not save",
  conflictReload: "Reload",
  errors: (n) => `${n} ${n === 1 ? "error" : "errors"}`,
};
const RENDERERS = [renderEnv, renderNets, renderCurrents, renderParts];

function clone(o) { return JSON.parse(JSON.stringify(o)); }

// the `proposed` marks of a table, for the values it still has
function keepMarks(out, src) {
  const marks = (src?.proposed || []).filter((k) => k in out);
  if (marks.length) out.proposed = marks;
  return out;
}

// Draft -> what the server stores: no empty tables, no zero fault current.
export function normalize(d) {
  const out = { environment: {}, corners: {}, nets: {}, currents: [], parts: {}, heatsinks: {} };
  for (const [k, v] of Object.entries(d.environment || {})) {
    if (v === undefined || v === null || k === "proposed") continue;
    if (k === "copper_um") {
      const cu = Object.fromEntries(Object.entries(v).filter(([, x]) => x !== undefined && x !== null));
      if (Object.keys(cu).length) out.environment[k] = cu;
    } else out.environment[k] = v;
  }
  keepMarks(out.environment, d.environment);
  for (const [k, v] of Object.entries(d.corners || {})) if (k !== "proposed" && v !== undefined && v !== null) out.corners[k] = v;
  keepMarks(out.corners, d.corners);
  for (const key of ["nets", "parts", "heatsinks"]) {
    for (const [name, s] of Object.entries(d[key] || {})) {
      const f = Object.fromEntries(Object.entries(s).filter(([k, v]) => k !== "proposed" && v !== undefined && v !== null));
      if (Object.keys(f).length) out[key][name] = keepMarks(f, s);
    }
  }
  for (const c of d.currents || []) {
    const o = { name: c.name, net: c.net, injections: c.injections.map((i) => ({ ...i })) };
    if (c.fault_amps || c.proposed?.includes("fault_amps")) o.fault_amps = c.fault_amps || 0;
    if (c.scenario && c.scenario !== "main") o.scenario = c.scenario;
    out.currents.push(keepMarks(o, c));
  }
  return out;
}

export class Form {
  constructor({ viewer, side, body }) {
    this.viewer = viewer;
    this.body = body;
    this.config = null;
    this.draft = normalize({});
    this.errors = [];
    this.confirmers = [];
    this.tab = -1;
    this._pads = null;
    side.insertBefore(h("div", { id: "legend" }, SOURCES.map((s) =>
      h("span", { class: "leg" }, h("span", { class: `swatch-ring src-${s}` }), STRINGS.legend[s]))), body);
    this.dirtyEl = h("span", { id: "dirty" });
    this.statusEl = h("div", { id: "form-status" });
    this.saveBtn = h("button", { type: "button", id: "save", class: "primary", onclick: () => this.save() }, STRINGS.save);
    this.confirmBtn = h("button", { type: "button", id: "confirm-all", onclick: () => this.confirmVisible() }, STRINGS.confirmAll);
    this.footer = h("div", { id: "form-footer" }, this.statusEl,
      h("div", { class: "foot-row" }, this.dirtyEl, h("span", { class: "spacer" }), this.confirmBtn, this.saveBtn));
    side.append(this.footer);
    window.addEventListener("keydown", (e) => { if (e.key === "Escape" && this.onEscape) this.onEscape(); });
  }

  // forget everything of the previous project
  reset() {
    if (this.onLeave) { this.onLeave(); this.onLeave = null; }
    this.viewer.setPicker(null);
    this.viewer.clearMarks();
    this.config = null;
    this.draft = normalize({});
    this.errors = [];
    this.cur = null;
    this.tab = -1;
    this._pads = null;
    this.body.replaceChildren();
  }

  // the selection save changed the toml: follow it only when nothing else changed the file before (else the form would hide it)
  noteRevision({ previous_revision, revision }) {
    if (this.config && previous_revision === this.config.toml_revision) this.config.toml_revision = revision;
  }

  async load() {
    try {
      const r = await fetch("/api/config");
      const data = await r.json();
      if (!r.ok) throw new Error(data.error || r.statusText);
      this.adopt(data);
    } catch (e) {
      this.body.replaceChildren(h("p", { class: "msg err" }, `${STRINGS.loadError}: ${e.message}`));
      return false;
    }
    this.render(this.tab < 0 ? 0 : this.tab);
    return true;
  }

  adopt(config) {
    this.config = config;
    this.draft = normalize(clone(config.declared));
    this.errors = [];
    this.touch();
  }

  // ---- draft access: paths are arrays of keys / indices ----
  getDeclared(path) {
    let o = this.draft;
    for (const k of path) {
      if (o === undefined || o === null) return undefined;
      o = o[k];
    }
    return o;
  }

  // ---- proposed values: `proposed` of their table names the keys ----
  markAt(path) {
    if (path[0] === "environment" && path[1] === "copper_um") return { table: ["environment"], key: "copper_um" };
    return { table: path.slice(0, -1), key: path[path.length - 1] };
  }

  markOf(path) {
    const { table, key } = this.markAt(path);
    return [...table, key].join("|");
  }

  isProposed(path) {
    const { table, key } = this.markAt(path);
    return !!this.getDeclared([...table, "proposed"])?.includes(key);
  }

  // confirmed, or changed: no longer proposed
  unmark(path) {
    if (!this.isProposed(path)) return;
    const { table, key } = this.markAt(path);
    const t = this.getDeclared(table);
    t.proposed = t.proposed.filter((k) => k !== key);
    if (!t.proposed.length) delete t.proposed;
    for (const w of this.body.querySelectorAll("[data-mark]")) {
      if (w.dataset.mark === this.markOf(path)) setSource(w, "declared", "confirmed");
    }
    this.touch();
  }

  setDeclared(path, value) {
    this.unmark(path);
    let o = this.draft;
    path.slice(0, -1).forEach((k, i) => {
      if (o[k] === undefined) o[k] = typeof path[i + 1] === "number" ? [] : {};
      o = o[k];
    });
    o[path[path.length - 1]] = value;
    this.touch();
  }

  unsetDeclared(path) {
    this.unmark(path);
    const parent = this.getDeclared(path.slice(0, -1));
    if (parent) delete parent[path[path.length - 1]];
    this.touch();
  }

  get isDirty() { return canon(normalize(this.draft)) !== canon(normalize(this.config.declared)); }

  touch() {
    if (!this.config) return;
    const d = this.isDirty;
    this.dirtyEl.textContent = d ? STRINGS.dirty : STRINGS.clean;
    this.dirtyEl.className = d ? "dirty" : "clean";
    this.saveBtn.disabled = !d;
  }

  onConfirm(fn) { this.confirmers.push(fn); }
  resetConfirm() { this.confirmers = []; }

  confirmVisible() {
    for (const fn of this.confirmers) fn();
    this.touch();
    this.render(this.tab);
  }

  // ---- tabs ----
  render(i) {
    if (this.onLeave) { this.onLeave(); this.onLeave = null; }
    this.onEscape = null;
    this.tab = i;
    this.resetConfirm();
    this.body.replaceChildren();
    const fn = RENDERERS[i];
    this.footer.style.display = fn ? "" : "none";
    if (fn && this.config) fn(this, this.body);
    this.showErrors();
  }

  // ---- save ----
  async save() {
    this.statusEl.textContent = STRINGS.saving;
    this.statusEl.className = "";
    try {
      const r = await fetch("/api/config", { method: "PUT", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...normalize(this.draft), base_revision: this.config.toml_revision }) });
      const data = await r.json();
      if (r.status === 409 && data.conflict) {
        this.errors = [];
        this.statusEl.className = "err";
        this.statusEl.replaceChildren(h("div", { id: "conflict-msg" }, data.error),
          h("button", { type: "button", id: "conflict-reload", onclick: () => this.load() }, STRINGS.conflictReload));
        return;
      }
      if (r.status === 400) {
        this.errors = data.errors || [];
      } else if (!r.ok) {
        throw new Error(data.error || r.statusText);
      } else {
        this.adopt(data);
        if (this.cur) this.cur.proposed.clear();            // what was saved is confirmed
        this.render(this.tab);
        this.statusEl.textContent = STRINGS.saved(data.toml_path);
        this.statusEl.className = "ok";
        return;
      }
    } catch (e) {
      this.errors = [{ path: "", message: `${STRINGS.saveError}: ${e.message}` }];
    }
    this.showErrors();
  }

  showErrors() {
    for (const n of this.body.querySelectorAll(".field-err")) n.remove();
    for (const n of this.body.querySelectorAll(".has-err")) n.classList.remove("has-err");
    for (const err of this.errors) {
      const node = [...this.body.querySelectorAll("[data-path]")].find((n) => n.dataset.path === err.path);
      if (!node) continue;
      node.classList.add("has-err");
      const closed = node.closest("tr[hidden]");               // a detail row that holds the field opens
      if (closed) closed.hidden = false;
      const msg = h("div", { class: "field-err" }, err.message);
      (node.tagName === "TR" ? node.lastElementChild : node).after(msg);
    }
    if (this.errors.length) {
      this.statusEl.className = "err";
      this.statusEl.replaceChildren(h("strong", {}, STRINGS.errors(this.errors.length)),
        h("ul", {}, this.errors.map((e) => h("li", {}, e.path ? `${e.path}: ${e.message}` : e.message))));
    } else if (this.statusEl.className === "err") {
      this.statusEl.replaceChildren();
      this.statusEl.className = "";
    }
  }

  // ---- helpers for the tabs ----
  selectNetByName(name) {
    const n = this.viewer.board && this.viewer.board.nets.find((x) => x.name === name);
    if (n) this.viewer.selectNet(n.code);
  }

  padById(id) {
    if (!this._pads || this._padsBoard !== this.viewer.board) {
      this._padsBoard = this.viewer.board;
      this._pads = new Map(this.viewer.board.pads.map((p) => [p.id, p]));
    }
    return this._pads.get(id);
  }
}
