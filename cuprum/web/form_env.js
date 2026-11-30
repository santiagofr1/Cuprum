// Environment tab: ambient temperature, airflow, copper rise, fab, and the read-only stackup.
import { field, h, P } from "./form_common.js";

const STRINGS = {
  ambient: "Ambient temperature (°C)",
  airflow: "Airflow",
  natural: "Natural",
  forced: "Forced",
  speed: "Air speed (m/s)",
  rise: "Allowed copper temperature rise (°C)",
  fab: "Fab rules",
  fabs: { generic: "Generic", jlcpcb: "JLCPCB", pcbway: "PCBWay" },
  stackup: "Copper per layer",
  layer: "Layer",
  copper: "Copper (µm)",
};

export function renderEnv(form, body) {
  const env = form.config.environment;
  const row = (label, control) => h("label", { class: "row" }, h("span", { class: "lbl" }, label), control);
  const f = (key, type, extra = {}) =>
    field(form, { type, path: ["environment", key], state: env[key], errorPath: P.env(key), ...extra });
  const forced = (form.getDeclared(["environment", "airflow"]) ?? env.airflow.value) === "forced";
  const speed = f("air_speed_ms", "number", { min: 0, disabled: !forced });
  const air = f("airflow", "select", { options: [["natural", STRINGS.natural], ["forced", STRINGS.forced]] });
  air.querySelector("select").addEventListener("change", (e) => {
    speed.querySelector("input").disabled = e.target.value !== "forced";
  });
  body.append(
    row(STRINGS.ambient, f("ambient_c", "number")),
    row(STRINGS.airflow, air),
    row(STRINGS.speed, speed),
    row(STRINGS.rise, f("copper_rise_c", "number", { min: 0 })),
    row(STRINGS.fab, f("fab", "select", { options: Object.entries(STRINGS.fabs) })),
    h("h3", {}, STRINGS.stackup),
    h("table", { class: "grid" },
      h("thead", {}, h("tr", {}, h("th", {}, STRINGS.layer), h("th", {}, STRINGS.copper))),
      h("tbody", {}, form.config.stackup.map((s) => h("tr", {}, h("td", {}, s.layer),
        h("td", {}, field(form, { type: "number", path: ["environment", "copper_um", s.layer], state: s.copper_um,
          min: 1, errorPath: `environment.copper_um.${s.layer}` })))))),
  );
}
