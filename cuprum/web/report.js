// Report page (inlined into report.html by report.py, after the Viewer class). Data comes from the JSON blocks of the page.
const STRINGS = {
  title: "Cuprum report",
  summary: "Summary",
  inputs: "Inputs",
  inputsNote: "Every value the checks used, with where it came from and why.",
  findings: "Findings",
  noFindings: "No findings.",
  newTag: "new",
  fixed: (n) => `Fixed since last run (${n})`,
  noMap: "No map",
  status: { notrun: "not run" },
  group: { Integrity: "Integrity", Current: "Current", Voltage: "Voltage", Thermal: "Thermal", Parts: "Parts", Switching: "Switching",
    EMC: "EMC", Assembly: "Assembly", Circuit: "Circuit", History: "History" },
  cols: { check: "Check", result: "Result", name: "Name", value: "Value", source: "Source", why: "Why" },
  sources: "Inputs by source",
};
const SEV_ORDER = { error: 0, warning: 1, info: 2 };
const SEV_MARK = { error: "fail", warning: "warn", info: "info" };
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

// ---- layout ----
const root = document.getElementById("report");
const viewerBox = h("div", { id: "viewer" });
const main = h("div", { id: "r-main" });
root.append(h("header", { id: "r-head" }), h("div", { id: "r-grid" }, main, h("div", { id: "r-board" }, viewerBox)));
const viewer = new Viewer(viewerBox);
viewer.setBoard(board);
document.title = `${STRINGS.title} · ${meta.project}`;

// ---- values with provenance (for the header counts and the appendix) ----
function inputRows() {
  const rows = [];
  const add = (group, name, v) => rows.push({ group, name, value: v.value, source: v.source, why: v.why || "" });
  for (const [k, v] of Object.entries(config.environment)) add("Environment", k, v);
  for (const s of config.stackup) add("Stackup", `${s.layer} copper (µm)`, s.copper_um);
  for (const n of config.nets) { add("Nets", `${n.name} kind`, n.kind); add("Nets", `${n.name} v_max (V)`, n.v_max); }
  for (const r of config.regulators) add("Regulators", `${r.ref} (${r.type}) output (V)`, r.vout);
  for (const p of config.parts) for (const k of ["power_w", "heatsink", "theta_jb", "t_max_c"]) add("Parts", `${p.ref} ${p.value} ${k}`, p[k]);
  for (const p of config.parts) {
    if (p.rated_volts && p.rated_volts.value !== null) add("Parts", `${p.ref} rated volts`, p.rated_volts);
    if (p.rated_watts && p.rated_watts.value !== null) add("Parts", `${p.ref} rated watts`, p.rated_watts);
  }
  for (const c of config.currents) add("Currents", `${c.name} on ${c.net} (${c.scenario})`,
    { value: c.injections.map((i) => `${i.pad || `${i.x},${i.y} ${i.layer}`} ${i.amps} A`).join("; "), source: "declared", why: "cuprum.toml" });
  return rows;
}
const inputs = inputRows();

