<script lang="ts">
  // Parts that can heat the board, with power, heatsink (and its data), theta_jb and Tmax.
  import { onMount, untrack } from "svelte";
  import { SvelteMap } from "svelte/reactivity";
  import * as api from "../../api/client";
  import type { components } from "../../api/schema";
  import { getPath, P } from "../../settings/draft";
  import type { Cell, TextCell } from "../../settings/grid";
  import { lastRun } from "../../settings/lastrun";
  import { spec } from "../../settings/schema";
  import { settings } from "../../settings/store.svelte";
  import { boardTemp, junctionTemp, sinkRows, thermalScenarios, type Run } from "../../settings/thermal";
  import DataGrid from "./DataGrid.svelte";
  import Field from "./Field.svelte";
  import HeatsinkEditor from "./HeatsinkEditor.svelte";
  import HiddenMarks from "./HiddenMarks.svelte";
  import SoaEditor from "./SoaEditor.svelte";

  const STRINGS = {
    title: "Parts",
    ref: "Part",
    power: "P (W)",
    heatsink: "Heatsink",
    theta: "θjb",
    case: "θjc",
    caseWhy: "optional: with θjb, the two-resistor model sends part of the heat to the air from the top of the case",
    tmax: "Tmax",
    none: "No candidate parts",
    toggle: "θ",
    toggleTitle: "Heatsink: thermal resistances from the junction to the air",
    ratings: "Rating",
    ratingsTitle: "Rated voltage and power of the part, and where they come from",
    vRated: "Rated voltage (V)",
    pRated: "Rated power (W)",
    importButton: "Import from datasheets",
    importTitle: "Ratings from datasheets/extracted (kicad-happy), written to cuprum.toml as proposed",
    saveFirst: "Save or discard your changes first",
    importFailed: (why: string) => `Could not import: ${why}`,
    soa: "SOA",
    soaTitle: "DC safe operating area from the datasheet: points of V and A (log-log line between them)",
    board: "T °C",
    boardColumn: "Temperature in the last run: of the board under the part, or the junction (Tj) of a part on a heatsink",
    boardTip: (t: number, s: string) => `Board temperature under the part in the last run (scenario ${s}); ${t.toFixed(1)} °C`,
    tj: (t: string) => `Tj ${t}`,
    tjTip: (r: { sink: string; scenario: string; t_junction?: number | null; t_case: number; t_sink: number; t_max: number }) =>
      `Junction temperature on heatsink '${r.sink}' in the last run (scenario ${r.scenario}): ${r.t_junction!.toFixed(1)} °C; ` +
      `case ${r.t_case.toFixed(1)} °C, heatsink ${r.t_sink.toFixed(1)} °C; limit ${r.t_max} °C`,
    tjMissing: (r: { scenario: string; missing: string[] }) =>
      `Junction temperature not computed in the last run (scenario ${r.scenario}): missing ${r.missing.join("; ")}`,
  };

  type PartRow = components["schemas"]["PartRow"];
  const parts = $derived(settings.config!.parts);
  const mounted = (p: PartRow) => (getPath(settings.draft, ["parts", p.ref, "heatsink"]) ?? p.heatsink.value) === true;
  const sinkOf = (p: PartRow) => (getPath(settings.draft, ["parts", p.ref, "sink"]) as string | undefined) || p.ref;
  const incomplete = (p: PartRow) => [
    getPath(settings.draft, ["parts", p.ref, "theta_jc"]) ?? p.theta_jc.value,
    getPath(settings.draft, ["parts", p.ref, "theta_cs"]) ?? p.theta_cs.value,
    getPath(settings.draft, ["heatsinks", sinkOf(p), "theta_sa"]),
  ].some((v) => v === null || v === undefined);

  // θjc goes with θjb (the two-resistor model): shown once there is one of the two, for a part without heatsink
  const twoResistor = (p: PartRow) => !mounted(p) && (Number(getPath(settings.draft, ["parts", p.ref, "theta_jb"]) ?? p.theta_jb.value) > 0
    || (getPath(settings.draft, ["parts", p.ref, "theta_jc"]) ?? p.theta_jc.value) !== null);

  // the heatsink rows that are open: at first those with data missing, then as the person (or an error) left them
  const COLUMNS = [
    { key: "name", label: STRINGS.ref }, { key: "power_w", label: STRINGS.power }, { key: "heatsink", label: STRINGS.heatsink },
    { key: "theta_jb", label: STRINGS.theta }, { key: "t_max_c", label: STRINGS.tmax },
    { key: "temp", label: STRINGS.board, title: STRINGS.boardColumn },
  ];
  const byRef = $derived(new Map(parts.map((p) => [p.ref, p])));
  const rows = $derived(parts.map((p) => p.ref));

  const hsOpen = new SvelteMap<string, boolean>(untrack(() => parts.map((p) => [p.ref, incomplete(p)])));
  const soaOpen = new SvelteMap<string, boolean>();
  const rated = (p: PartRow) => ["v_rated", "p_rated_w"].some((k) => getPath(settings.draft, ["parts", p.ref, k]) !== undefined);
  // open where cuprum.toml says a rating: what was imported is there to be confirmed
  const ratingOpen = new SvelteMap<string, boolean>(untrack(() => parts.map((p) => [p.ref, rated(p)])));
  const citations = (ref: string) => Object.entries((getPath(settings.draft, ["parts", ref, "cite"]) ?? {}) as Record<string, string>);

  let report = $state("");
  let importing = $state(false);

  async function importDatasheets() {
    importing = true;
    try {
      const result = await api.importDatasheets();
      await settings.load();
      for (const p of settings.config!.parts) if (rated(p)) ratingOpen.set(p.ref, true);
      report = result.report;
    } catch (e) {
      report = STRINGS.importFailed((e as Error).message);
    }
    importing = false;
  }
  let selected = $state("");

  $effect(() => {
    const errors = settings.errors;
    untrack(() => {
      for (const p of parts) {
        const fields = [P.part(p.ref, "theta_jc"), P.part(p.ref, "theta_cs"), P.part(p.ref, "sink"),
          P.heatsink(sinkOf(p), "theta_sa")];
        if (errors.some((e) => fields.includes(e.path))) hsOpen.set(p.ref, true);
        if (errors.some((e) => e.path.startsWith(P.part(p.ref, "soa")))) soaOpen.set(p.ref, true);
      }
    });
  });

  let run = $state.raw<Run | null>(null);
  onMount(() => {
    void lastRun().then((r) => (run = r));
  });
  const temps = $derived.by(() => {
    const scenarios = thermalScenarios(run), sinks = sinkRows(run);
    return new Map<string, TextCell>(parts.map((p) => {
      const j = junctionTemp(sinks, p.ref);
      if (j) {
        const known = typeof j.t_junction === "number";
        return [p.ref, { text: STRINGS.tj(known ? j.t_junction!.toFixed(1) : "?"), title: known ? STRINGS.tjTip(j) : STRINGS.tjMissing(j),
          sort: j.t_junction }];
      }
      const b = boardTemp(scenarios, p.ref);
      return [p.ref, b ? { text: b.t.toFixed(1), title: STRINGS.boardTip(b.t, b.scenario), sort: b.t } : { text: "", title: "" }];
    }));
  });

  function cell(ref: string, key: string): Cell {
    const p = byRef.get(ref);
    if (key === "temp") return temps.get(ref) ?? { text: "" };
    if (key === "name" || !p) return { text: ref };
    const info = spec("TomlPartSettings", key);
    return {
      type: info.type === "boolean" ? { kind: "boolean" } : { ...info, kind: "number" },
      path: ["parts", ref, key], state: p[key as "power_w" | "heatsink" | "theta_jb" | "t_max_c"],
      errorPath: P.part(ref, key), help: info.description,
      onchange: key === "heatsink" ? () => hsOpen.set(ref, mounted(p) && incomplete(p)) : undefined,
    };
  }

  function select(ref: string) {
    selected = ref;
    settings.drawing?.selectFootprint(ref);
  }
