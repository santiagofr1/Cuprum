<script lang="ts">
  // Ambient temperature, airflow, copper rise, fab, the routing and return current limits, the worst case and the copper of each layer.
  import { onMount } from "svelte";
  import { getPath, P } from "../../settings/draft";
  import { settings } from "../../settings/store.svelte";
  import { thermalScenarios, type Scenario } from "../../settings/thermal";
  import { lastRun } from "../../settings/lastrun";
  import Field from "./Field.svelte";
  import Measurements from "./Measurements.svelte";

  const STRINGS = {
    ambient: "Ambient temperature (°C)",
    airflow: "Airflow",
    airflows: { natural: "Natural", forced: "Forced" },
    speed: "Air speed (m/s)",
    rise: "Allowed copper temperature rise (°C)",
    fab: "Fab rules",
    fabs: { generic: "Generic", jlcpcb: "JLCPCB", pcbway: "PCBWay" },
    assembly: "Board for voltage clearance",
    assemblies: { bare: "Bare board", assembled: "Assembled, no coating", assembled_coated: "Assembled, conformal coating" },
    routing: "Routing of fast nets",
    routingNote: "Limits of the reference plane, stub and differential pair checks. The defaults are Cuprum's own choice.",
    planeEdge: "Least distance to the plane edge (mm)",
    stitch: "Farthest stitching via or capacitor (mm)",
    stub: "Longest stub (mm)",
    mismatch: "Pair length difference (mm)",
    uncoupled: "Pair uncoupled length (mm)",
    returns: "Return current under sensing",
    returnsNote: "Where the power returns against the analog nets and their parts. DC only. The defaults are Cuprum's own choice.",
    senseArea: "Sensing area margin (mm)",
    returnMv: "Largest offset between sensing grounds (mV)",
    returnPct: "Largest offset, of the smallest shunt signal (%)",
    corners: "Worst case",
    cornersNote: "The checks that depend on these values run twice, with the normal values and with these. The result is the worse one.",
    thinner: "Copper thinner by (%)",
    hottest: "Highest ambient (°C)",
    factor: "Currents multiplied by",
    rho: "Copper resistivity multiplied by",
    stackup: "Copper per layer",
    layer: "Layer",
    copper: "Copper (µm)",
    calibration: "Thermal calibration",
    calibrationNote: "1 and 0.9 are the textbook values. cuprum calibrate fits them to the measurements below and writes where they come from.",
    factorConvection: "Convection factor",
    emissivity: "Emissivity",
    origin: "Where they come from",
    model: "Convection model",
    modelNatural: "natural: top h = 1.32 (ΔT/L)^0.25, bottom half of it, plus radiation (ε 0.9), each cell at its own temperature",
    modelForced: "forced: h = 3.9 √(v / L) on both faces (L = board length along x), plus radiation of each cell at its own temperature",
    hLast: (m: string, top: string, bottom: string) =>
      `Last run (${m}): top ${top} W/m²K, bottom ${bottom} W/m²K, radiation included`,
  };

  const env = $derived(settings.config!.environment);
  const corners = $derived(settings.config!.corners);
  const airflow = $derived(getPath(settings.draft, ["environment", "airflow"]) ?? env.airflow.value);
  const speed = $derived(getPath(settings.draft, ["environment", "air_speed_ms"]) ?? env.air_speed_ms.value);
  const forced = $derived(airflow === "forced");

  const ROWS = [
    ["ambient_c", STRINGS.ambient], ["airflow", STRINGS.airflow], ["air_speed_ms", STRINGS.speed],
    ["copper_rise_c", STRINGS.rise], ["fab", STRINGS.fab], ["assembly", STRINGS.assembly],
  ] as const;
  const ROUTING = [
    ["plane_edge_mm", STRINGS.planeEdge], ["stitch_mm", STRINGS.stitch], ["stub_mm", STRINGS.stub],
    ["pair_mismatch_mm", STRINGS.mismatch], ["pair_uncoupled_mm", STRINGS.uncoupled],
  ] as const;
  const RETURN = [
    ["sense_area_mm", STRINGS.senseArea], ["return_offset_mv", STRINGS.returnMv], ["return_offset_pct", STRINGS.returnPct],
  ] as const;
  const CORNERS = [
    ["copper_tolerance_pct", STRINGS.thinner], ["ambient_max_c", STRINGS.hottest],
    ["current_factor", STRINGS.factor], ["resistivity_factor", STRINGS.rho],
  ] as const;

  const CALIBRATION = [
    ["convection_factor", STRINGS.factorConvection], ["emissivity", STRINGS.emissivity], ["calibration_source", STRINGS.origin],
  ] as const;

  let h = $state.raw<Scenario["h"]>();
  onMount(() => {
    void lastRun().then((run) => (h = Object.values(thermalScenarios(run) ?? {})[0]?.h));
  });
