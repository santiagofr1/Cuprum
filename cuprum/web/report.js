// Report page (inlined into report.html by report.py, after the Viewer class and groups.js). Data comes from the JSON blocks of the page.
const STRINGS = {
  whatIf: "What-if",
  whatIfTitle: "What-if stackup: these results are not of the board as it is. Changed:",
  title: "Cuprum report",
  expandAll: "Expand all",
  collapseAll: "Collapse all",
  filterTip: "Show or hide these checks",
  ran: (n) => `Checks that ran (${n})`,
  notRun: (n) => `Not run (${n})`,
  nFindings: (n) => `${n} finding${n === 1 ? "" : "s"}`,
  showAll: (n) => `Show all ${n}`,
  nValues: (n) => `${n} value${n === 1 ? "" : "s"}`,
  inputs: "Inputs",
  inputsNote: "Every value the checks used, with where it came from and why.",
  noFindings: "No findings.",
  newTag: "new",
  schematicOnly: "schematic only",
  fixed: (n) => `Fixed since last run (${n})`,
  noMap: "No map",
  status: { notrun: "not run" },
  group: { Integrity: "Integrity", Current: "Current", Voltage: "Voltage", Thermal: "Thermal", Parts: "Parts", Switching: "Switching",
    EMC: "EMC", Assembly: "Assembly", Circuit: "Circuit", History: "History" },
  cols: { name: "Name", value: "Value", source: "Source", why: "Why" },
  sources: "Inputs by source",
};
const SEV_ORDER = { error: 0, warning: 1, info: 2 };
const SEV_MARK = { error: "fail", warning: "warn", info: "info" };
const STATUSES = ["fail", "warn", "pass", "info", "skipped", "notrun"];
const FILTERS = STATUSES.slice(0, 4);             // the others are the "Not run" section
const FINDINGS_SHOWN = 20;
const read = (id) => JSON.parse(document.getElementById(`${id}-data`).textContent);
const board = read("board"), results = read("results"), config = read("config"), meta = read("meta");

function h(tag, attrs = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") n.className = v;
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else n.setAttribute(k, v === true ? "" : v);
  }
  for (const c of kids.flat()) if (c !== null && c !== undefined && c !== false) n.append(c);
  return n;
}
const tag = (src) => h("span", { class: `tag src-${src}` }, src);
const num = (v) => (typeof v === "number" ? +v.toPrecision(4) : v);
const badge = (s, text) => h("span", { class: `badge st-${s}` }, text || STRINGS.status[s] || s);
const countText = (n, s) => `${n} ${STRINGS.status[s] || s}`;
const button = (id, text, onclick) => h("button", { id, type: "button", onclick }, text);

// ---- layout ----
const root = document.getElementById("report");
const viewerBox = h("div", { id: "viewer" });
const main = h("div", { id: "r-main" });
root.append(h("header", { id: "r-head" }),
  h("div", { id: "r-toolbar" }, button("r-expand", STRINGS.expandAll, () => openAll(true)), button("r-collapse", STRINGS.collapseAll, () => openAll(false))),
  h("div", { id: "r-grid" }, main, h("div", { id: "r-board" }, viewerBox)));
const viewer = new Viewer(viewerBox);
viewer.setBoard(board);
document.title = `${STRINGS.title} · ${meta.project}`;

