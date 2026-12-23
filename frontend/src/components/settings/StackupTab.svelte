<script lang="ts">
  // The layers of the board drawn to scale, each value with where it comes from, and the thicknesses of the what-if.
  import { getPath } from "../../settings/draft";
  import { settings } from "../../settings/store.svelte";
  import { review } from "../../review/store.svelte";
  import { changedCount, COPPER_SCALE, crossSection, setThickness, withWhatIf, type Layer, type WhatIf } from "../../stackup/logic";
  import ProvenanceChip from "../ProvenanceChip.svelte";

  const STRINGS = {
    title: "Cross-section",
    drawing: (n: number) => `To scale, but copper is drawn ${n} times thicker. Layers without a thickness are dashed lines.`,
    useBoard: "Use the board's stackup",
    whatIfHint: "What-if: the thicknesses typed here are saved apart, in [what_if] of cuprum.toml. Only a run with the what-if uses them; the board's own results stay as they are.",
    layer: "Layer", type: "Type", thickness: "Thickness", tried: "What-if", material: "Material", er: "εr",
    thermal: "Thermal (W/m·K)", electrical: "Electrical (S/m)",
    run: "Run with the what-if",
    nothing: "Type a thickness first",
    note: "Neither the board file nor cuprum.toml gives conductivities. The solver assumes copper at 1.72e-8 Ω·m and 385 W/(m·K), and dielectrics at 0.3 W/(m·K); it does not use εr.",
    given: "not given",
    input: (name: string, unit: string) => `What-if thickness of ${name} (${unit})`,
  };

  let { onrun }: { onrun: () => void } = $props();

  let unticked = $state(false);
  const whatIf = $derived((getPath(settings.draft, ["what_if"]) ?? {}) as WhatIf);
  const count = $derived(changedCount(whatIf));
  const editing = $derived(unticked || count > 0);
  const layers = $derived(withWhatIf(settings.config!.cross_section, editing ? whatIf : {}));
  const drawing = $derived(crossSection(layers));

  function useBoard(on: boolean) {
    unticked = !on;
    if (on) settings.draft.what_if = {};
  }

  function set(l: Layer, text: string) {
    const v = text.trim() === "" ? null : Number(text);
    if (v !== null && !Number.isFinite(v)) return;
    unticked = true; // the box stays unticked when the last value is erased
    settings.draft.what_if = setThickness(whatIf, l.editable!, l.name, v);
  }

  const figure = (v: number | string | null) => (v === null ? STRINGS.given : typeof v === "number" ? String(+v.toPrecision(4)) : v);
  const kind = (l: Layer) => (l.type === "copper" ? "copper" : l.editable ? "dielectric" : /mask/i.test(l.type) ? "mask" : "other");
  const label = (l: Layer) => `${l.name} · ${figure(l.tried ?? l.thickness.value)}${l.thickness.value === null && l.tried === null ? "" : ` ${l.unit}`}`;
  // a label per layer, never closer than its text is high
  const labels = $derived(drawing.items.reduce<number[]>((out, d) => [...out, Math.max(d.y + d.height / 2, (out.at(-1) ?? -8) + 13)], []));
  const height = $derived(Math.max(drawing.height, (labels.at(-1) ?? 0) + 8));
  const rows = [["material", STRINGS.material], ["epsilon_r", STRINGS.er], ["thermal_w_mk", STRINGS.thermal],
    ["conductivity_s_m", STRINGS.electrical]] as const;
</script>

<h3>{STRINGS.title}</h3>
<p class="muted small" id="stack-scale">{STRINGS.drawing(COPPER_SCALE)}</p>
<svg id="cross-section" viewBox="0 -2 400 {height + 4}" role="img" aria-label={STRINGS.title}>
  {#each drawing.items as d, i (d.layer.name)}
    <rect class={[kind(d.layer), { unknown: !d.toScale, tried: d.layer.tried !== null }]} data-layer={d.layer.name} x="0" y={d.y}
      width="200" height={d.height}><title>{label(d.layer)}</title></rect>
    <line x1="200" y1={d.y + d.height / 2} x2="212" y2={labels[i]} />
    <text x="216" y={labels[i] + 4}>{label(d.layer)}</text>
  {/each}
</svg>

<label class="use">
  <input type="checkbox" id="use-board-stackup" checked={!editing} onchange={(e) => useBoard(e.currentTarget.checked)} />
  {STRINGS.useBoard}
</label>
{#if editing}<p class="muted small" id="what-if-hint">{STRINGS.whatIfHint}</p>{/if}

<div class="scroll">
  <table class="grid" id="stackup-table">
    <thead>
      <tr>
        <th>{STRINGS.layer}</th><th>{STRINGS.type}</th><th>{STRINGS.thickness}</th>
        {#if editing}<th>{STRINGS.tried}</th>{/if}
        {#each rows as [key, title] (key)}<th>{title}</th>{/each}
      </tr>
    </thead>
    <tbody>
      {#each layers as l (l.name)}
        <tr data-layer={l.name}>
          <td class="mono">{l.name}</td>
          <td>{l.type}</td>
          <td class="value">
            <span class="mono">{figure(l.thickness.value)}{l.thickness.value === null ? "" : ` ${l.unit}`}</span>
            <ProvenanceChip source={l.thickness.source} why={l.thickness.why} />
          </td>
          {#if editing}
            <td>
              {#if l.editable}
                <input type="number" step="any" min="0" class="mono" aria-label={STRINGS.input(l.name, l.unit)}
                  value={l.tried ?? ""} oninput={(e) => set(l, e.currentTarget.value)} />
                <span class="muted">{l.unit}</span>
                {#each settings.errorsAt(`what_if.${l.editable}.${l.name}`) as err (err.message)}<p class="err">{err.message}</p>{/each}
              {/if}
            </td>
          {/if}
          {#each rows as [key] (key)}
            <td class="value">
              <span class="mono">{figure(l[key].value)}</span>
              <ProvenanceChip source={l[key].source} why={l[key].why} />
            </td>
          {/each}
        </tr>
      {/each}
    </tbody>
  </table>
</div>
<p class="muted small">{STRINGS.note}</p>
<button type="button" id="run-what-if" disabled={!count || review.running} title={count ? undefined : STRINGS.nothing} onclick={onrun}>
  {STRINGS.run}
</button>

<style>
  svg { width: 100%; max-width: 440px; height: auto; }
  rect { stroke: var(--line); stroke-width: 1; }
  rect.copper { fill: #c87f3a; }
  rect.dielectric { fill: #5d6b3a; }
  rect.mask { fill: #2c6a4f; }
  rect.other { fill: #3a404a; }
  rect.unknown { stroke: var(--muted); stroke-dasharray: 3 2; }
  rect.tried { stroke: var(--whatif); stroke-width: 2; }
  line { stroke: var(--line); }
  text { fill: var(--text); font-size: 11px; font-family: var(--mono, monospace); }
  .use { display: flex; align-items: center; gap: 8px; min-height: var(--target); cursor: pointer; }
  .scroll { overflow-x: auto; }
  .value, td.mono { white-space: nowrap; }
  input[type="number"] { width: 90px; }
</style>
