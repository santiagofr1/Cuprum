// One group of checks at a time, shared by the Run tab and the report (report.py inlines this file): the worst status of a
// group, its summary in plain language, the temperatures of its parts and the map shown with it.
const STRINGS = {
  counted: { fail: "failed", warn: "with warnings", pass: "passed", info: "for information", skipped: "skipped", notrun: "not run" },
  checks: (n) => `${n} check${n === 1 ? "" : "s"}`,
  urgent: "Most urgent:",
  why: { skipped: "Skipped", notrun: "Not run" },
  noResult: "no result yet",
  parts: "Part temperatures",
  cols: ["Part", "Temp °C", "Max °C", "Margin K", "Kind"],
  kinds: { junction: "junction", board: "board only", sink: "heatsink junction" },
  notComputed: "not computed",
  missing: (list) => `missing ${list}`,
  worst: (s) => `worst in scenario '${s}'`,
  partial: (list) => `not computed in ${list}`,
};
const BALANCE = {
  title: "Energy balance",
  scenario: (s) => `Scenario '${s}'`,
  in: "In", out: "Out", error: "Error", notIncluded: "Not included in the board",
  parts: "Parts", copper: "Copper", total: "Total",
  topConvection: "Top, convection", topRadiation: "Top, radiation",
  bottomConvection: "Bottom, convection", bottomRadiation: "Bottom, radiation",
  vias: "Via barrels", outside: "Copper loss outside the outline", notApplied: "Parts without a pad in the outline",
  sinks: "Parts on a heatsink", unplaced: "Not placed by the solver", none: "none",
  unit: "W",
};
const WARN_MARGIN_K = 10;                          // the same margin the junction check warns under
const MAP_KIND = { Thermal: "temperature:", Current: "density:", Voltage: "potential:", Switching: "hotloop:" };

function el(tag, attrs = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") n.className = v;
    else n.setAttribute(k, v === true ? "" : v);
  }
  for (const c of kids.flat()) if (c !== null && c !== undefined && c !== false) n.append(c);
  return n;
}

// a row without a status is a check that has no result yet
const statusOf = (row) => row.status || "notrun";

// fail over warn over pass / info; 'notrun' when nothing ran
export function groupStatus(rows) {
  return ["fail", "warn", "pass", "info"].find((s) => rows.some((r) => r.status === s)) || "notrun";
}

export function groupSummary(group, rows) {
  const counts = Object.keys(STRINGS.counted).map((s) => [s, rows.filter((r) => statusOf(r) === s).length]).filter(([, n]) => n);
  const text = counts.map(([s, n], i) => `${i ? n : STRINGS.checks(n)} ${STRINGS.counted[s]}`).join(", ");
  const findings = rows.flatMap((r) => r.findings || []);
  const worst = findings.find((f) => f.severity === "error") || findings.find((f) => f.severity === "warning");
  return `${group}: ${text}.` + (worst ? ` ${STRINGS.urgent} ${worst.message.replace(/\.$/, "")}.` : "");
}

// the line under a check's title: its summary, and why when it did not run
export function checkNote(row) {
  if (!row.status) return `${STRINGS.why.notrun}: ${STRINGS.noResult}`;
  return STRINGS.why[row.status] ? `${STRINGS.why[row.status]}: ${row.summary}` : row.summary || "";
}

// one entry per part of the junction check, its worst scenario; computed ones by margin, then the ones not computed
export function thermalParts(rows) {
  const junction = rows.find((r) => r.id === "thermal.junction");
  const data = (junction && junction.data && junction.data.rows) || [];
  const scenarios = new Set(data.map((r) => r.scenario)).size;
  const out = [...new Set(data.map((r) => r.ref))].map((ref) => {
    const mine = data.filter((r) => r.ref === ref);
    const done = mine.filter((r) => typeof r.t_junction === "number").sort((a, b) => (a.t_max - a.t_junction) - (b.t_max - b.t_junction));
    const left = mine.filter((r) => typeof r.t_junction !== "number");
    const r = done[0] || left[0];
    const margin = done.length ? r.t_max - r.t_junction : null;
    const kind = r.kind === "sink" ? "sink" : r.theta_jb ? "junction" : "board";
    // a part with a scenario left to compute never passes
    const status = margin !== null && margin < 0 ? "fail" : margin === null || left.length || margin < WARN_MARGIN_K ? "warn" : "pass";
    const notes = [done.length && scenarios > 1 ? STRINGS.worst(r.scenario) : "",
      done.length && left.length ? STRINGS.partial(left.map((x) => x.scenario).join(", ")) : "",
      ...new Set(left.map((x) => STRINGS.missing((x.missing || []).join("; "))))].filter(Boolean);
    return { ref, temp: done.length ? r.t_junction : null, limit: r.t_max, margin, kind, status, note: notes.join("; ") };
  });
  return out.sort((a, b) => (a.margin ?? Infinity) - (b.margin ?? Infinity) || a.ref.localeCompare(b.ref, undefined, { numeric: true }));
}

