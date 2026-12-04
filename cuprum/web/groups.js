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

// the map a group opens with: the first of its kind, on F.Cu when that scenario or case has it
export function defaultMap(group, overlays) {
  const kind = overlays.filter((o) => o.id.startsWith(MAP_KIND[group] || ""));
  const first = kind[0] || overlays[0];
  if (!first) return null;
  return kind.find((o) => o.case === first.case && o.layer === "F.Cu") || first;
}