</script>

<div class="row">
  <button type="button" id="import-datasheets" title={settings.dirty ? STRINGS.saveFirst : STRINGS.importTitle}
    disabled={settings.dirty || importing} onclick={importDatasheets}>{STRINGS.importButton}</button>
</div>
{#if report}<pre class="import-report small" role="status">{report}</pre>{/if}

<DataGrid name="parts" label={STRINGS.title} columns={COLUMNS} {rows} {cell} empty={STRINGS.none}
  rowClass={(ref) => selected === ref && "sel"} rowAttrs={(ref) => ({ "data-ref": ref })} onrow={select}>
  {#snippet first(ref)}
    {const p = $derived(byRef.get(ref)!)}
    <button type="button" tabindex="-1" class="rowname mono" title={p.why_candidate}>{ref}</button>
    <div class="muted small val" title={p.value}>{p.value}</div>
    {#if p.role === "transistor"}
      <button type="button" tabindex="-1" class="soa-toggle" title={STRINGS.soaTitle} aria-expanded={!!soaOpen.get(ref)}
        onclick={(e) => { e.stopPropagation(); soaOpen.set(ref, !soaOpen.get(ref)); }}>{STRINGS.soa}</button>
    {/if}
    <button type="button" tabindex="-1" class="rating-toggle" title={STRINGS.ratingsTitle}
      aria-label="{STRINGS.ratingsTitle} {ref}" aria-expanded={!!ratingOpen.get(ref)}
      onclick={(e) => { e.stopPropagation(); ratingOpen.set(ref, !ratingOpen.get(ref)); }}>{STRINGS.ratings}</button>
  {/snippet}
  {#snippet extra(ref, key)}
    {#if key === "theta_jb" && twoResistor(byRef.get(ref)!)}
      {const p = $derived(byRef.get(ref)!)}
      <div class="jc">
        <span class="muted small">{STRINGS.case}</span>
        <Field table="TomlPartSettings" key="theta_jc" label="{STRINGS.case} {ref}" path={["parts", ref, "theta_jc"]}
          errorPath={P.part(ref, "theta_jc")}
          state={p.theta_jc.value === null ? { value: null, source: "default", why: STRINGS.caseWhy, keep: true } : p.theta_jc} />
      </div>
    {/if}
    {#if key === "heatsink" && mounted(byRef.get(ref)!)}
      <button type="button" tabindex="-1" class="hs-toggle" title={STRINGS.toggleTitle} aria-label="{STRINGS.toggleTitle} {ref}"
        aria-expanded={!!hsOpen.get(ref)}
        onclick={(e) => { e.stopPropagation(); hsOpen.set(ref, !hsOpen.get(ref)); }}>{STRINGS.toggle}</button>
    {/if}
  {/snippet}
  {#snippet detail(ref)}
    {const p = $derived(byRef.get(ref)!)}
    <!-- proposed values with no column of their own, under the part so they do not widen one -->
    <tr class="marks-row"><td colspan={COLUMNS.length}><HiddenMarks table={["parts", ref]} keys={["sense_ref", "soa", "height_mm"]} /></td></tr>
    <tr class="hs-detail" data-hs={ref} hidden={!(mounted(p) && hsOpen.get(ref))}>
      <td colspan={COLUMNS.length}><HeatsinkEditor part={p} mounted={mounted(p)} /></td>
    </tr>
    <tr class="rating-detail" data-rating={ref} hidden={!ratingOpen.get(ref)}>
      <td colspan={COLUMNS.length}>
        {#each [["v_rated", STRINGS.vRated, p.rated_volts], ["p_rated_w", STRINGS.pRated, p.rated_watts]] as const as [key, label, state] (key)}
          <div class="row">
            <span class="lbl">{label}</span>
            <Field table="TomlPartSettings" {key} label="{label} {ref}" path={["parts", ref, key]} {state} errorPath={P.part(ref, key)} />
          </div>
        {/each}
        {#each citations(ref) as [key, text] (key)}
          <div class="muted small cite"><span class="mono">{key}</span>: {text}</div>
        {/each}
      </td>
    </tr>
    {#if p.role === "transistor"}
      <tr class="soa-detail" hidden={!soaOpen.get(ref)}>
        <td colspan={COLUMNS.length}>{#key settings.config}<SoaEditor {ref} soa={p.soa} />{/key}</td>
      </tr>
    {/if}
  {/snippet}
</DataGrid>

<style>
  .import-report { white-space: pre-wrap; overflow-wrap: anywhere; }
  .cite { overflow-wrap: anywhere; }
</style>
