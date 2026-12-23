<script lang="ts">
  // Over the board in the Review step: which map it carries, and the one beside it in the split view. It also puts the
  // maps and the numbered markers on both.
  import { untrack } from "svelte";
  import { mapUrl, type Board } from "../../api/client";
  import { arrowsSvg, arrowsWhy } from "../../board/arrows";
  import type { BoardDrawing } from "../../board/drawing";
  import { putMap } from "../../board/split";
  import type { Marker } from "../../board/types";
  import { mapLabel, place, type GroupMap } from "../../review/logic";
  import { review } from "../../review/store.svelte";
  import type { Look } from "../../scales/logic";
  import ProbeTool from "../probe/ProbeTool.svelte";
  import WhatIfBanner from "./WhatIfBanner.svelte";

  const STRINGS = {
    map: "Map", left: "Map A", right: "Map B", none: "No map", opacity: "Opacity", split: "Split view", arrows: "Arrows",
    arrowsHint: "Direction of the current, longer where it is denser",
    whatIf: "What-if run, not the board as it is", real: "Show the board's run", compare: "Compare with the board's run",
    showWhatIf: "Show the what-if run",
  };

  let { drawing, second, board, oncompare }: {
    drawing: BoardDrawing | null; second: BoardDrawing | null; board: Board | null; oncompare: () => void;
  } = $props();

  const chosen = $derived(review.chosenMap);
  const other = $derived(review.secondMap);

  // put again only for another map, run or scale: the lists are rebuilt far more often than that
  const keyOf = (o: GroupMap | null, look: Look | null | undefined) => (o ? `${review.run?.id} ${o.id} ${JSON.stringify(look)}` : "");
  const key = $derived(keyOf(chosen, review.views.looks[0]));
  const key2 = $derived(keyOf(other, review.views.looks[1]));

  const why = $derived(arrowsWhy([chosen, other]));
  // an old run: said in words, not only in the tooltip
  const stale = $derived(!!why && !!chosen?.id.startsWith("density:"));

  function putArrows(d: BoardDrawing, o: GroupMap | null) {
    if (review.arrows && o?.arrows) d.setOverlay("arrows", arrowsSvg(o.arrows), o.layer || null);
    else d.clearOverlay("arrows");
  }

  function put(d: BoardDrawing, o: GroupMap, view: number) {
    const look = review.views.looks[view];
    putMap(d, "results", o, look ? mapUrl(review.run!.id, o.id, look) : `data:image/png;base64,${o.png_base64}`, review.opacity);
  }

  $effect(() => {
    const d = drawing;
    if (!d) return;
    if (!key) return d.clearOverlay("results");
    untrack(() => {
      const o = chosen!;
      put(d, o, 0);
      if (o.kind === "svg") {
        const [x0, y0, x1, y1] = o.bbox;
        d.zoomTo((x0 + x1) / 2, (y0 + y1) / 2, Math.max(x1 - x0, y1 - y0) * 2.5 + 4);
      }
    });
  });

  $effect(() => {
    const d = second;
    if (!d) return;
    if (!key2) return d.clearOverlay("results");
    untrack(() => put(d, other!, 1));
  });

  // after the maps, so that they lie over them
  $effect(() => {
    const d = drawing;
    if (!d) return;
    void key;
    void review.arrows;
    untrack(() => putArrows(d, chosen));
    return () => d.clearOverlay("arrows");
  });

  $effect(() => {
    const d = second;
    if (!d) return;
    void key2;
    void review.arrows;
    untrack(() => putArrows(d, other));
    return () => d.clearOverlay("arrows");
  });

  $effect(() => {
    if (chosen && chosen.kind !== "svg") drawing?.setOverlayOpacity("results", review.opacity);
    if (other && other.kind !== "svg") second?.setOverlayOpacity("results", review.opacity);
  });

  // a drawing keeps them for a board yet to come
  function markers(d: BoardDrawing) {
    const parts = board!.footprints;
    d.setMarkers(review.visible.flatMap(({ n, finding }): Marker[] => {
      const at = place(finding, parts);
      return at ? [{ id: finding.id, n, severity: finding.severity, ...at }] : [];
    }), review.selected);
  }

  // the parts of a board read again may have moved
  $effect(() => {
    if (drawing && board) markers(drawing);
  });

  $effect(() => {
    if (second && board) markers(second);
  });

  const click = (e: Event) => review.select((e as CustomEvent<{ id: string }>).detail.id);

  $effect(() => {
    const d = second;
    if (!d) return;
    d.addEventListener("marker-click", click);
    return () => d.removeEventListener("marker-click", click);
  });

  // leaving the step: the board goes back to how Setup uses it
  $effect(() => {
    const d = drawing;
    if (!d) return;
    const pad = () => (review.selected = null); // the inspector shows the pad's net instead
    d.addEventListener("marker-click", click);
    d.addEventListener("pad-click", pad);
    return () => {
      d.removeEventListener("marker-click", click);
      d.removeEventListener("pad-click", pad);
      d.clearOverlay("results");
      d.setMarkers([]);
      d.clearMarks();
      d.clearSelection();
      review.selected = null;
    };
  });