// ---- values with provenance (for the header counts and the appendix) ----
function inputRows() {
  const rows = [];
  const add = (group, name, v) => rows.push({ group, name, value: v.value, source: v.source, why: v.why || "" });
  for (const [k, v] of Object.entries(config.environment)) add("Environment", k, v);
  for (const [k, v] of Object.entries(config.corners || {})) add("Worst case", k, v);
  for (const s of config.stackup) add("Stackup", `${s.layer} copper (µm)`, s.copper_um);
  for (const n of config.nets) { add("Nets", `${n.name} kind`, n.kind); add("Nets", `${n.name} v_max (V)`, n.v_max); }
  for (const r of config.regulators) add("Regulators", `${r.ref} (${r.type}) output (V)`, r.vout);
  for (const p of config.parts) for (const k of ["power_w", "heatsink", "theta_jb", "t_max_c"]) add("Parts", `${p.ref} ${p.value} ${k}`, p[k]);
  for (const p of config.parts.filter((x) => x.heatsink.value === true)) {
    for (const k of ["theta_jc", "theta_cs", "sink"]) add("Parts", `${p.ref} ${p.value} ${k}`, p[k]);
  }
  for (const s of (config.heatsinks || []).filter((x) => x.parts.length)) add("Heatsinks", `${s.name} θsa (K/W; ${s.parts.join(", ")})`, s.theta_sa);
  for (const p of config.parts) {
    if (p.rated_volts && p.rated_volts.value !== null) add("Parts", `${p.ref} rated volts`, p.rated_volts);
    if (p.rated_watts && p.rated_watts.value !== null) add("Parts", `${p.ref} rated watts`, p.rated_watts);
  }
  for (const c of config.currents) add("Currents", `${c.name} on ${c.net} (${c.scenario})`,
    { value: c.injections.map((i) => `${i.pad || `${i.x},${i.y} ${i.layer}`} ${i.amps} A`).join("; "),
      source: c.proposed?.includes("injections") ? "proposed" : "declared", why: "cuprum.toml" });
  for (const c of config.tree?.cases || []) add("Currents", `${c.name} on ${c.net} (${c.scenario})`,
    { value: c.injections.map((i) => `${i.pad} ${+i.amps.toPrecision(4)} A`).join("; "), source: c.source, why: c.why });
  return rows;
}
const inputs = inputRows();

// ---- header ----
const counts = results.counts;
const hidden = new Set();                         // statuses filtered out
const bySource = {};
for (const r of inputs) bySource[r.source] = (bySource[r.source] || 0) + 1;
const whatIf = results.what_if;
if (whatIf) document.title = `${STRINGS.whatIf} · ${document.title}`;
document.getElementById("r-head").append(h("h1", {}, meta.project),
  whatIf ? h("div", { class: "what-if-banner", role: "note" }, h("strong", {}, STRINGS.whatIfTitle),
    h("ul", {}, whatIf.changes.map((c) => h("li", {}, c)))) : null,
  h("div", { class: "meta" }, `Run ${results.started.replace("T", " ")} · report ${meta.generated} · Cuprum ${meta.version} (${meta.commit}) · ${results.elapsed_s} s`),
  h("div", { class: "counts-line" }, STATUSES.map((s) => !FILTERS.includes(s) ? badge(s, countText(counts[s] || 0, s)) :
    h("button", { type: "button", class: `badge st-${s}`, "data-filter": s, "aria-pressed": "true", title: STRINGS.filterTip,
      onclick: () => setFilter(s, hidden.has(s)) }, countText(counts[s] || 0, s)))),
  h("div", { class: "counts-line" }, h("span", { class: "muted" }, STRINGS.sources), Object.entries(bySource).map(([s, n]) => h("span", {}, tag(s), ` ${n}`))));

// ---- maps ----
function showOverlay(o, colorbar) {
  viewer.clearOverlay("results");
  colorbar.replaceChildren();
  if (!o) return;
  if (o.kind === "svg") viewer.setOverlay("results", o.svg, o.layer);
  else viewer.setOverlay("results", { image: `data:image/png;base64,${o.png_base64}`, bbox: o.bbox }, o.layer);
  viewer.gOverlay.style.opacity = 0.8;
  if (o.kind === "svg") {
    const [x0, y0, x1, y1] = o.bbox;
    viewer.zoomTo((x0 + x1) / 2, (y0 + y1) / 2, Math.max(x1 - x0, y1 - y0) * 2.5 + 4);
  } else viewer.fit();
  const cb = o.colorbar;
  if (cb) {
    const grad = cb.stops.map(([p, c]) => `${c} ${Math.round(p * 100)}%`).join(", ");
    colorbar.append(h("div", { class: "cb-label muted small" }, cb.label), h("div", { class: "cb-grad", style: `background: linear-gradient(to right, ${grad})` }),
      h("div", { class: "cb-ends small" }, h("span", {}, `${+cb.min.toFixed(3)} ${cb.unit}`), h("span", {}, `${+cb.max.toFixed(3)} ${cb.unit}`)));
  }
}