// ---- header ----
const counts = results.counts;
const bySource = {};
for (const r of inputs) bySource[r.source] = (bySource[r.source] || 0) + 1;
document.getElementById("r-head").append(h("h1", {}, meta.project),
  h("div", { class: "meta" }, `Run ${results.started.replace("T", " ")} · report ${meta.generated} · Cuprum ${meta.commit} · ${results.elapsed_s} s`),
  h("div", { class: "counts-line" }, ["pass", "warn", "fail", "info", "skipped", "notrun"].map((s) => h("span", { class: `badge st-${s}` }, `${counts[s] || 0} ${STRINGS.status[s] || s}`))),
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

function mapBox(row) {
  if (!row.overlays.length) return null;
  const label = (o) => [o.title, o.case, o.layer].filter((x, i, l) => x && l.indexOf(x) === i).join(" · ");
  const cbar = h("div", { class: "colorbar" });
  const sel = h("select", { class: "wide map-select" }, h("option", { value: "" }, STRINGS.noMap),
    row.overlays.map((o) => h("option", { value: o.id }, label(o))));
  sel.addEventListener("change", () => showOverlay(row.overlays.find((o) => o.id === sel.value), cbar));
  const stat = row.overlays.map((o) => h("figure", { class: "static" }, h("img", { class: "static", src: meta.static[o.id], alt: o.title }),
    h("figcaption", { class: "small" }, label(o))));
  return h("div", { class: "map-box" }, sel, cbar, stat);
}

// ---- findings ----
function focus(f) {
  const w = f.where || {};
  viewer.clearMarks();
  if (typeof w.x === "number" && typeof w.y === "number") {
    viewer.zoomTo(w.x, w.y, 6);
    viewer.mark("finding", w.x, w.y, SEV_MARK[f.severity] || "warn", 0.8);
  }
  const net = w.net && board.nets.find((n) => n.name === w.net);
  if (net) viewer.selectNet(net.code);
  document.getElementById("r-board").scrollIntoView({ block: "nearest" });
}

function findingEl(f) {
  const w = f.where || {};
  const tags = (f.provenance || []).map((p) => h("span", { class: `tag src-${String(p.source).split(" ")[0]}` }, `${p.what} · ${p.source}`));
  const loc = [w.layer, w.net].filter(Boolean).join(" · ");
  const el = h("div", { class: `finding sev-${f.severity}` }, h("span", { class: "dot" }),
    h("div", { class: "fbody" }, h("div", {}, f.new ? h("span", { class: "newtag" }, STRINGS.newTag) : null, f.message),
      loc ? h("div", { class: "muted small" }, loc) : null, h("div", { class: "tags" }, tags)));
  el.addEventListener("click", () => focus(f));
  return el;
}

function checkBlock(row) {
  const fs = [...row.findings].sort((a, b) => SEV_ORDER[a.severity] - SEV_ORDER[b.severity]);
  const extra = [];
  for (const s of (row.data && row.data.sims) || []) {
    extra.push(h("details", {}, h("summary", {}, `${s.name}: ${s.status} (exit ${s.exit})`), h("pre", {}, s.output)));
  }
  const fixed = (row.data && row.data.fixed) || [];
  if (fixed.length) extra.push(h("details", {}, h("summary", {}, STRINGS.fixed(fixed.length)),
    fixed.map((f) => h("div", { class: `finding sev-${f.severity}` }, h("span", { class: "dot" }),
      h("div", { class: "fbody" }, `${f.group} · ${f.title}: ${f.message}`)))));
  return h("div", { class: "check-block", id: `check-${row.id}` },
    h("div", { class: "title" }, h("span", { class: `dot st-${row.status}` }), `${row.title}`, h("span", { class: `badge st-${row.status}` }, STRINGS.status[row.status] || row.status)),
    h("div", { class: "summary" }, row.summary), mapBox(row), extra, fs.map(findingEl));
}

// ---- sections ----
main.append(h("h2", {}, STRINGS.summary), h("table", { class: "sum-table" },
  h("tr", {}, h("th"), h("th", {}, STRINGS.cols.check), h("th", {}, STRINGS.cols.result)),
  results.checks.map((r) => h("tr", {}, h("td", { class: "dotc" }, h("span", { class: `dot st-${r.status}` })),
    h("td", {}, h("a", { href: `#check-${r.id}`, style: "color: inherit" }, `${r.group} · ${r.title}`)), h("td", { class: "muted" }, r.summary)))));
for (const group of Object.keys(STRINGS.group)) {
  const rows = results.checks.filter((r) => r.group === group);
  if (rows.length) main.append(h("h2", {}, STRINGS.group[group]), ...rows.map(checkBlock));
}
main.append(h("h2", {}, STRINGS.inputs), h("p", { class: "muted" }, STRINGS.inputsNote));
for (const group of [...new Set(inputs.map((r) => r.group))]) {
  main.append(h("h3", {}, group), h("table", { class: "inputs" },
    h("tr", {}, ["name", "value", "source", "why"].map((c) => h("th", {}, STRINGS.cols[c]))),
    inputs.filter((r) => r.group === group).map((r) => h("tr", {}, h("td", {}, r.name),
      h("td", {}, r.value === null || r.value === undefined ? "-" : String(num(r.value))), h("td", {}, tag(r.source)), h("td", { class: "why" }, r.why)))));
}
