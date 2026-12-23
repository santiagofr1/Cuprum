<script lang="ts">
  // Under the board: the colour scale of the map on it, or those of the two views, and how to change them.
  import { PALETTE_NAMES, middle, type Bar, type Choice, type Palette } from "../../scales/logic";
  import { scales } from "../../scales/store.svelte";

  const STRINGS = {
    min: "Min", max: "Max", auto: "auto", scale: "Scale", lin: "Linear", log: "Log", palette: "Palette",
    hide: "Hide out of range", reset: "Reset",
    palettes: { default: "default", inferno: "inferno", viridis: "viridis", cividis: "cividis" },
    old: "This run kept no values of the map: run the checks again to change its scale.",
    logNote: "log scale", hidden: "out of range hidden",
  };

  let { bars, note = "", readonly = false, id = "colorbar" }: {
    bars: { title: string; bar: Bar }[]; note?: string; readonly?: boolean; id?: string;
  } = $props();

  const gradient = (stops: unknown[]) =>
    (stops as [number, string][]).map(([p, c]) => `${c} ${Math.round(p * 100)}%`).join(", ");
  const value = (v: number, unit: string) => `${+v.toPrecision(4)} ${unit}`;
  const set = (bar: Bar, change: Choice) => scales.set(bar.ids, { ...bar.choice, ...change });

  function end(bar: Bar, key: "min" | "max", text: string) {
    const v = Number(text);
    set(bar, { [key]: text.trim() && Number.isFinite(v) ? v : undefined });
  }
</script>

<div {id} class="colorbar">
  {#if note}<div class="note">{note}</div>{/if}
  {#each bars as { title, bar }, i (i)}
    <div class="muted label">
      {title ? `${title}: ` : ""}{bar.bar.label}{bar.log ? ` · ${STRINGS.logNote}` : ""}{bar.choice.palette && bar.choice.palette !== "default" ? ` · ${bar.choice.palette}` : ""}{bar.hide ? ` · ${STRINGS.hidden}` : ""}
    </div>
    <div class="grad" style:background="linear-gradient(to right, {gradient(bar.bar.stops)})"></div>
    <div class="ends mono">
      <span>{value(bar.bar.min, bar.bar.unit)}</span>
      {#if bar.log}<span class="muted">{value(middle(bar.bar, true), bar.bar.unit)}</span>{/if}
      <span>{value(bar.bar.max, bar.bar.unit)}</span>
    </div>
    {#if !readonly}
    <fieldset class="controls" data-scale={i} disabled={!bar.adjustable} title={bar.adjustable ? undefined : STRINGS.old}>
      <label>{STRINGS.min}
        <input type="number" step="any" data-scale-min placeholder={STRINGS.auto} value={bar.choice.min ?? ""}
          onchange={(e) => end(bar, "min", e.currentTarget.value)} />
      </label>
      <label>{STRINGS.max}
        <input type="number" step="any" data-scale-max placeholder={STRINGS.auto} value={bar.choice.max ?? ""}
          onchange={(e) => end(bar, "max", e.currentTarget.value)} />
      </label>
      <label>{STRINGS.scale}
        <select data-scale-kind value={bar.choice.log ? "log" : "lin"}
          onchange={(e) => set(bar, { log: e.currentTarget.value === "log" || undefined })}>
          <option value="lin">{STRINGS.lin}</option>
          <option value="log" disabled={!(bar.auto.max > 0)}>{STRINGS.log}</option>
        </select>
      </label>
      <label>{STRINGS.palette}
        <select data-scale-palette value={bar.choice.palette ?? "default"}
          onchange={(e) => set(bar, { palette: e.currentTarget.value as Palette })}>
          {#each PALETTE_NAMES as p (p)}<option value={p}>{STRINGS.palettes[p]}</option>{/each}
        </select>
      </label>
      <label><input type="checkbox" data-scale-hide checked={!!bar.choice.hide}
        onchange={(e) => set(bar, { hide: e.currentTarget.checked || undefined })} />{STRINGS.hide}</label>
      <button type="button" data-scale-reset onclick={() => scales.set(bar.ids, {})}>{STRINGS.reset}</button>
    </fieldset>
    {#if !bar.adjustable}<div class="muted reason">{STRINGS.old}</div>
    {:else if bar.problem}<div class="problem">{bar.problem}</div>{/if}
    {/if}
  {/each}
</div>

<style>
  .colorbar { background: var(--panel-2); border-top: 1px solid var(--line); font-size: 12px; min-width: 0; max-height: 40vh; overflow: auto; }
  .colorbar:empty { border: 0; }
  .note, .label, .reason, .problem { padding: 4px 12px 2px; overflow-wrap: anywhere; }
  .problem { color: var(--warn); }
  .grad { height: 10px; margin: 0 12px; border-radius: 3px; }
  .ends { display: flex; justify-content: space-between; gap: 8px; padding: 2px 12px 4px; }
  .controls { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; margin: 0; padding: 0 12px 4px; border: 0; min-width: 0; }
  .controls:disabled { opacity: .5; }
  label { display: flex; align-items: center; gap: 4px; min-height: var(--target); }
  input[type="number"] { width: 68px; }
  input[type="number"], select { min-height: var(--target); padding: 4px 8px; background: var(--bg); color: var(--text);
    border: 1px solid var(--line); border-radius: 6px; font: inherit; }
</style>
