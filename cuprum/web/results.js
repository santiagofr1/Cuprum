// Run tab: missing data, Run button with live progress (SSE), findings grouped by check, result maps.
import { h as build } from "./form_common.js";

// children that are null/undefined/false are skipped (form_common.h would print "null")
const h = (tag, attrs = {}, ...kids) => build(tag, attrs, ...kids.flat().filter((x) => x !== null && x !== undefined && x !== false));

const STRINGS = {
  missingTitle: "Data still missing",
  allSet: "All the data the checks need is declared.",
  goTo: (name) => `Go to ${name}`,
  run: "Run",
  running: "Running…",
  latest: (t) => `Latest result: ${t}`,
  none: "No results yet. Press Run.",
  findings: "Findings",
  noFindings: "No findings.",
  maps: "Maps",
  noMap: "No map",
  opacity: "Opacity",
  openReport: "Open report",
  saveReport: "Save report",
  newTag: "new",
  fixed: (n) => `Fixed since last run (${n})`,
  counts: { pass: "pass", warn: "warn", fail: "fail", info: "info", skipped: "skipped", notrun: "not run" },
  error: "Could not run",
  selectAll: "All",
  selectNone: "None",
  picked: (n, m) => `${n} of ${m} checks`,
  about: (t, partial) => `, about ${t} s${partial ? " (some unknown)" : ""}`,
  timeUnknown: ", time unknown",
  estimate: (t) => `~${t} s`,
  took: (t) => `${t} s`,
  always: "Always runs",
  saveError: "Could not save the selection",
  loc: (f) => [f.layer, f.net].filter(Boolean).join(" · "),
};
const STATUS = ["fail", "warn", "pass", "info", "skipped", "notrun"];
const SEV_ORDER = { error: 0, warning: 1, info: 2 };
const SEV_MARK = { error: "fail", warning: "warn", info: "info" };

// state survives tab switches
const S = { plan: null, results: null, running: false, rows: new Map(), order: [], message: "", overlay: "", opacity: 0.8,
  open: new Set(), pending: [], saving: Promise.resolve() };    // pending: selection changes not yet confirmed by the server

export class Results {
  constructor({ viewer, form, goTab }) {
    this.viewer = viewer;
    this.form = form;
    this.goTab = goTab;
    this.body = null;
  }

  // forget the previous project's results
  reset() {
    Object.assign(S, { plan: null, results: null, running: false, rows: new Map(), order: [], message: "", overlay: "",
      open: new Set(), pending: [] });
    this.viewer.clearOverlay("results");
  }

  async init() {
    try {
      const r = await fetch("/api/results/latest");
      if (r.ok) S.results = await r.json();
    } catch (e) { /* no stored result */ }
    if (this.body) this.render(this.body);
  }

  async render(body) {
    this.body = body;
    body.replaceChildren();
    if (!S.running) {
      try {
        const r = await fetch("/api/checks");
        if (r.ok) S.plan = await r.json();
      } catch (e) { /* keep the previous plan */ }
      if (this.body !== body) return;
    }
    body.replaceChildren(this._missing(), this._runBar(), h("div", { id: "check-rows" }, this._rows()),
      this._mapsBox(), h("div", { id: "findings" }, this._findings()));
  }

  // ---- missing data ----
  _missing() {
    const seen = new Map();
    for (const c of S.plan || []) for (const m of c.missing) if (!seen.has(m.need)) seen.set(m.need, m);
    const tabs = [...document.querySelectorAll("#tabs button")].map((b) => b.textContent);
    const box = h("div", { class: "panel-box", id: "missing" }, h("h3", {}, STRINGS.missingTitle));
    if (!seen.size) box.append(h("p", { class: "muted" }, STRINGS.allSet));
    for (const m of seen.values()) {
      box.append(h("div", { class: "missing-row" }, h("span", { class: "ring src-missing" }, h("span", { class: "ro" }, m.message)),
        m.tab === null || m.tab === undefined ? null :
          h("button", { type: "button", class: "link", onclick: () => this.goTab(m.tab) }, STRINGS.goTo(tabs[m.tab]))));
    }
    return box;
  }