</script>

{#each ROWS as [key, label] (key)}
  <div class="row">
    <span class="lbl">{label}</span>
    <Field table="TomlEnvironment" {key} {label} path={["environment", key]} state={env[key]} errorPath={P.env(key)}
      disabled={key === "air_speed_ms" && !forced} choices={key === "airflow" ? STRINGS.airflows : key === "assembly" ? STRINGS.assemblies : STRINGS.fabs} />
  </div>
{/each}
<p class="muted small" id="convection-model">
  {STRINGS.model}: {forced && Number(speed) > 0 ? STRINGS.modelForced : STRINGS.modelNatural}
</p>
<p class="muted small" id="convection-last">{h ? STRINGS.hLast(h.model, h.top.toFixed(1), h.bottom.toFixed(1)) : ""}</p>
<h3>{STRINGS.calibration}</h3>
<p class="muted small">{STRINGS.calibrationNote}</p>
{#each CALIBRATION as [key, label] (key)}
  <div class="row">
    <span class="lbl">{label}</span>
    <Field table="TomlEnvironment" {key} {label} path={["environment", key]} state={env[key]} errorPath={P.env(key)} />
  </div>
{/each}
<Measurements />
<h3>{STRINGS.routing}</h3>
<p class="muted small">{STRINGS.routingNote}</p>
{#each ROUTING as [key, label] (key)}
  <div class="row">
    <span class="lbl">{label}</span>
    <Field table="TomlEnvironment" {key} {label} path={["environment", key]} state={env[key]} errorPath={P.env(key)} />
  </div>
{/each}
<h3>{STRINGS.returns}</h3>
<p class="muted small">{STRINGS.returnsNote}</p>
{#each RETURN as [key, label] (key)}
  <div class="row">
    <span class="lbl">{label}</span>
    <Field table="TomlEnvironment" {key} {label} path={["environment", key]} state={env[key]} errorPath={P.env(key)} />
  </div>
{/each}
<h3>{STRINGS.corners}</h3>
<p class="muted small">{STRINGS.cornersNote}</p>
{#each CORNERS as [key, label] (key)}
  <div class="row">
    <span class="lbl">{label}</span>
    <Field table="TomlCorners" {key} {label} path={["corners", key]} state={corners[key]} errorPath={P.corner(key)} />
  </div>
{/each}
<h3>{STRINGS.stackup}</h3>
<table class="grid">
  <thead><tr><th>{STRINGS.layer}</th><th>{STRINGS.copper}</th></tr></thead>
  <tbody>
    {#each settings.config!.stackup as s (s.layer)}
      <tr>
        <td class="mono">{s.layer}</td>
        <td><Field table="TomlEnvironment" key="copper_um" label="{STRINGS.copper} {s.layer}"
          path={["environment", "copper_um", s.layer]} state={s.copper_um} errorPath={P.env(`copper_um.${s.layer}`)} /></td>
      </tr>
    {/each}
  </tbody>
</table>
