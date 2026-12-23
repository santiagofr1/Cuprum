// Run tab: an overview (missing data, Run button with live progress over SSE, check list) and one view per group of checks
// (summary, its maps, part temperatures, findings).
import { h as build } from "./form_common.js";
import { balanceTable, budgetTable, checkNote, defaultMap, groupStatus, groupSummary, powerTree, thermalTable } from "./groups.js";

// children that are null/undefined/false are skipped (form_common.h would print "null")
const h = (tag, attrs = {}, ...kids) => build(tag, attrs, ...kids.flat().filter((x) => x !== null && x !== undefined && x !== false));

const STRINGS = {
  missingTitle: "Data still missing",
  allSet: "All the data the checks need is declared.",
  goTo: (name) => `Go to ${name}`,
  run: "Run",
  running: "Running…",
  cancel: "Cancel",
  cancelling: "Cancelling…",
  cancelled: "Run cancelled",
  latest: (t) => `Latest result: ${t}`,
  none: "No results yet. Press Run.",
  overview: "Overview",
  views: "Result views",
  findings: "Findings",
  noFindings: "No findings.",
  maps: "Maps",
  noMap: "No map",
  opacity: "Opacity",
  openReport: "Open report",
  saveReport: "Save report",
  newTag: "new",
  schematicOnly: "schematic only",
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
  watch: "Run on save",
  watchHint: "Run again when the board or a schematic sheet is saved",
  watchMode: "Run on save mode",
  quick: "Quick",
  full: "Full",
  watchError: "Could not set run on save",
  show: "Show in KiCad",
  shown: (n) => `Selected ${n} ${n === 1 ? "object" : "objects"} in KiCad`,
  kicadError: "KiCad",
  mark: "Mark in KiCad",
  markHint: "Put the errors and warnings in KiCad's DRC markers",
  unmark: "Clear marks",
  marked: (d) => [`${d.added} markers in KiCad's DRC dialog (reopen it if it was open)`, d.without_place ? `${d.without_place} without a place` : "",
    d.left_out ? `${d.left_out} more left out` : ""].filter(Boolean).join(", "),
  unmarked: "Markers removed (reopen KiCad's DRC dialog if it was open)",
  loc: (f) => [f.layer, f.net].filter(Boolean).join(" · "),
};
const STATUS = ["fail", "warn", "pass", "info", "skipped", "notrun"];
const SEV_ORDER = { error: 0, warning: 1, info: 2 };
const SEV_MARK = { error: "fail", warning: "warn", info: "info" };

// state survives tab switches
const OVERVIEW = "overview";
const POLL_MS = 1000;                                          // how often a watched project is asked for new runs
const watchOff = () => ({ enabled: false, mode: "quick", run_id: null, board: null });
const S = { plan: null, results: null, running: false, runId: null, cancelling: false, rows: new Map(), order: [], message: "", view: OVERVIEW,
  overlay: null, opacity: 0.8,                                  // overlay: the map chosen in this view; null = its default
  open: new Set(), pending: [], saving: Promise.resolve(),      // pending: selection changes not yet confirmed by the server
  kicad: false,                                                 // the board is open in a KiCad: findings can be shown there
  watch: watchOff() };                                          // run_id: the last run seen; board: the one on screen

// does the finding name anything on the board
const hasPlace = (f) => {
  const w = f.where || {}, d = f.data || {};
  return !!((w.refs || []).length || w.net || (d.components || []).length || (d.nets || []).length || typeof w.x === "number");
};

export class Results {
  constructor({ viewer, form, goTab, onBoardChanged }) {
    this.viewer = viewer;
    this.form = form;
    this.goTab = goTab;
    this.onBoardChanged = onBoardChanged;
    this.timer = null;
    this.body = null;                                 // the tab body while the Run tab is shown
    this.seq = 0;
  }

  // another tab takes the panel: its map goes with the view
  leave() {
    this.body = null;
    this.seq++;
    this.viewer.clearOverlay("results");
  }

  // forget the previous project's results
  reset() {
    Object.assign(S, { plan: null, results: null, running: false, runId: null, cancelling: false, rows: new Map(), order: [], message: "", view: OVERVIEW,
      overlay: null, open: new Set(), pending: [], kicad: false, watch: watchOff() });
    this._poll(false);                                // the server stopped watching when the project changed
    this.viewer.clearOverlay("results");
  }

