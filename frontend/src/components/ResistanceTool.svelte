<script lang="ts">
  // Point to point resistance: two ends, clicked on the board or typed, 1 A between them (POST /api/resistance).
  import { onDestroy, untrack } from "svelte";
  import * as api from "../api/client";
  import type { components } from "../api/schema";
  import type { BoardDrawing } from "../board/drawing";
  import type { ClickInfo } from "../board/types";

  const STRINGS = {
    open: "Resistance",
    title: "Point to point resistance",
    hint: "Click two pads or points of one net, or type them (REF.NUM or x,y,layer).",
    measure: "Measure",
    clear: "Clear",
    close: "Close",
    solving: "Solving…",
    map: "Map",
    value: (ohms: number) => `${+(ohms * 1000).toPrecision(4)} mΩ`,
    drop: (ohms: number, net: string) => `${+(ohms * 1000).toPrecision(4)} mV of drop at 1 A on ${net}`,
  };

  let { drawing }: { drawing: BoardDrawing } = $props();

  type Result = components["schemas"]["Resistance"];
  let open = $state(false);
  let ends = $state(["", ""]);
  let result = $state.raw<Result | null>(null);
  let solving = $state(false);
  let error = $state("");
  let shown = $state("density");
  let next = 0;
  let seq = 0;
  const overlays = new Set<string>();

  const bar = $derived(result?.maps.find((m) => m.id === shown)?.colorbar);
  const kinds = $derived([...new Map(result?.maps.map((m) => [m.id, m.title]))]);

  // drop the result and what it drew
  function forget() {
    seq++;
    result = null;
    solving = false;
    error = "";
    for (const name of overlays) drawing.clearOverlay(name);
    overlays.clear();
    drawing.clearMark("res-a");
    drawing.clearMark("res-b");
  }

  function clear() {
    forget();
    ends = ["", ""];
    next = 0;
  }

  function start() {
    open = true;
    drawing.setTool(pick);
  }

  function close() {
    if (!open) return;
    clear();
    open = false;
    if (drawing.activeTool === pick) drawing.setTool(null);
  }

  // a click fills the end that is due: A, then B, then a new measurement
  function pick(info: ClickInfo) {
    if (info.kind === "none") return;
    if (next === 0 && result) clear();
    forget();
    ends[next] = info.kind === "pad" ? info.pad! : `${info.x},${info.y},${info.layer}`;
    drawing.mark(`res-${"ab"[next]}`, info.x, info.y, next ? "out" : "in", 0.6);
    next = 1 - next;
    void measure();
  }

  async function measure() {
    const [a, b] = ends.map((e) => e.trim());
    if (!a || !b) return;
    forget();
    const mine = seq;
    solving = true;
    try {
      const data = await api.resistance(a, b);
      if (mine !== seq) return; // cleared or asked again meanwhile
      result = data;
      next = 0;
      paint();
    } catch (e) {
      if (mine === seq) error = (e as Error).message;
    } finally {
      if (mine === seq) solving = false;
    }
  }

  function paint() {
    if (!result) return;
    for (const m of result.maps.filter((m) => m.id === shown)) {
      const name = `resistance:${m.layer}`;
      overlays.add(name);
      drawing.setOverlay(name, { image: `data:image/png;base64,${m.png_base64}`, bbox: m.bbox as [number, number, number, number] },
        m.layer);
    }
    drawing.mark("res-a", result.a.x, result.a.y, "in", 0.6);
    drawing.mark("res-b", result.b.x, result.b.y, "out", 0.6);
  }

  // another tool took the clicks
  $effect(() => {
    const d = drawing;
    const taken = (e: Event) => {
      const fn = (e as CustomEvent).detail;
      if (fn && fn !== pick) untrack(close);
    };
    d.addEventListener("tool", taken);
    return () => d.removeEventListener("tool", taken);
  });

  // another board, or this one read again: the old numbers do not hold
  $effect(() => {
    const d = drawing;
    const again = () => untrack(close);
    d.addEventListener("board", again);
    return () => d.removeEventListener("board", again);
  });
  onDestroy(close);
</script>

<button type="button" id="res-open" class={{ on: open }} aria-pressed={open} onclick={() => (open ? close() : start())}>{STRINGS.open}</button>

{#if open}
  <div class="res-panel" role="group" aria-label={STRINGS.title}>
    <h3>{STRINGS.title}</h3>
    <p class="muted small">{STRINGS.hint}</p>
    {#each ["a", "b"] as id, i (id)}
      <label>{id.toUpperCase()}
        <input id="res-{id}" spellcheck="false" autocomplete="off" bind:value={ends[i]} oninput={forget}
          onchange={() => measure()} onfocus={() => (next = i)} />
      </label>
    {/each}
    <div class="btns">
      <button type="button" id="res-measure" onclick={() => measure()}>{STRINGS.measure}</button>
      <button type="button" id="res-clear" onclick={clear}>{STRINGS.clear}</button>
      <button type="button" id="res-close" onclick={close}>{STRINGS.close}</button>
    </div>
    <div id="res-out" role="status">
      {#if solving}<p class="muted">{STRINGS.solving}</p>{/if}
      {#if error}<p class="err" id="res-error">{error}</p>{/if}
      {#if result && bar}
        <div class="value mono" id="res-value">{STRINGS.value(result.ohms)}</div>
        <div class="muted small" id="res-drop">{STRINGS.drop(result.ohms, result.net)}</div>
        <label>{STRINGS.map}
          <select id="res-map" bind:value={shown} onchange={paint}>
            {#each kinds as [id, title] (id)}<option value={id}>{title}</option>{/each}
          </select>
        </label>
        <div class="muted small">{bar.label}</div>
        <div class="grad" style:background="linear-gradient(to right, {(bar.stops as [number, string][]).map(([p, c]) => `${c} ${p * 100}%`).join(", ")})"></div>
        <div class="ends small">
          <span>{+bar.min.toPrecision(3)} {bar.unit}</span><span>{+bar.max.toPrecision(3)} {bar.unit}</span>
        </div>
      {/if}
    </div>
  </div>
{/if}

<style>
  .on { border-color: var(--accent); color: var(--accent); }
  .res-panel {
    position: absolute; top: 52px; right: 0; width: 260px; max-height: 60vh; overflow: auto; z-index: 5;
    display: flex; flex-direction: column; gap: 8px; padding: 12px;
    background: var(--panel); border: 1px solid var(--line); border-radius: 8px;
  }
  h3 { font-size: 13px; }
  .small { font-size: 12px; }
  label { display: flex; align-items: center; gap: 8px; }
  input, select { flex: 1; min-width: 0; min-height: var(--target); padding: 4px 8px; background: var(--bg); color: var(--text);
    border: 1px solid var(--line); border-radius: 6px; font: inherit; }
  .btns { display: flex; gap: 8px; }
  .value { font-size: 20px; }
  .err { color: var(--fail); }
  .grad { height: 10px; border-radius: 3px; }
  .ends { display: flex; justify-content: space-between; }
</style>