let shown = null;                                 // the map box whose map is on the board
const mapBoxes = new WeakMap();                   // check block -> its map box

function setMap(box, id) {
  if (shown && shown !== box) { shown.sel.value = ""; shown.cbar.replaceChildren(); }
  shown = id ? box : null;
  box.sel.value = id;
  showOverlay(box.overlays.find((o) => o.id === id), box.cbar);
}

function mapBox(row) {
  if (!row.overlays.length) return null;
  const label = (o) => [o.title, o.case, o.layer].filter((x, i, l) => x && l.indexOf(x) === i).join(" · ");
  const cbar = h("div", { class: "colorbar" });
  const sel = h("select", { class: "wide map-select" }, h("option", { value: "" }, STRINGS.noMap),
    row.overlays.map((o) => h("option", { value: o.id }, label(o))));
  const box = { sel, cbar, overlays: row.overlays };
  sel.addEventListener("change", () => setMap(box, sel.value));
  const stat = row.overlays.map((o) => h("figure", { class: "static" }, h("img", { class: "static", src: meta.static[o.id], alt: o.title }),
    h("figcaption", { class: "small" }, label(o))));
  box.el = h("div", { class: "map-box" }, sel, cbar, stat);
  return box;
}

// ---- findings ----
function focus(f) {
  viewer.showFinding(f.where || {}, SEV_MARK[f.severity] || "warn");
  document.getElementById("r-board").scrollIntoView({ block: "nearest" });
}

// ---- a thumbnail of each finding with a position: the board around it ----
const SVG_NS = "http:" + "//www.w3.org/2000/svg";          // written apart: the report holds no address
const THUMB_MM = [12, 9];                                  // of board in one thumbnail

function s(tag, attrs, parent) {
  const n = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  if (parent) parent.append(n);
  return n;
}

const layerNames = board.layers.map((l) => l.name);
const drawnLayers = new Set();                             // drawn once each, the thumbnails only point at them

function boardLayer(name) {
  const k = layerNames.indexOf(name), id = `thumb-layer-${k}`;
  if (drawnLayers.has(id)) return id;
  drawnLayers.add(id);
  const hidden = s("svg", { width: 0, height: 0, "aria-hidden": "true", style: "position:absolute" }, root);
  const g = s("g", { id, "fill-rule": "evenodd" }, s("defs", {}, hidden));
  s("path", { d: board.outline, class: "thumb-board" }, g);
  for (const e of board.copper[name] || []) s("path", { d: e.d, fill: viewer.layerColors[name] }, g);
  for (const p of board.pads) if (p.d && p.layers.includes(name)) s("path", { d: p.d, class: "thumb-pad" }, g);
  for (const v of board.vias) {
    if (!v.layers.includes(name)) continue;
    s("circle", { cx: v.x, cy: v.y, r: v.dia / 2, class: "thumb-via" }, g);
    s("circle", { cx: v.x, cy: v.y, r: v.drill / 2, class: "thumb-hole" }, g);
  }
  return id;
}

function drawThumb(figure) {
  const { x, y, layer, severity } = figure.dataset, [w, h] = THUMB_MM;
  const svg = figure.querySelector("svg");
  if (svg.childElementCount) return;
  if (layer) s("use", { href: `#${boardLayer(layer)}` }, svg);
  s("circle", { cx: x, cy: y, r: Math.min(w, h) / 8, class: `thumb-mark sev-${severity}` }, svg);
}

// drawn when first on screen: a report has many findings and each thumbnail is a copy of the board
const thumbsSeen = new IntersectionObserver((entries) => {
  for (const e of entries) if (e.isIntersecting) { drawThumb(e.target); thumbsSeen.unobserve(e.target); }
}, { rootMargin: "300px" });

function thumb(f) {
  const w = f.where || {};
  if (typeof w.x !== "number" || typeof w.y !== "number") return null;
  const layer = layerNames.includes(w.layer) ? w.layer : layerNames[0];
  const [width, height] = THUMB_MM;
  const figure = h("figure", { class: "thumb", "data-x": w.x, "data-y": w.y, "data-layer": layer || false, "data-severity": f.severity });
  s("svg", { viewBox: `${w.x - width / 2} ${w.y - height / 2} ${width} ${height}`, role: "img",
    "aria-label": `Board around x ${w.x}, y ${w.y} mm` }, figure);
  figure.append(h("figcaption", {}, `x ${w.x.toFixed(2)}, y ${w.y.toFixed(2)} mm${layer ? ` · ${layer}` : ""}`));
  thumbsSeen.observe(figure);
  return figure;
}