</script>

<div class="mapbar">
  {#if review.run?.what_if}
    <WhatIfBanner title={STRINGS.whatIf} changes={review.run.what_if.changes}>
      {#snippet actions()}
        {#if review.realRun}
          <button type="button" id="show-real" onclick={() => review.view(null)}>{STRINGS.real}</button>
          <button type="button" id="compare-real" onclick={oncompare}>{STRINGS.compare}</button>
        {/if}
      {/snippet}
    </WhatIfBanner>
  {:else if review.whatIfRun}
    <button type="button" id="show-what-if" onclick={() => review.view(review.whatIfRun)}>{STRINGS.showWhatIf}</button>
  {/if}
  <label class="pick">{review.split ? STRINGS.left : STRINGS.map}
    <select id="map-select" value={chosen?.id ?? ""} disabled={!review.maps.length}
      onchange={(e) => (review.map = e.currentTarget.value)}>
      <option value="">{STRINGS.none}</option>
      {#each review.maps as o (o.id)}<option value={o.id}>{mapLabel(o)}</option>{/each}
    </select>
  </label>
  {#if review.split}
    <label class="pick">{STRINGS.right}
      <select id="map-select-2" value={other?.id ?? ""} disabled={!review.allMaps.length}
        onchange={(e) => (review.map2 = e.currentTarget.value)}>
        <option value="">{STRINGS.none}</option>
        {#each review.allMaps as o (o.id)}<option value={o.id}>{mapLabel(o)}</option>{/each}
      </select>
    </label>
  {/if}
  <label>{STRINGS.opacity}
    <input type="range" id="map-opacity" min="10" max="100" value={Math.round(review.opacity * 100)}
      disabled={!(chosen && chosen.kind !== "svg") && !(other && other.kind !== "svg")}
      oninput={(e) => (review.opacity = +e.currentTarget.value / 100)} />
  </label>
  <button type="button" id="arrows-btn" aria-pressed={review.arrows && !why} disabled={!!why}
    title={why || STRINGS.arrowsHint} onclick={() => (review.arrows = !review.arrows)}>{STRINGS.arrows}</button>
  {#if stale}<span id="arrows-why">{why}</span>{/if}
  <ProbeTool {drawing} {second} />
  <button type="button" id="split-btn" aria-pressed={review.split} onclick={() => (review.split = !review.split)}>{STRINGS.split}</button>
</div>

<style>
  .mapbar { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 16px; padding: 4px 12px; background: var(--panel-2);
    border-bottom: 1px solid var(--line); min-width: 0; }
  label { display: flex; align-items: center; gap: 8px; min-height: var(--target); min-width: 0; }
  .pick { flex: 1; min-width: 200px; }
  select { flex: 1; min-width: 0; min-height: var(--target); padding: 4px 8px; background: var(--bg); color: var(--text);
    border: 1px solid var(--line); border-radius: 6px; font: inherit; }
  #arrows-why { font-size: 12px; color: var(--muted); }
  button[aria-pressed="true"] { border-color: var(--accent); color: var(--accent); }
</style>