// the table of those parts (null without any); a click on a row calls onPick(ref)
export function thermalTable(rows, onPick) {
  const parts = thermalParts(rows);
  if (!parts.length) return null;
  const deg = (v) => v.toFixed(1);
  const body = parts.map((p) => {
    const tr = el("tr", { "data-ref": p.ref, "data-status": p.status, title: p.note || null },
      el("td", {}, el("span", { class: `dot st-${p.status}` }), p.ref),
      p.temp === null ? el("td", { class: "muted" }, STRINGS.notComputed) : el("td", { class: "n" }, deg(p.temp)),
      el("td", { class: "n" }, deg(p.limit)), el("td", { class: "n" }, p.margin === null ? "-" : deg(p.margin)),
      el("td", { class: "muted" }, STRINGS.kinds[p.kind]));
    tr.addEventListener("click", () => {
      for (const other of tr.parentNode.children) other.classList.toggle("sel", other === tr);
      onPick(p.ref);
    });
    return tr;
  });
  return el("div", { id: "thermal-parts" }, el("h3", {}, STRINGS.parts),
    el("table", {}, el("thead", {}, el("tr", {}, STRINGS.cols.map((c) => el("th", {}, c)))), el("tbody", {}, body)));
}

// ---- voltage budget (voltage.budget): what each load has left, one row per load and scenario ----
const BUDGET = {
  title: "Voltage budget",
  cols: ["Load", "Voltage V", "Drop mV", "Margin mV"],
  split: (r) => `supply ${mv(r.supply_mv)}, return ${mv(r.return_mv)}, links ${mv(r.links_mv)}, accuracy ${mv(r.accuracy_mv)} mV` +
    `${r.sensed ? ", after remote sense" : ""}`,
  nominal: (r) => `${+r.nominal_v.toPrecision(5)} V from ${r.feeder}`,
  noLimit: "no limit",
  tooHigh: (r) => `can reach ${+r.high_v.toPrecision(5)} V, above its tolerance`,
  notEvaluated: "not evaluated",
};
const mv = (v) => String(+v.toFixed(Math.abs(v) < 10 ? 2 : 1) + 0);

export function budgetTable(rows) {
  const check = rows.find((r) => r.id === "voltage.budget");
  const data = (check && check.data && check.data.rows) || [];
  if (!data.length) return null;
  const several = new Set(data.map((r) => r.scenario)).size > 1;
  const body = data.flatMap((r) => {
    const known = r.status !== "none";
    const dot = r.status === "none" ? "warn" : r.status;
    const note = !known ? `${BUDGET.notEvaluated}: ${r.reason}` :
      [BUDGET.nominal(r), BUDGET.split(r), r.too_high ? BUDGET.tooHigh(r) : ""].filter(Boolean).join("; ");
    return [el("tr", { class: "main", "data-load": r.load, "data-status": r.status },
      el("td", {}, el("span", { class: `dot st-${dot}` }), several ? `${r.load} (${r.scenario})` : r.load),
      el("td", { class: "n" }, known ? r.effective_v.toFixed(3) : "-"), el("td", { class: "n" }, known ? mv(r.drop_mv) : "-"),
      el("td", { class: "n" }, !known ? "-" : r.margin_mv === null ? BUDGET.noLimit : mv(r.margin_mv))),
    el("tr", { class: "note" }, el("td", { colspan: 4, class: "muted" }, note))];
  });
  return el("div", { id: "voltage-budget" }, el("h3", {}, BUDGET.title),
    el("table", {}, el("thead", {}, el("tr", {}, BUDGET.cols.map((c) => el("th", {}, c)))), el("tbody", {}, body)));
}

// watts to 3 significant digits (the same as the findings)
const watts = (v) => (v === 0 ? "0" : String(+v.toPrecision(3)));