function findingEl(f) {
  const w = f.where || {};
  const tags = (f.provenance || []).map((p) => h("span", { class: `tag src-${String(p.source).split(" ")[0]}` }, `${p.what} · ${p.source}`));
  if (viewer.schematicOnly(w)) tags.unshift(h("span", { class: "tag sch-only" }, STRINGS.schematicOnly));
  const loc = [w.layer, w.net].filter(Boolean).join(" · ");
  const el = h("div", { class: `finding sev-${f.severity}`, title: f.id ? `id ${f.id}` : "" }, h("span", { class: "dot" }),
    h("div", { class: "fbody" }, h("div", {}, f.new ? h("span", { class: "newtag" }, STRINGS.newTag) : null, f.message),
      loc ? h("div", { class: "muted small" }, loc) : null, h("div", { class: "tags" }, tags)), thumb(f));
  el.addEventListener("click", () => focus(f));
  return el;
}

function findingList(findings) {
  const fs = [...findings].sort((a, b) => SEV_ORDER[a.severity] - SEV_ORDER[b.severity]);
  if (!fs.length) return null;
  const list = h("div", { class: "findings" }, fs.map(findingEl));
  const rest = [...list.children].slice(FINDINGS_SHOWN);
  if (!rest.length) return list;
  for (const n of rest) n.classList.add("more");
  list.append(h("button", { type: "button", class: "show-all", onclick: (e) => {
    for (const n of rest) n.classList.remove("more");
    e.target.remove();
  } }, STRINGS.showAll(fs.length)));
  return list;
}

function extras(row) {
  const out = ((row.data && row.data.sims) || []).map((s) => h("details", { class: "extra" },
    h("summary", {}, `${s.name}: ${s.status} (exit ${s.exit})`), h("pre", {}, s.output)));
  const fixed = (row.data && row.data.fixed) || [];
  if (fixed.length) out.push(h("details", { class: "extra" }, h("summary", {}, STRINGS.fixed(fixed.length)),
    fixed.map((f) => h("div", { class: `finding sev-${f.severity}` }, h("span", { class: "dot" }),
      h("div", { class: "fbody" }, `${f.group} · ${f.title}: ${f.message}`)))));
  return out;
}

function checkBlock(row) {
  const box = mapBox(row), more = extras(row), list = findingList(row.findings);
  const head = h("summary", {}, h("span", { class: `dot st-${row.status}` }),
    h("div", { class: "chead" }, h("div", { class: "title" }, h("span", {}, row.title), badge(row.status),
      h("span", { class: "nfind muted small" }, STRINGS.nFindings(row.findings.length))),
    h("div", { class: "summary muted small" }, row.summary)));
  const block = h("details", { class: "check-block", id: `check-${row.id}`, "data-status": row.status }, head,
    h("div", { class: "cbody" }, box && box.el, more, list,
      box || more.length || list ? null : h("div", { class: "muted small" }, STRINGS.noFindings)));
  if (box) mapBoxes.set(block, box);
  head.addEventListener("click", () => {          // mouse or keyboard; runs before the block toggles
    if (block.open) return;
    history.replaceState(null, "", `#${block.id}`);
    if (box) setMap(box, row.overlays[0].id);
  });
  block.addEventListener("toggle", () => { if (!block.open && box && shown === box) setMap(box, ""); });
  return block;
}

function focusPart(ref) {
  viewer.clearMarks();
  viewer.clearSelection();
  viewer.selectFootprint(ref);
  document.getElementById("r-board").scrollIntoView({ block: "nearest" });
}

