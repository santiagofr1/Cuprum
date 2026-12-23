<script lang="ts">
  // Over the board in the Compare step: which two runs, which findings and which map. It also puts the markers and, in
  // the split view, the same map of each run on the two boards.
  import { untrack } from "svelte";
  import { mapUrl, type Board } from "../../api/client";
  import type { BoardDrawing } from "../../board/drawing";
  import { putMap } from "../../board/split";
  import type { Marker } from "../../board/types";
  import { FILTERS, runName, type State } from "../../compare/logic";
  import { compare } from "../../compare/store.svelte";
  import WhatIfBanner from "../review/WhatIfBanner.svelte";
  import { mapLabel, place, type GroupMap } from "../../review/logic";
  import type { Look } from "../../scales/logic";

  const STRINGS = {
    before: "Before", now: "Now", filters: "Findings shown", map: "Map", none: "No map", split: "Split view",
    filter: { all: "All", new: "New", fixed: "Fixed", still: "Still" },
    whatIf: (side: string) => `${side} is a what-if run, not the board as it is`,
  };

  let { drawing, second, board }: { drawing: BoardDrawing | null; second: BoardDrawing | null; board: Board | null } = $props();

  const old = $derived(compare.shown[0]);
  const now = $derived(compare.shown[1]);
  const count = (f: (typeof FILTERS)[number]) =>
    f === "all" ? compare.numbered.length : (compare.result?.counts[f] ?? 0);

  // the run of each view and its map: before on the first, now on the second
  function put(d: BoardDrawing | null, run: string | undefined, o: GroupMap | null, look: Look | null) {
    if (!d) return;
    if (!o || !run) return d.clearOverlay("compare");
    putMap(d, "compare", o, o.kind === "svg" ? "" : mapUrl(run, o.id, look), 0.8);
  }

  $effect(() => {
    const d = drawing, o = old, run = compare.result?.before.id, look = compare.views.looks[0];
    untrack(() => put(d, run, o, look));
  });

  $effect(() => {
    const d = second, o = now, run = compare.result?.after.id, look = compare.views.looks[1];
    untrack(() => put(d, run, o, look));
  });

  /** Markers of the findings on show, without those of the state `hidden`. A drawing keeps them for a board yet to come. */
  function markers(d: BoardDrawing, hidden: State | null) {
    const parts = board!.footprints;
    d.setMarkers(compare.visible.flatMap(({ n, finding }): Marker[] => {
      const at = finding.state === hidden ? null : place(finding, parts);
      return at ? [{ id: finding.id, n, severity: finding.severity, state: finding.state, ...at }] : [];
    }), compare.selected);
  }

  // split: the left board is the run before (without what is new), the right one is now (without what is fixed)
  $effect(() => {
    if (drawing && board) markers(drawing, compare.split ? "new" : null);
  });

  $effect(() => {
    if (second && board) markers(second, "fixed");
  });

  const click = (e: Event) => compare.select((e as CustomEvent<{ id: string }>).detail.id);

  $effect(() => {
    const d = second;
    if (!d) return;
    d.addEventListener("marker-click", click);
    return () => d.removeEventListener("marker-click", click);
  });

  // leaving the step: nothing of it stays on the board
  $effect(() => {
    const d = drawing;
    if (!d) return;
    const pad = () => (compare.selected = null);
    d.addEventListener("marker-click", click);
    d.addEventListener("pad-click", pad);
    return () => {
      d.removeEventListener("marker-click", click);
      d.removeEventListener("pad-click", pad);
      d.clearOverlay("compare");
      d.setMarkers([]);
      d.clearMarks();
      d.clearSelection();
      compare.selected = null;
    };
  });
</script>

<div class="comparebar">
  {#if compare.result}
    {#each [[STRINGS.before, compare.result.before], [STRINGS.now, compare.result.after]] as const as [side, run] (side)}
      {#if run.what_if}<WhatIfBanner title={STRINGS.whatIf(side)} changes={run.what_if.changes} />{/if}
    {/each}
    <label class="pick">{STRINGS.before}
      <select id="run-before" value={compare.result.before.id} onchange={(e) => compare.choose("before", e.currentTarget.value)}>
        {#each compare.runs as r (r.id)}<option value={r.id}>{runName(r)}</option>{/each}
      </select>
    </label>
    <span class="arrow" aria-hidden="true">→</span>
    <label class="pick">{STRINGS.now}
      <select id="run-after" value={compare.result.after.id} onchange={(e) => compare.choose("after", e.currentTarget.value)}>
        {#each compare.runs as r (r.id)}<option value={r.id}>{runName(r)}</option>{/each}
      </select>
    </label>
    <div class="filters" role="group" aria-label={STRINGS.filters}>
      {#each FILTERS as f (f)}
        <button type="button" data-filter={f} aria-pressed={compare.filter === f}
          onclick={() => { compare.filter = f; compare.select(null); }}>
          {STRINGS.filter[f]} <span class="mono">{count(f)}</span>
        </button>
      {/each}
    </div>
    {#if compare.split}
      <label class="pick">{STRINGS.map}
        <select id="compare-map" value={compare.mapId} disabled={!compare.maps.length}
          onchange={(e) => (compare.map = e.currentTarget.value)}>
          <option value="">{STRINGS.none}</option>
          {#each compare.maps as o (o.id)}<option value={o.id}>{mapLabel(o)}</option>{/each}
        </select>
      </label>
    {/if}
    <button type="button" id="split-btn" aria-pressed={compare.split} onclick={() => (compare.split = !compare.split)}>{STRINGS.split}</button>
  {/if}
</div>

<style>
  .comparebar { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 12px; padding: 4px 12px; background: var(--panel-2);
    border-bottom: 1px solid var(--line); min-width: 0; }
  label { display: flex; align-items: center; gap: 8px; min-height: var(--target); min-width: 0; }
  .pick { flex: 1; min-width: 200px; }
  select { flex: 1; min-width: 0; min-height: var(--target); padding: 4px 8px; background: var(--bg); color: var(--text);
    border: 1px solid var(--line); border-radius: 6px; font: inherit; }
  .filters { display: flex; flex-wrap: wrap; gap: 4px; }
  button[aria-pressed="true"] { border-color: var(--accent); color: var(--accent); }
</style>