// the energy balance of every thermal scenario (null when the map did not run); one block per scenario
export function balanceTable(rows) {
  const map = rows.find((r) => r.id === "thermal.map");
  const scenarios = Object.entries((map && map.data && map.data.scenarios) || {}).filter(([, d]) => d.balance);
  if (!scenarios.length) return null;
  const head = (text) => el("tr", { class: "sec" }, el("th", { colspan: 2 }, text));
  const line = (label, value, cls = "") => el("tr", { class: cls }, el("td", {}, label), el("td", { class: "n" }, value));
  const blocks = scenarios.map(([name, d]) => {
    const b = d.balance, o = b.out, n = b.not_included;
    const refs = Object.entries(n.parts_not_applied);
    const body = [
      head(BALANCE.in), line(BALANCE.parts, watts(b.in.parts)), line(BALANCE.copper, watts(b.in.copper)), line(BALANCE.total, watts(b.in_total), "total"),
      head(BALANCE.out), line(BALANCE.topConvection, watts(o.top_convection)), line(BALANCE.topRadiation, watts(o.top_radiation)),
      line(BALANCE.bottomConvection, watts(o.bottom_convection)), line(BALANCE.bottomRadiation, watts(o.bottom_radiation)),
      line(BALANCE.total, watts(b.out_total), "total"),
      line(BALANCE.error, `${+(b.error * 100).toPrecision(3)} %`, b.error > 0.01 ? "bad" : ""),
      head(BALANCE.notIncluded), line(BALANCE.vias, watts(n.via_barrels)), line(BALANCE.outside, watts(n.outside_outline)),
      line(BALANCE.notApplied, refs.length ? refs.map(([r, w]) => `${r} ${watts(w)}`).join(", ") : BALANCE.none),
      line(BALANCE.sinks, n.heatsinks.length ? n.heatsinks.join(", ") : BALANCE.none)];
    if (Math.abs(b.unplaced) > 1e-6) body.splice(4, 0, line(BALANCE.unplaced, watts(b.unplaced), "bad"));
    return el("div", { class: "balance-block", "data-scenario": name },
      scenarios.length > 1 ? el("h4", {}, BALANCE.scenario(name)) : null,
      el("table", {}, el("thead", {}, el("tr", {}, el("th", {}, ""), el("th", { class: "n" }, BALANCE.unit))), el("tbody", {}, body)));
  });
  return el("div", { id: "energy-balance" }, el("h3", {}, BALANCE.title), blocks);
}

// ---- power tree (current.tree): source -> links -> regulators -> loads, read only ----
const TREE = { title: "Power tree", unfed: "Not fed by anything in the tree", returns: "Links in the ground return", unknown: "not computed",
  lost: { source: "gives", regulator: "dissipates", load: "takes", link: "loses" }, noLoss: "loss unknown", in: "in", out: "out" };

export function powerTree(rows) {
  const check = rows.find((r) => r.id === "current.tree");
  const nodes = (check && check.data && check.data.nodes) || [];
  if (!nodes.length) return null;
  const scenarios = check.data.scenarios;
  const value = (v, unit) => (v === null || v === undefined ? TREE.unknown : `${+v.toPrecision(3)} ${unit}`);
  const line = (n, s) => [scenarios.length > 1 ? `${s}:` : "",
    n.kind === "regulator" ? `${TREE.in} ${value(n.amps[s], "A")}, ${TREE.out} ${value(n.amps_out[s], "A")},` : `${value(n.amps[s], "A")},`,
    n.kind === "link" && n.watts[s] === null ? TREE.noLoss : `${TREE.lost[n.kind]} ${value(n.watts[s], "W")}`].filter(Boolean).join(" ");
  const seen = new Set();
  const block = (n) => {
    if (seen.has(n.id)) return null;
    seen.add(n.id);
    const kids = nodes.filter((c) => c.parent === n.id).map(block).filter(Boolean);
    return el("li", {}, el("div", { class: `tree-node tree-${n.kind}`, title: n.why || null },
      el("strong", {}, n.label), el("span", { class: "muted" }, ` ${[n.net, n.volts === null ? "" : `${+n.volts.toPrecision(4)} V`].filter(Boolean).join(" · ")} `),
      el("span", { class: `tag src-${n.source}` }, n.source),
      scenarios.map((s) => el("div", { class: "small" }, line(n, s)))),
      kids.length ? el("ul", {}, kids) : null);
  };
  const list = (items) => (items.length ? el("ul", { class: "tree" }, items) : null);
  const roots = list(nodes.filter((n) => n.kind === "source").map(block).filter(Boolean));
  const returns = list(nodes.filter((n) => n.ground).map(block).filter(Boolean));
  const unfed = nodes.filter((n) => n.kind !== "source" && !nodes.some((p) => p.id === n.parent)).map(block).filter(Boolean);
  const rest = list([...unfed, ...nodes.filter((n) => !seen.has(n.id)).map(block).filter(Boolean)]);
  return el("div", { id: "power-tree" }, el("h3", {}, TREE.title), roots, returns ? [el("h4", {}, TREE.returns), returns] : null,
    rest ? [el("h4", {}, TREE.unfed), rest] : null);
}

// the map a group opens with: the first of its kind, on F.Cu when that scenario or case has it
export function defaultMap(group, overlays) {
  const kind = overlays.filter((o) => o.id.startsWith(MAP_KIND[group] || ""));
  const first = kind[0] || overlays[0];
  if (!first) return null;
  return kind.find((o) => o.case === first.case && o.layer === "F.Cu") || first;
}