  // ---- run ----
  _runBar() {
    const nothing = this._selectable().length > 0 && !this._selected().size;
    this.btn = h("button", { type: "button", id: "run-btn", class: "primary", disabled: S.running || nothing, onclick: () => this.start() },
      S.running ? STRINGS.running : STRINGS.run);
    this.msg = h("span", { class: "muted", id: "run-msg" }, S.message);
    const stamp = S.results ? STRINGS.latest(S.results.started.replace("T", " ")) : STRINGS.none;
    const report = S.results && !S.running ? h("span", { class: "btns" },
      h("button", { type: "button", id: "report-open", onclick: () => window.open("/api/report", "_blank") }, STRINGS.openReport),
      h("button", { type: "button", id: "report-save", onclick: () => this.saveReport() }, STRINGS.saveReport)) : null;
    return h("div", { class: "run-bar", id: "run-bar" }, this.btn, this.msg, report, this._selectBar(),
      h("div", { class: "muted small" }, S.running ? "" : stamp), S.results && !S.running ? this._counts() : null);
  }

  // ---- selection ----
  _selectable() {
    return (S.plan || []).filter((c) => c.selectable);
  }

  // ids ticked now: the saved selection plus the changes still on their way to the server
  _selected(changes = S.pending) {
    const on = new Set(this._selectable().filter((c) => c.selected).map((c) => c.id));
    for (const p of changes) for (const id of p.ids) { if (p.on) on.add(id); else on.delete(id); }
    return on;
  }

  _selectBar() {
    const all = this._selectable();
    if (!all.length) return null;
    const on = this._selected();
    const picked = all.filter((c) => on.has(c.id));
    const known = picked.filter((c) => typeof c.last_elapsed_s === "number");
    const total = known.reduce((sum, c) => sum + c.last_elapsed_s, 0);
    const time = !picked.length ? "" : !known.length ? STRINGS.timeUnknown :
      STRINGS.about(total < 10 ? total.toFixed(1) : Math.round(total), known.length < picked.length);
    const button = (id, label, value) => h("button", { type: "button", id, disabled: S.running,
      onclick: () => this.choose(all.map((c) => c.id), value) }, label);
    return h("div", { class: "sel-bar" }, button("run-all-boxes", STRINGS.selectAll, true), button("run-no-boxes", STRINGS.selectNone, false),
      h("span", { class: "muted small", id: "run-estimate" }, STRINGS.picked(picked.length, all.length) + time));
  }

  _box(key, ids, on, label) {
    const n = ids.filter((id) => on.has(id)).length;
    const box = h("input", { type: "checkbox", "data-box": key, "aria-label": label, checked: n === ids.length, disabled: S.running,
      onchange: (e) => this.choose(ids, e.target.checked) });
    box.indeterminate = n > 0 && n < ids.length;
    return box;
  }

  // tick or untick checks; each change is saved at once, one request after the other
  choose(ids, on) {
    const change = { ids, on };
    S.pending.push(change);
    S.message = "";
    this._refresh();
    S.saving = S.saving.then(() => this._saveSelection(change));
  }

