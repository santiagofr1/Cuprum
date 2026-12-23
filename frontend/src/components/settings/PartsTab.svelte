<script lang="ts">
  // Parts that can heat the board, with power, heatsink (and its data), theta_jb and Tmax.
  import { onMount, untrack } from "svelte";
  import { SvelteMap } from "svelte/reactivity";
  import type { components } from "../../api/schema";
  import { getPath, P } from "../../settings/draft";
  import { lastRun } from "../../settings/lastrun";
  import { settings } from "../../settings/store.svelte";
  import { boardTemp, junctionTemp, sinkRows, thermalScenarios, type Run } from "../../settings/thermal";
  import Field from "./Field.svelte";
  import HeatsinkEditor from "./HeatsinkEditor.svelte";
  import HiddenMarks from "./HiddenMarks.svelte";
  import SoaEditor from "./SoaEditor.svelte";

  const STRINGS = {
    ref: "Part",
    power: "P (W)",
    heatsink: "Heatsink",
    theta: "θjb",
    tmax: "Tmax",
    none: "No candidate parts",
    toggle: "θ",
    toggleTitle: "Heatsink: thermal resistances from the junction to the air",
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

  // the heatsink rows that are open: at first those with data missing, then as the person (or an error) left them
  const hsOpen = new SvelteMap<string, boolean>(untrack(() => parts.map((p) => [p.ref, incomplete(p)])));
  const soaOpen = new SvelteMap<string, boolean>();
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
    return new Map(parts.map((p) => {
      const j = junctionTemp(sinks, p.ref);
      if (j) {
        const known = typeof j.t_junction === "number";
        return [p.ref, { text: STRINGS.tj(known ? j.t_junction!.toFixed(1) : "?"), title: known ? STRINGS.tjTip(j) : STRINGS.tjMissing(j) }];
      }
      const b = boardTemp(scenarios, p.ref);
      return [p.ref, b ? { text: b.t.toFixed(1), title: STRINGS.boardTip(b.t, b.scenario) } : { text: "", title: "" }];
    }));
  });

  function select(ref: string) {
    selected = ref;
    settings.drawing?.selectFootprint(ref);
  }
</script>

<table class="grid parts">
  <thead>
    <tr>
      <th>{STRINGS.ref}</th><th>{STRINGS.power}</th><th>{STRINGS.heatsink}</th><th>{STRINGS.theta}</th>
      <th>{STRINGS.tmax}</th><th title={STRINGS.boardColumn}>{STRINGS.board}</th>
    </tr>
  </thead>
  <tbody>
    {#each parts as p (p.ref)}
      <tr class={["pick", { sel: selected === p.ref }]} data-ref={p.ref} onclick={() => select(p.ref)}>
        <td class="name">
          <button type="button" class="rowname mono" title={p.why_candidate}>{p.ref}</button>
          <div class="muted small val" title={p.value}>{p.value}</div>
          {#if p.role === "transistor"}
            <button type="button" class="soa-toggle" title={STRINGS.soaTitle} aria-expanded={!!soaOpen.get(p.ref)}
              onclick={(e) => { e.stopPropagation(); soaOpen.set(p.ref, !soaOpen.get(p.ref)); }}>{STRINGS.soa}</button>
          {/if}
        </td>
        <td><Field table="TomlPartSettings" key="power_w" label="{STRINGS.power} {p.ref}" path={["parts", p.ref, "power_w"]}
          state={p.power_w} errorPath={P.part(p.ref, "power_w")} /></td>
        <td class="hs-cell">
          <Field table="TomlPartSettings" key="heatsink" label="{STRINGS.heatsink} {p.ref}" path={["parts", p.ref, "heatsink"]}
            state={p.heatsink} errorPath={P.part(p.ref, "heatsink")}
            oninput={() => hsOpen.set(p.ref, mounted(p) && incomplete(p))} />
          {#if mounted(p)}
            <button type="button" class="hs-toggle" title={STRINGS.toggleTitle} aria-label="{STRINGS.toggleTitle} {p.ref}"
              aria-expanded={!!hsOpen.get(p.ref)}
              onclick={(e) => { e.stopPropagation(); hsOpen.set(p.ref, !hsOpen.get(p.ref)); }}>{STRINGS.toggle}</button>
          {/if}
        </td>
        <td><Field table="TomlPartSettings" key="theta_jb" label="{STRINGS.theta} {p.ref}" path={["parts", p.ref, "theta_jb"]}
          state={p.theta_jb} errorPath={P.part(p.ref, "theta_jb")} /></td>
        <td><Field table="TomlPartSettings" key="t_max_c" label="{STRINGS.tmax} {p.ref}" path={["parts", p.ref, "t_max_c"]}
          state={p.t_max_c} errorPath={P.part(p.ref, "t_max_c")} /></td>
        <td class="temp mono muted" data-ref={p.ref} title={temps.get(p.ref)?.title}>{temps.get(p.ref)?.text}</td>
      </tr>
      <!-- proposed values with no column of their own, under the part so they do not widen one -->
      <tr class="marks-row"><td colspan="6"><HiddenMarks table={["parts", p.ref]} keys={["sense_ref", "soa"]} /></td></tr>
      <tr class="hs-detail" data-hs={p.ref} hidden={!(mounted(p) && hsOpen.get(p.ref))}>
        <td colspan="6"><HeatsinkEditor part={p} mounted={mounted(p)} /></td>
      </tr>
      {#if p.role === "transistor"}
        <tr class="soa-detail" hidden={!soaOpen.get(p.ref)}>
          <td colspan="6">{#key settings.config}<SoaEditor ref={p.ref} soa={p.soa} />{/key}</td>
        </tr>
      {/if}
    {:else}
      <tr><td colspan="6" class="muted">{STRINGS.none}</td></tr>
    {/each}
  </tbody>
</table>
