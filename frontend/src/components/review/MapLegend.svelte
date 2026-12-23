<script lang="ts">
  // Under the board: the colour bar of the map on it.
  import { review } from "../../review/store.svelte";

  const chosen = $derived(review.chosenMap);
  const bar = $derived(chosen?.colorbar ?? null);
  const gradient = $derived((bar?.stops as [number, string][] | undefined)?.map(([p, c]) => `${c} ${Math.round(p * 100)}%`).join(", "));
  const value = (v: number) => `${+v.toFixed(3)} ${bar!.unit}`;
</script>

<div id="colorbar">
  {#if bar}
    <div class="muted">{bar.label}</div>
    <div class="grad" style:background="linear-gradient(to right, {gradient})"></div>
    <div class="ends mono"><span>{value(bar.min)}</span><span>{value(bar.max)}</span></div>
  {/if}
</div>

<style>
  #colorbar { background: var(--panel-2); border-top: 1px solid var(--line); font-size: 12px; min-width: 0; }
  #colorbar:empty { border: 0; }
  #colorbar > :first-child { padding: 4px 12px 2px; }
  .grad { height: 10px; margin: 0 12px; border-radius: 3px; }
  .ends { display: flex; justify-content: space-between; padding: 2px 12px 4px; }
</style>