  async _saveSelection(change) {
    if (!S.pending.includes(change)) return;          // another project was opened meanwhile
    const on = this._selected([change]);
    let error = "";
    try {
      const r = await fetch("/api/run-selection", { method: "PUT", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ checks: [...on] }) });
      if (!r.ok) throw new Error((await r.json()).error || r.statusText);
    } catch (e) {
      error = `${STRINGS.saveError}: ${e.message}`;
    }
    if (!S.pending.includes(change)) return;
    S.pending.splice(S.pending.indexOf(change), 1);
    if (error) S.message = error;                     // the boxes go back to what is saved
    else for (const c of this._selectable()) c.selected = on.has(c.id);
    this._refresh();
  }

  _counts() {
    return h("div", { class: "counts", id: "counts" }, STATUS.map((s) =>
      h("span", { class: `badge st-${s}` }, `${S.results.counts[s] || 0} ${STRINGS.counts[s]}`)));
  }

  saveReport() {
    const a = h("a", { href: "/api/report?download=1", download: "" });
    document.body.append(a);
    a.click();
    a.remove();
  }

  async start() {
    if (S.pending.length) {                           // the run uses the stored selection: let the saves land first
      this.btn.disabled = true;
      await S.saving;
      if (S.running || S.message) return this._refresh();
    }
    S.running = true;
    S.rows = new Map();
    S.order = [];
    S.message = "";
    this.render(this.body);
    let id;
    try {
      const r = await fetch("/api/run", { method: "POST" });
      const data = await r.json();
      if (!r.ok) throw new Error(data.error || r.statusText);
      id = data.id;
    } catch (e) {
      S.running = false;
      S.message = `${STRINGS.error}: ${e.message}`;
      return this.render(this.body);
    }
    const es = new EventSource(`/api/run/${id}/events`);
    es.addEventListener("progress", (e) => this._progress(JSON.parse(e.data)));
    es.addEventListener("check", (e) => this._check(JSON.parse(e.data)));
    es.addEventListener("done", async () => {
      es.close();
      try {
        const r = await fetch("/api/results/latest");
        if (r.ok) S.results = await r.json();
      } catch (e) { /* keep the previous result */ }
      S.running = false;
      S.message = "";
      this.render(this.body);
    });
    es.onerror = () => { if (es.readyState === 2 && S.running) { S.running = false; S.message = STRINGS.error; this.render(this.body); } };
  }

  _progress(d) {
    if (d.checks) {
      for (const c of d.checks) { S.rows.set(c.id, { ...c, status: "queued" }); S.order.push(c.id); }
    } else if (d.state === "running" && S.rows.has(d.check)) {
      S.rows.get(d.check).status = "running";
    }
    if (d.message) S.message = d.message;
    this._refresh();
  }

  _check(d) {
    S.rows.set(d.id, { ...S.rows.get(d.id), ...d });
    this._refresh();
  }

  _refresh() {
    if (!this.body || !this.body.querySelector("#check-rows")) return;
    const focus = document.activeElement && document.activeElement.dataset.box;
    this.body.querySelector("#run-bar").replaceWith(this._runBar());
    this.body.querySelector("#check-rows").replaceChildren(...this._rows());
    if (focus) this.body.querySelector(`[data-box="${focus}"]`)?.focus();
  }

  // one row per check of the plan (so unticked ones stay in the list), with the status of the run or of the latest results
  _rows() {
    const state = S.running ? S.rows : new Map(((S.results && S.results.checks) || []).map((c) => [c.id, c]));
    const list = S.plan || (S.running ? S.order.map((id) => S.rows.get(id)) : (S.results && S.results.checks) || []);
    const on = this._selected();
    const out = [];
    let group = null;
    for (const c of list) {
      if (c.group !== group) {
        group = c.group;
        const ids = this._selectable().filter((x) => x.group === group).map((x) => x.id);
        out.push(h("h3", {}, ids.length ? h("label", { class: "group-box" }, this._box(`group:${group}`, ids, on, group), group) : group));
      }
      const row = state.get(c.id) || {};
      const status = row.status || "queued";
      const ring = status === "running" ? h("span", { class: "spin" }) : h("span", { class: `dot st-${status}` });
      const box = c.selectable ? this._box(c.id, [c.id], on, c.title) :
        c.selectable === false ? h("input", { type: "checkbox", checked: true, disabled: true, title: STRINGS.always, "aria-label": c.title }) : null;
      const time = S.running && row.elapsed_s !== undefined && status !== "notrun" ? STRINGS.took(row.elapsed_s) :
        typeof c.last_elapsed_s === "number" ? STRINGS.estimate(c.last_elapsed_s.toFixed(1)) : null;
      out.push(h("div", { class: "check-row", "data-check": c.id, "data-status": status }, box, ring,
        h("div", { class: "check-main" }, h("div", { class: "check-title" }, c.title),
          h("div", { class: "check-sum muted small" }, row.summary || "")),
        time ? h("span", { class: "muted small check-time" }, time) : null));
    }
    return out;
  }

  // ---- findings ----
  _findings() {
    if (!S.results || S.running) return [];
    const out = [h("h3", {}, STRINGS.findings)];
    let any = false;
    for (const c of S.results.checks) {
      const extras = this._extras(c);
      if (!c.findings.length && !extras.length) continue;
      any = true;
      const fs = [...c.findings].sort((a, b) => SEV_ORDER[a.severity] - SEV_ORDER[b.severity]);
      const shown = S.open.has(c.id) ? fs : fs.slice(0, 12);
      out.push(h("div", { class: "fgroup" }, h("div", { class: "fgroup-title" }, `${c.group} · ${c.title}`,
        h("span", { class: `badge st-${c.status}` }, c.status)), shown.map((f) => this._finding(f)), extras,
        fs.length > shown.length ? h("button", { type: "button", class: "link", onclick: () => { S.open.add(c.id); this.render(this.body); } },
          `Show all ${fs.length}`) : null));
    }
    if (!any) out.push(h("p", { class: "muted" }, STRINGS.noFindings));
    return out;
  }

  // collapsible extras of a check: user simulation output and the findings fixed since the last run
  _extras(c) {
    const out = [];
    for (const s of (c.data && c.data.sims) || []) {
      out.push(h("details", { class: "sim-out" }, h("summary", {}, `${s.name}: ${s.status} (exit ${s.exit})`), h("pre", {}, s.output)));
    }
    const fixed = (c.data && c.data.fixed) || [];
    if (fixed.length) {
      out.push(h("details", { class: "fixed-list" }, h("summary", {}, STRINGS.fixed(fixed.length)),
        fixed.map((f) => h("div", { class: `finding sev-${f.severity}` }, h("span", { class: "dot" }),
          h("div", { class: "fbody" }, `${f.group} · ${f.title}: ${f.message}`)))));
    }
    return out;
  }

  _finding(f) {
    const w = f.where || {};
    const tags = (f.provenance || []).map((p) => h("span", { class: `tag src-${p.source}` }, `${p.what} · ${p.source}`));
    const row = h("div", { class: `finding sev-${f.severity}` }, h("span", { class: "dot" }),
      h("div", { class: "fbody" }, h("div", {}, f.new ? h("span", { class: "newtag" }, STRINGS.newTag) : null, f.message), w.layer || w.net ? h("div", { class: "muted small" }, STRINGS.loc(w)) : null,
        h("div", { class: "tags" }, tags)));
    row.addEventListener("click", () => this.focusFinding(f));
    return row;
  }

  focusFinding(f) {
    const w = f.where || {};
    const v = this.viewer;
    v.clearMarks();
    if (typeof w.x === "number" && typeof w.y === "number") {
      v.zoomTo(w.x, w.y, 6);
      v.mark("finding", w.x, w.y, SEV_MARK[f.severity] || "warn", 0.8);
    }
    if (w.net) this.form.selectNetByName(w.net);
  }

  // ---- maps ----
  _overlays() {
    const out = [];
    for (const c of (S.results && S.results.checks) || []) for (const o of c.overlays) out.push({ ...o, check: c.title });
    return out;
  }

  _mapsBox() {
    const list = this._overlays();
    if (!list.length || S.running) return h("div", {});
    const sel = h("select", { id: "map-select", class: "wide" }, h("option", { value: "" }, STRINGS.noMap),
      list.map((o) => h("option", { value: o.id, selected: o.id === S.overlay },
        [o.check + (o.id.startsWith("selfheat") ? " (copper self-heating)" : ""), o.case, o.layer].filter(Boolean).join(" · "))));
    const bar = h("div", { id: "colorbar" });
    const slider = h("input", { type: "range", id: "map-opacity", min: 10, max: 100, value: Math.round(S.opacity * 100) });
    const apply = () => {
      const o = list.find((x) => x.id === sel.value);
      S.overlay = sel.value;
      this.viewer.clearOverlay("results");
      bar.replaceChildren();
      if (!o) return;
      if (o.kind === "svg") {
        this.viewer.setOverlay("results", o.svg, o.layer);
        this.viewer.gOverlay.style.opacity = 1;
        const [x0, y0, x1, y1] = o.bbox;
        this.viewer.zoomTo((x0 + x1) / 2, (y0 + y1) / 2, Math.max(x1 - x0, y1 - y0) * 2.5 + 4);
        return;
      }
      this.viewer.setOverlay("results", { image: `data:image/png;base64,${o.png_base64}`, bbox: o.bbox }, o.layer);
      this.viewer.gOverlay.style.opacity = S.opacity;
      const cb = o.colorbar;
      const grad = cb.stops.map(([p, c]) => `${c} ${Math.round(p * 100)}%`).join(", ");
      bar.append(h("div", { class: "cb-label muted small" }, cb.label),
        h("div", { class: "cb-grad", style: `background: linear-gradient(to right, ${grad})` }),
        h("div", { class: "cb-ends small" }, h("span", {}, `${+cb.min.toFixed(3)} ${cb.unit}`), h("span", {}, `${+cb.max.toFixed(3)} ${cb.unit}`)));
    };
    sel.addEventListener("change", apply);
    slider.addEventListener("input", () => {
      S.opacity = slider.value / 100;
      this.viewer.gOverlay.style.opacity = S.opacity;
    });
    queueMicrotask(apply);
    return h("div", { class: "panel-box", id: "maps" }, h("h3", {}, STRINGS.maps), sel, bar,
      h("label", { class: "inline" }, STRINGS.opacity, slider));
  }
}
