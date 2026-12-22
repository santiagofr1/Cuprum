// Parts tab: parts that can heat the board, with power, heatsink (and its data), theta_jb and Tmax.
import { field, h, hiddenMarks, P } from "./form_common.js";
import { heatsinkRows } from "./form_heatsink.js";
import { boardTemp, junctionTemp, lastResults, sinkRows, thermalScenarios } from "./form_thermal.js";

const STRINGS = {
  ref: "Ref",
  value: "Value",
  power: "P (W)",
  heatsink: "Heatsink",
  theta: "θjb",
  tmax: "Tmax",
  none: "No candidate parts",
  board: "T °C",
  boardColumn: "Temperature in the last run: of the board under the part, or the junction (Tj) of a part on a heatsink",
  boardTip: (t, s) => `Board temperature under the part in the last run (scenario ${s}); ${t.toFixed(1)} °C`,
  tj: (t) => `Tj ${t}`,
  tjTip: (r) => `Junction temperature on heatsink '${r.sink}' in the last run (scenario ${r.scenario}): ${r.t_junction.toFixed(1)} °C; ` +
    `case ${r.t_case.toFixed(1)} °C, heatsink ${r.t_sink.toFixed(1)} °C; limit ${r.t_max} °C`,
  tjMissing: (r) => `Junction temperature not computed in the last run (scenario ${r.scenario}): missing ${r.missing.join("; ")}`,
  soa: "SOA",
  soaTitle: "DC safe operating area from the datasheet: points of V and A (log-log line between them)",
  soaV: "V",
  soaA: "A",
  soaAdd: "Add point",
  soaRemove: "Remove",
  soaHint: "Points of the DC SOA line: the part must stay below it at its operating voltage and current.",
};

function soaEditor(form, p) {
  const path = ["parts", p.ref, "soa"];
  const read = () => form.getDeclared(path) ?? p.soa ?? [];
  const box = h("div", { class: "soa-editor" }, h("div", { class: "muted small" }, STRINGS.soaHint));
  const list = h("div", { class: "soa-rows" });
  const rows = read().map((pt) => [...pt]);
  const commit = () => {
    const pts = rows.filter((r) => r[0] !== "" && r[1] !== "" && Number.isFinite(r[0]) && Number.isFinite(r[1]));
    if (pts.length) form.setDeclared(path, pts.map((r) => [r[0], r[1]]));
    else form.unsetDeclared(path);
  };
  const draw = () => {
    list.replaceChildren(...rows.map((r, i) => {
      const num = (k, ph) => {
        const el = h("input", { type: "number", class: "num", min: 0, step: "any", placeholder: ph, value: r[k] === "" ? "" : String(r[k]) });
        el.addEventListener("input", () => { r[k] = el.value.trim() === "" ? "" : Number(el.value); commit(); });
        return el;
      };
      return h("div", { class: "soa-row", "data-path": P.part(p.ref, "soa") + (i ? `[${i}]` : "") },
        num(0, STRINGS.soaV), h("span", { class: "muted" }, "V"), num(1, STRINGS.soaA), h("span", { class: "muted" }, "A"),
        h("button", { type: "button", class: "x", title: STRINGS.soaRemove, onclick: () => { rows.splice(i, 1); commit(); draw(); } }, "×"));
    }));
  };
  draw();
  box.append(list, h("button", { type: "button", class: "soa-add", onclick: () => { rows.push(["", ""]); draw(); } }, STRINGS.soaAdd));
  return box;
}

export function renderParts(form, body) {
  const tbody = h("tbody");
  const heatsink = heatsinkRows(form);
  form.resetConfirm();
  if (!form.config.parts.length) tbody.append(h("tr", {}, h("td", { colspan: 8, class: "muted" }, STRINGS.none)));
  for (const p of form.config.parts) {
    const f = (key, type, extra = {}) =>
      field(form, { type, path: ["parts", p.ref, key], state: p[key], errorPath: P.part(p.ref, key), ...extra });
    const mount = f("heatsink", "bool");
    const hs = heatsink(p, mount.querySelector("input"));
    const tr = h("tr", { class: "pick", "data-ref": p.ref },
      h("td", { class: "name", title: p.why_candidate }, p.ref),
      h("td", { class: "val", title: p.value }, p.value),
      h("td", {}, f("power_w", "number", { min: 0 })),
      h("td", { class: "c hs-cell" }, mount, hs.toggle),
      h("td", {}, f("theta_jb", "number", { min: 0 })),
      h("td", {}, f("t_max_c", "number")),
      h("td", { class: "dim temp", "data-ref": p.ref }));
    const tools = h("td", { class: "c" });
    tr.append(tools);
    tr.addEventListener("click", () => {
      for (const r of tbody.children) r.classList.toggle("sel", r === tr);
      form.viewer.selectFootprint(p.ref);
    });
    // proposed values with no column of their own go on a row under the part, so they do not widen one
    const marks = hiddenMarks(form, ["parts", p.ref], ["sense_ref", "soa"]);
    tbody.append(tr, ...(marks.length ? [h("tr", {}, h("td", { colspan: 8 }, marks))] : []), hs.detail);
    if (p.role === "transistor") {
      const detail = h("tr", { class: "soa-detail", hidden: true }, h("td", { colspan: 8 }, soaEditor(form, p)));
      tools.append(h("button", { type: "button", class: "soa-toggle", title: STRINGS.soaTitle, onclick: (e) => {
        e.stopPropagation();
        detail.hidden = !detail.hidden;
      } }, STRINGS.soa));
      tbody.append(detail);
    }
  }
  body.append(h("table", { class: "grid parts" },
    h("thead", {}, h("tr", {}, [STRINGS.ref, STRINGS.value, STRINGS.power, STRINGS.heatsink, STRINGS.theta, STRINGS.tmax, STRINGS.board, ""]
      .map((t) => h("th", { title: t === STRINGS.board ? STRINGS.boardColumn : null }, t)))),
    tbody));
  lastResults().then((results) => fillTemps(tbody, results));
}

// the temperature column from the latest results: the junction of the heatsinked parts, else the board under the part
function fillTemps(tbody, results) {
  const sc = thermalScenarios(results), sinks = sinkRows(results);
  for (const td of tbody.querySelectorAll("td.temp")) {
    const j = junctionTemp(sinks, td.dataset.ref);
    const b = j ? null : boardTemp(sc, td.dataset.ref);
    if (j) {
      const known = typeof j.t_junction === "number";
      td.textContent = STRINGS.tj(known ? j.t_junction.toFixed(1) : "?");
      td.title = known ? STRINGS.tjTip(j) : STRINGS.tjMissing(j);
    } else if (b) {
      td.textContent = b.t.toFixed(1);
      td.title = STRINGS.boardTip(b.t, b.scenario);
    }
  }
}