// `rows`: the checks of the group that ran; the summary also counts the others
function groupBlock(group, rows) {
  const n = (s) => rows.filter((r) => r.status === s).length;
  const all = ordered.filter((r) => r.group === group);
  return h("details", { class: "group-block", open: true },
    h("summary", {}, h("span", { class: "gname" }, STRINGS.group[group]), FILTERS.filter(n).map((s) => badge(s, countText(n(s), s)))),
    h("div", { class: "gbody" }, h("p", { class: "group-sum" }, groupSummary(STRINGS.group[group], all)),
      group === "Thermal" ? [thermalTable(all, focusPart), balanceTable(all)] : null, group === "Current" ? powerTree(all) : null,
      group === "Voltage" ? budgetTable(all) : null),
    rows.map(checkBlock));
}

function notRunRow(row) {
  return h("div", { class: "nr-row", id: `check-${row.id}` },
    h("div", { class: "title" }, h("span", { class: `dot st-${row.status}` }), h("span", {}, `${STRINGS.group[row.group] || row.group} · ${row.title}`), badge(row.status)),
    h("div", { class: "reason muted small" }, row.summary), findingList(row.findings));
}

// ---- sections ----
const ordered = Object.keys(STRINGS.group).flatMap((g) => results.checks.filter((r) => r.group === g));
const ran = ordered.filter((r) => FILTERS.includes(r.status)), left = ordered.filter((r) => !FILTERS.includes(r.status));
main.append(h("h2", {}, STRINGS.ran(ran.length)),
  ...[...new Set(ran.map((r) => r.group))].map((g) => groupBlock(g, ran.filter((r) => r.group === g))));
if (left.length) main.append(h("details", { id: "r-notrun", class: "section" }, h("summary", {}, STRINGS.notRun(left.length)), left.map(notRunRow)));
main.append(h("details", { id: "r-inputs", class: "section" }, h("summary", {}, STRINGS.inputs, h("span", { class: "muted small" }, STRINGS.nValues(inputs.length))),
  h("p", { class: "muted" }, STRINGS.inputsNote),
  [...new Set(inputs.map((r) => r.group))].map((group) => {
    const rows = inputs.filter((r) => r.group === group);
    return h("details", { class: "input-group" }, h("summary", {}, group, h("span", { class: "muted small" }, STRINGS.nValues(rows.length))),
      h("table", { class: "inputs" }, h("tr", {}, ["name", "value", "source", "why"].map((c) => h("th", {}, STRINGS.cols[c]))),
        rows.map((r) => h("tr", {}, h("td", {}, r.name), h("td", {}, r.value === null || r.value === undefined ? "-" : String(num(r.value))),
          h("td", {}, tag(r.source)), h("td", { class: "why" }, r.why)))));
  })));

// ---- expand, filter, deep links, print ----
function openAll(open) {
  for (const d of main.querySelectorAll("details")) d.open = open;
}

function setFilter(status, on) {
  if (on) hidden.delete(status); else hidden.add(status);
  const b = document.querySelector(`[data-filter="${status}"]`);
  b.setAttribute("aria-pressed", String(on));
  for (const c of main.querySelectorAll(".check-block")) c.classList.toggle("filtered", hidden.has(c.dataset.status));
  for (const g of main.querySelectorAll(".group-block")) g.classList.toggle("filtered", !g.querySelector(".check-block:not(.filtered)"));
  if (!on && shown && shown.el.closest(".filtered")) setMap(shown, "");
}

function openHash() {
  const id = location.hash.slice(1);
  const target = id.startsWith("check-") && document.getElementById(id);
  if (!target) return;
  if (hidden.has(target.dataset.status)) setFilter(target.dataset.status, true);
  for (let d = target.closest("details"); d; d = d.parentElement.closest("details")) d.open = true;
  target.scrollIntoView({ block: "start" });
}

let beforePrint = null;                           // open state of every block while printing
window.addEventListener("beforeprint", () => {
  if (beforePrint) return;
  beforePrint = [...main.querySelectorAll("details")].map((d) => [d, d.open]);
  openAll(true);
  main.querySelectorAll("figure.thumb").forEach(drawThumb);
});
window.addEventListener("afterprint", () => {
  for (const [d, open] of beforePrint || []) d.open = open;
  beforePrint = null;
});
window.addEventListener("hashchange", openHash);
if (location.hash) history.scrollRestoration = "manual";
openHash();
