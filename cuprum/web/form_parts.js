// Componentes tab: parts that can heat the board, with power, heatsink, theta_jb and Tmax.
import { field, h, P } from "./form_common.js";

const STRINGS = {
  ref: "Ref",
  value: "Valor",
  power: "P (W)",
  heatsink: "Disipador",
  theta: "θjb",
  tmax: "Tmax",
  none: "Ningún componente candidato",
};

export function renderParts(form, body) {
  const tbody = h("tbody");
  form.resetConfirm();
  if (!form.config.parts.length) tbody.append(h("tr", {}, h("td", { colspan: 6, class: "muted" }, STRINGS.none)));
  let selected = null;
  for (const p of form.config.parts) {
    const f = (key, type, extra = {}) =>
      field(form, { type, path: ["parts", p.ref, key], state: p[key], errorPath: P.part(p.ref, key), ...extra });
    const tr = h("tr", { class: "pick", "data-ref": p.ref },
      h("td", { class: "name", title: p.why_candidate }, p.ref),
      h("td", { class: "val", title: p.value }, p.value),
      h("td", {}, f("power_w", "number", { min: 0 })),
      h("td", { class: "c" }, f("heatsink", "bool")),
      h("td", {}, f("theta_jb", "number", { min: 0 })),
      h("td", {}, f("t_max_c", "number")));
    tr.addEventListener("click", () => {
      selected = p.ref;
      for (const r of tbody.children) r.classList.toggle("sel", r === tr);
      form.viewer.selectFootprint(p.ref);
    });
    tbody.append(tr);
  }
  body.append(h("table", { class: "grid parts" },
    h("thead", {}, h("tr", {}, [STRINGS.ref, STRINGS.value, STRINGS.power, STRINGS.heatsink, STRINGS.theta, STRINGS.tmax]
      .map((t) => h("th", {}, t)))),
    tbody));
}
