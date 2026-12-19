// Environment tab: ambient temperature, airflow, copper rise, fab, and the read-only stackup.
import { field, h, P } from "./form_common.js";
import { lastThermal } from "./form_thermal.js";

const STRINGS = {
  ambient: "Ambient temperature (°C)",
  airflow: "Airflow",
  natural: "Natural",
  forced: "Forced",
  speed: "Air speed (m/s)",
  rise: "Allowed copper temperature rise (°C)",
  fab: "Fab rules",
  fabs: { generic: "Generic", jlcpcb: "JLCPCB", pcbway: "PCBWay" },
  corners: "Worst case",
  cornersNote: "The checks that depend on these values run twice, with the normal values and with these. The result is the worse one.",
  thinner: "Copper thinner by (%)",
  hottest: "Highest ambient (°C)",
  factor: "Currents multiplied by",
  rho: "Copper resistivity multiplied by",
  stackup: "Copper per layer",
  layer: "Layer",
  copper: "Copper (µm)",
  model: "Convection model",
  modelNatural: "natural: top h = 1.32 (ΔT/L)^0.25, bottom half of it, plus radiation (ε 0.9)",
  modelForced: "forced: h = 3.9 √(v / L) on both faces (L = board length along x), plus radiation",
  hLast: (m, top, bottom) => `Last run (${m}): top ${top} W/m²K, bottom ${bottom} W/m²K, radiation included`,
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
  const corner = (key, extra = {}) =>
    field(form, { type: "number", path: ["corners", key], state: form.config.corners[key], errorPath: `corners.${key}`, ...extra });
  const model = h("div", { class: "muted small", id: "convection-model" });
  const setModel = () => {
    const f = air.querySelector("select").value === "forced" && Number(speed.querySelector("input").value) > 0;
    model.textContent = `${STRINGS.model}: ${f ? STRINGS.modelForced : STRINGS.modelNatural}`;
  };
  air.querySelector("select").addEventListener("change", setModel);
  speed.querySelector("input").addEventListener("input", setModel);
  const last = h("div", { class: "muted small", id: "convection-last" });
  body.append(
    row(STRINGS.ambient, f("ambient_c", "number")),
    row(STRINGS.airflow, air),
    row(STRINGS.speed, speed),
    row(STRINGS.rise, f("copper_rise_c", "number", { min: 0 })),
    row(STRINGS.fab, f("fab", "select", { options: Object.entries(STRINGS.fabs) })),
    model, last,
    h("h3", {}, STRINGS.corners), h("p", { class: "muted small" }, STRINGS.cornersNote),
    row(STRINGS.thinner, corner("copper_tolerance_pct", { min: 0, max: 50 })),
    row(STRINGS.hottest, corner("ambient_max_c")),
    row(STRINGS.factor, corner("current_factor", { min: 1, max: 10 })),
    row(STRINGS.rho, corner("resistivity_factor", { min: 1, max: 2 })),
    h("h3", {}, STRINGS.stackup),
    h("table", { class: "grid" },
      h("thead", {}, h("tr", {}, h("th", {}, STRINGS.layer), h("th", {}, STRINGS.copper))),
      h("tbody", {}, form.config.stackup.map((s) => h("tr", {}, h("td", {}, s.layer),
        h("td", {}, field(form, { type: "number", path: ["environment", "copper_um", s.layer], state: s.copper_um,
          min: 1, errorPath: `environment.copper_um.${s.layer}` })))))),
  );
  setModel();
  lastThermal().then((sc) => {
    const first = sc && Object.values(sc)[0];
    if (first && first.h) {
      last.textContent = STRINGS.hLast(first.h.model, first.h.top.toFixed(1), first.h.bottom.toFixed(1));
    }
  });
}
