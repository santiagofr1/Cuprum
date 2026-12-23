<script lang="ts">
  // Under the board: the colour scale of the map on it, or those of the two views.
  import type { components } from "../../api/schema";

  type ColorBar = components["schemas"]["ColorBar"];

  let { bars, note = "" }: { bars: { title: string; bar: ColorBar }[]; note?: string } = $props();

  const gradient = (bar: ColorBar) =>
    (bar.stops as [number, string][]).map(([p, c]) => `${c} ${Math.round(p * 100)}%`).join(", ");
  const value = (v: number, unit: string) => `${+v.toFixed(3)} ${unit}`;
</script>

<div id="colorbar">
  {#if note}<div class="note">{note}</div>{/if}
  {#each bars as { title, bar }, i (i)}
    <div class="muted">{title ? `${title}: ` : ""}{bar.label}</div>
    <div class="grad" style:background="linear-gradient(to right, {gradient(bar)})"></div>
    <div class="ends mono"><span>{value(bar.min, bar.unit)}</span><span>{value(bar.max, bar.unit)}</span></div>
  {/each}
</div>

<style>
  #colorbar { background: var(--panel-2); border-top: 1px solid var(--line); font-size: 12px; min-width: 0; }
  #colorbar:empty { border: 0; }
  #colorbar > div:not(.grad, .ends) { padding: 4px 12px 2px; }
  .grad { height: 10px; margin: 0 12px; border-radius: 3px; }
  .ends { display: flex; justify-content: space-between; padding: 2px 12px 4px; }
</style>
