// Redes tab: kind and maximum voltage of every net; clicking a row selects the net on the board.
import { field, h, P } from "./form_common.js";

const STRINGS = {
  filter: "Filtrar redes…",
  onlyPower: "solo potencia y analógicas",
  net: "Red",
  kind: "Tipo",
  vmax: "V máx",
  none: "Ninguna red coincide",
  kinds: { power: "potencia", ground: "tierra", switching: "conmutada", analog: "analógica",
    highspeed: "rápida", signal: "señal" },
};
const SHOWN = ["power", "analog", "switching"];

export function renderNets(form, body) {
  const state = { text: "", only: true, selected: null };
  const tbody = h("tbody");
  const input = h("input", { type: "search", class: "filter", placeholder: STRINGS.filter });
  const only = h("input", { type: "checkbox", checked: true });
  const draw = () => {
    form.resetConfirm();
    tbody.replaceChildren();
    const rows = form.config.nets.filter((n) => {
      const kind = form.getDeclared(["nets", n.name, "kind"]) ?? n.kind.value;
      return (!state.only || SHOWN.includes(kind)) &&
        (!state.text || n.name.toLowerCase().includes(state.text));
    });
    if (!rows.length) tbody.append(h("tr", {}, h("td", { colspan: 3, class: "muted" }, STRINGS.none)));
    for (const n of rows) {
      const tr = h("tr", { class: "pick" + (state.selected === n.name ? " sel" : ""), "data-net": n.name },
        h("td", { class: "name", title: n.name }, n.name),
        h("td", {}, field(form, { type: "select", path: ["nets", n.name, "kind"], state: n.kind,
          errorPath: P.net(n.name, "kind"),
          options: Object.entries(STRINGS.kinds) })),
        h("td", {}, field(form, { type: "number", path: ["nets", n.name, "v_max"], state: n.v_max, min: 0,
          errorPath: P.net(n.name, "v_max") })));
      tr.addEventListener("click", () => {
        state.selected = n.name;
        for (const r of tbody.children) r.classList.toggle("sel", r === tr);
        form.selectNetByName(n.name);
      });
      tbody.append(tr);
    }
  };
  input.addEventListener("input", () => { state.text = input.value.trim().toLowerCase(); draw(); });
  only.addEventListener("change", () => { state.only = only.checked; draw(); });
  body.append(
    h("div", { class: "toolbar" }, input, h("label", { class: "inline" }, only, STRINGS.onlyPower)),
    h("table", { class: "grid nets" },
      h("thead", {}, h("tr", {}, h("th", {}, STRINGS.net), h("th", {}, STRINGS.kind), h("th", {}, STRINGS.vmax))),
      tbody));
  draw();
}