  async init() {
    try {
      const r = await fetch("/api/results/latest");
      if (r.ok) S.results = await r.json();
    } catch (e) { /* no stored result */ }
    const status = await this._watchStatus();         // the page may be opened again while the watch is on
    if (status && status.enabled) {
      S.watch = { ...status };
      this._poll(true);
      if (status.running && !S.running && !status.what_if) this._follow(status.run_id);
    }
    this._rerender();
  }

  // ---- run on save ----
  async _watchStatus(body) {
    const r = await fetch("/api/watch", body ? { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
    const data = await r.json();
    if (r.ok) return data;
    if (body) throw new Error(data.error || r.statusText);
    return null;
  }

  async setWatch(enabled, mode) {
    try {
      const status = await this._watchStatus({ enabled, mode });
      S.watch = { ...status, board: null };             // the first watched run reads the board again
      S.message = "";
      this._poll(status.enabled);
    } catch (e) {
      S.message = `${STRINGS.watchError}: ${e.message}`;
    }
    this._rerender();
  }

  _poll(on) {
    clearTimeout(this.timer);
    this.timer = null;
    if (!on) return;
    const tick = async () => {
      let status = null;
      try {
        status = await this._watchStatus();
      } catch (e) { /* the server is away: ask again */ }
      if (timer !== this.timer) return;                 // switched off or restarted meanwhile
      if (status) await this._seen(status);
      if (timer !== this.timer) return;
      if (S.watch.enabled) this.timer = timer = setTimeout(tick, POLL_MS);
    };
    let timer = this.timer = setTimeout(tick, POLL_MS);
  }

  async _seen(status) {
    if (!status.enabled) {                              // switched off from elsewhere
      S.watch = watchOff();
      return this._rerender();
    }
    if (status.error && status.error !== S.watch.error && !S.running) {
      S.message = `${STRINGS.error}: ${status.error}`;
      if (this.msg) this.msg.textContent = S.message;
    }
    S.watch.error = status.error;
    if (!S.running && status.run_id && status.run_id !== S.watch.run_id && !status.what_if) this._follow(status.run_id);
  }

  // the board was read again for a run: show it, then the results over it
  async _boardAfterRun() {
    if (!S.watch.enabled) return;
    const status = await this._watchStatus().catch(() => null);
    if (!status || !status.board || status.board === S.watch.board) return;
    S.watch.board = status.board;
    await this.onBoardChanged();
  }

  _rerender() {
    if (this.body) this.render(this.body);
  }

  async render(body) {
    this.body = body;
    const seq = ++this.seq;
    body.replaceChildren();
    if (!S.running) {
      try {
        const r = await fetch("/api/checks");
        if (r.ok) S.plan = await r.json();
      } catch (e) { /* keep the previous plan */ }
      if (seq !== this.seq) return;                   // another tab or a newer render meanwhile
    }
    this._paint();
    this._kicadStatus(seq);
  }

  // asked at each visit, without holding up the view; without a KiCad the page is as it always was
  async _kicadStatus(seq) {
    let available = false;
    try {
      const r = await fetch("/api/kicad");
      if (r.ok) available = (await r.json()).available;
    } catch (e) { /* the server is away */ }
    if (available === S.kicad) return;
    S.kicad = available;
    if (seq === this.seq && this.body) this._paint();
  }

  async _kicad(url, options, done) {
    try {
      const r = await fetch(url, options);
      const data = await r.json();
      if (!r.ok) throw new Error(data.error || r.statusText);
      S.message = done(data);
    } catch (e) {
      S.message = `${STRINGS.kicadError}: ${e.message}`;
    }
    if (this.msg) this.msg.textContent = S.message;
  }

  showInKiCad(f) {
    return this._kicad("/api/kicad/show", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id: f.id, run: S.results.id }) }, (d) => STRINGS.shown(d.selected));
  }

  _kicadBar() {
    return h("span", { class: "btns" },
      h("button", { type: "button", id: "kicad-mark", title: STRINGS.markHint, onclick: () => this._kicad("/api/kicad/markers",
        { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ run: S.results.id }) }, STRINGS.marked) },
      STRINGS.mark),
      h("button", { type: "button", id: "kicad-unmark", onclick: () => this._kicad("/api/kicad/markers", { method: "DELETE" },
        () => STRINGS.unmarked) }, STRINGS.unmark));
  }

  _paint() {
    this.viewer.clearOverlay("results");              // the view brings its own map, if it has one
    const view = this._view();
    this.body.replaceChildren(this._nav(), ...(view === OVERVIEW ? this._overview() : this._group(view)).filter(Boolean));
  }

  // ---- views ----
  _groups() {
    return [...new Set(this._list().map((c) => c.group))];
  }

  // the view on screen; a run is followed in the overview
  _view() {
    return !S.running && this._groups().includes(S.view) ? S.view : OVERVIEW;
  }

  show(view) {
    if (view !== S.view) S.overlay = null;
    S.view = view;
    if (!this.body) return;
    this._paint();
    this.body.scrollTop = 0;
  }

  // the checks of the plan, so unticked and never run ones count too
  _list() {
    return S.plan || (S.running ? S.order.map((id) => S.rows.get(id)) : (S.results && S.results.checks) || []);
  }

  // each of them with its state in the run in progress or in the latest results; without a status when it has none
  _state(group) {
    const state = S.running ? S.rows : new Map(((S.results && S.results.checks) || []).map((c) => [c.id, c]));
    return this._list().filter((c) => !group || c.group === group)
      .map((c) => state.get(c.id) || { id: c.id, group: c.group, title: c.title, findings: [], overlays: [] });
  }

  _nav() {
    const view = this._view();
    const button = (id, label, rows) => {
      const status = groupStatus(rows);
      return h("button", { type: "button", "data-view": id, "data-status": status, "aria-pressed": String(id === view),
        disabled: S.running && id !== OVERVIEW, onclick: () => this.show(id) }, h("span", { class: `dot st-${status}` }), label);
    };
    return h("nav", { id: "view-nav", "aria-label": STRINGS.views }, button(OVERVIEW, STRINGS.overview, this._state()),
      this._groups().map((g) => button(g, g, this._state(g))));
  }

  _overview() {
    return [this._missing(), this._runBar(), h("div", { id: "check-rows" }, this._rows())];
  }

  _group(group) {
    const rows = this._state(group);
    const head = h("div", { id: "group-view", "data-group": group }, h("p", { id: "group-summary", class: "group-sum" }, groupSummary(group, rows)),
      rows.map((c) => h("div", { class: "group-check", "data-check": c.id, "data-status": c.status || "notrun" },
        h("span", { class: `dot st-${c.status || "notrun"}` }), h("div", { class: "check-main" }, h("div", { class: "check-title" }, c.title),
          h("div", { class: "check-sum muted small" }, checkNote(c))))));
    const parts = group === "Thermal" ? thermalTable(rows, (ref) => this.focusPart(ref)) : null;
    const balance = group === "Thermal" ? balanceTable(rows) : null;
    const tree = group === "Current" ? powerTree(rows) : null;
    const budget = group === "Voltage" ? budgetTable(rows) : null;
    return [this._runBar(), head, this._mapsBox(group, rows), parts, balance, tree, budget, h("div", { id: "findings" }, this._findings(rows))];
  }

  focusPart(ref) {
    this.viewer.clearMarks();
    this.viewer.clearSelection();
    this.viewer.selectFootprint(ref);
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
  // in a group view only the button, its message and the report: the selection and the counts are the overview's
  _runBar() {
    const overview = this._view() === OVERVIEW;
    const nothing = this._selectable().length > 0 && !this._selected().size;
    this.btn = h("button", { type: "button", id: "run-btn", class: "primary", disabled: S.running || nothing, onclick: () => this.start() },
      S.running ? STRINGS.running : STRINGS.run);
    const cancel = S.running ? h("button", { type: "button", id: "cancel-btn", disabled: S.cancelling || !S.runId, onclick: () => this.cancel() },
      S.cancelling ? STRINGS.cancelling : STRINGS.cancel) : null;
    this.msg = h("span", { class: "muted", id: "run-msg" }, S.message);
    const stamp = S.results ? STRINGS.latest(S.results.started.replace("T", " ")) : STRINGS.none;
    const report = S.results && !S.running ? h("span", { class: "btns" },
      h("button", { type: "button", id: "report-open", onclick: () => window.open("/api/report", "_blank") }, STRINGS.openReport),
      h("button", { type: "button", id: "report-save", onclick: () => this.saveReport() }, STRINGS.saveReport)) : null;
    return h("div", { class: "run-bar", id: "run-bar" }, this.btn, cancel, this.msg, report,
      overview && S.kicad && S.results && !S.running ? this._kicadBar() : null, overview ? this._watchBar() : null,
      overview ? this._selectBar() : null,
      h("div", { class: "muted small" }, S.running ? "" : stamp), overview && S.results && !S.running ? this._counts() : null);
  }

  _watchBar() {
    const box = h("input", { type: "checkbox", id: "watch-box", checked: S.watch.enabled,
      onchange: (e) => this.setWatch(e.target.checked, S.watch.mode) });
    const mode = h("select", { id: "watch-mode", "aria-label": STRINGS.watchMode,
      onchange: (e) => { S.watch.mode = e.target.value; if (S.watch.enabled) this.setWatch(true, S.watch.mode); } },
      ["quick", "full"].map((m) => h("option", { value: m }, STRINGS[m])));
    mode.value = S.watch.mode;
    return h("div", { class: "watch-bar" }, h("label", { class: "inline", title: STRINGS.watchHint }, box, STRINGS.watch), mode);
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
      const data = await r.json();
      if (!r.ok) throw new Error(data.error || r.statusText);
      this.form.noteRevision(data);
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

  async cancel() {
    S.cancelling = true;
    this._refresh();
    try {
      const r = await fetch(`/api/run/${S.runId}/cancel`, { method: "POST" });
      if (!r.ok && r.status !== 409) throw new Error((await r.json()).error || r.statusText);   // 409: it finished on its own
    } catch (e) {
      S.cancelling = false;
      S.message = `${STRINGS.error}: ${e.message}`;
      this._refresh();
    }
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
    S.cancelling = false;
    S.runId = null;                                   // known when the server answers; Cancel waits for it
    this._rerender();
    let id;
    try {
      const r = await fetch("/api/run", { method: "POST" });
      const data = await r.json();
      if (!r.ok) throw new Error(data.error || r.statusText);
      id = data.id;
      S.runId = id;
      S.watch.run_id = id;
      this._refresh();
    } catch (e) {
      S.running = false;
      S.message = `${STRINGS.error}: ${e.message}`;
      return this._rerender();
    }
    this._listen(id);
  }

  // a run the page did not start (run on save)
  _follow(id) {
    Object.assign(S, { running: true, rows: new Map(), order: [], message: "", cancelling: false, runId: id });
    S.watch.run_id = id;
    this._rerender();
    this._listen(id);
  }

  // the events of a run until it ends; they are replayed from the first one, so none is lost
  _listen(id) {
    const es = new EventSource(`/api/run/${id}/events`);
    es.addEventListener("progress", (e) => this._progress(JSON.parse(e.data)));
    es.addEventListener("check", (e) => this._check(JSON.parse(e.data)));
    es.addEventListener("done", async (e) => {
      es.close();
      const done = JSON.parse(e.data);
      try {
        const r = done.cancelled || done.error ? null : await fetch("/api/results/latest");   // such a run wrote nothing: keep the previous results
        if (r && r.ok) S.results = await r.json();
      } catch (err) { /* keep the previous result */ }
      if (S.runId !== id) return;                       // another project was opened meanwhile
      await this._boardAfterRun();
      S.running = false;
      S.cancelling = false;
      S.message = done.cancelled ? STRINGS.cancelled : done.error ? `${STRINGS.error}: ${done.error}` : "";
      S.overlay = null;
      this._rerender();
    });
    es.onerror = () => { if (es.readyState === 2 && S.running) { S.running = false; S.message = STRINGS.error; this._rerender(); } };
  }

  _progress(d) {
    if (d.checks) {
      for (const c of d.checks) { S.rows.set(c.id, { ...c, status: "queued" }); S.order.push(c.id); }
    } else if (d.state === "running" && S.rows.has(d.check) && S.rows.get(d.check).status !== "running") {
      S.rows.get(d.check).status = "running";
    } else {                                          // only text: replacing the buttons would lose a click in progress
      if (d.message) S.message = d.message;
      if (this.msg) this.msg.textContent = S.message;
      return;
    }
    if (d.message) S.message = d.message;
    this._refresh();
  }

  _check(d) {
    S.rows.set(d.id, { ...S.rows.get(d.id), ...d });
    this._refresh();
  }

  _refresh() {
    if (!this.body || !this.body.querySelector("#run-bar")) return;
    const focus = document.activeElement && document.activeElement.dataset.box;
    this.body.querySelector("#view-nav").replaceWith(this._nav());
    this.body.querySelector("#run-bar").replaceWith(this._runBar());
    this.body.querySelector("#check-rows")?.replaceChildren(...this._rows());
    if (focus) this.body.querySelector(`[data-box="${focus}"]`)?.focus();
  }

  // one row per check of the plan (so unticked ones stay in the list), with the status of the run or of the latest results
  _rows() {
    const state = S.running ? S.rows : new Map(((S.results && S.results.checks) || []).map((c) => [c.id, c]));
    const list = this._list();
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
  // of one group, grouped by check: the checks that failed first, in each one the errors first
  _findings(rows) {
    if (!S.results) return [];
    const out = [h("h3", {}, STRINGS.findings)];
    const rank = (c) => (STATUS.indexOf(c.status) + 1) || STATUS.length + 1;
    for (const c of [...rows].sort((a, b) => rank(a) - rank(b))) {
      const extras = this._extras(c);
      if (!c.findings.length && !extras.length) continue;
      const fs = [...c.findings].sort((a, b) => SEV_ORDER[a.severity] - SEV_ORDER[b.severity]);
      const shown = S.open.has(c.id) ? fs : fs.slice(0, 12);
      out.push(h("div", { class: "fgroup" }, h("div", { class: "fgroup-title" }, `${c.group} · ${c.title}`,
        h("span", { class: `badge st-${c.status}` }, c.status)), shown.map((f) => this._finding(f)), extras,
        fs.length > shown.length ? h("button", { type: "button", class: "link", onclick: () => { S.open.add(c.id); this._rerender(); } },
          `Show all ${fs.length}`) : null));
    }
    if (out.length === 1) out.push(h("p", { class: "muted" }, STRINGS.noFindings));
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
    if (this.viewer.schematicOnly(w)) tags.unshift(h("span", { class: "tag sch-only" }, STRINGS.schematicOnly));
    const row = h("div", { class: `finding sev-${f.severity}`, title: f.id ? `id ${f.id}` : "" }, h("span", { class: "dot" }),
      h("div", { class: "fbody" }, h("div", {}, f.new ? h("span", { class: "newtag" }, STRINGS.newTag) : null, f.message), w.layer || w.net ? h("div", { class: "muted small" }, STRINGS.loc(w)) : null,
        h("div", { class: "tags" }, tags), S.kicad && f.id && hasPlace(f) ? h("button", { type: "button", class: "link kicad-show",
          onclick: (e) => { e.stopPropagation(); this.focusFinding(f); this.showInKiCad(f); } }, STRINGS.show) : null));
    row.addEventListener("click", () => this.focusFinding(f));
    return row;
  }

  focusFinding(f) {
    this.viewer.showFinding(f.where || {}, SEV_MARK[f.severity] || "warn");
  }

  // ---- maps ----
  // the maps of one group, with the chosen one (or the group's default) on the board
  _mapsBox(group, rows) {
    const list = rows.flatMap((c) => (c.overlays || []).map((o) => ({ ...o, check: c.title })));
    if (!list.length) return null;
    const chosen = S.overlay === "" || list.some((o) => o.id === S.overlay) ? S.overlay : defaultMap(group, list).id;
    const sel = h("select", { id: "map-select", class: "wide" }, h("option", { value: "" }, STRINGS.noMap),
      list.map((o) => h("option", { value: o.id, selected: o.id === chosen },
        [o.check + (o.id.startsWith("selfheat") ? " (copper self-heating)" : ""), o.case, o.layer].filter(Boolean).join(" · "))));
    const bar = h("div", { id: "colorbar" });
    const slider = h("input", { type: "range", id: "map-opacity", min: 10, max: 100, value: Math.round(S.opacity * 100) });
    const apply = (id) => {
      const o = list.find((x) => x.id === id);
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
    sel.addEventListener("change", () => { S.overlay = sel.value; apply(sel.value); });
    slider.addEventListener("input", () => {
      S.opacity = slider.value / 100;
      this.viewer.gOverlay.style.opacity = S.opacity;
    });
    apply(chosen);
    return h("div", { class: "panel-box", id: "maps" }, h("h3", {}, STRINGS.maps), sel, bar,
      h("label", { class: "inline" }, STRINGS.opacity, slider));
  }
}
