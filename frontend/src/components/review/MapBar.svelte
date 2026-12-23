<script lang="ts">
  // Over the board in the Review step: which map it carries. It also puts the map and the numbered markers on it.
  import { untrack } from "svelte";
  import type { BoardDrawing } from "../../board/drawing";
  import type { Marker } from "../../board/types";
  import { mapLabel, place } from "../../review/logic";
  import { review } from "../../review/store.svelte";

  const STRINGS = { map: "Map", none: "No map", opacity: "Opacity" };

  let { drawing, board }: { drawing: BoardDrawing | null; board: unknown } = $props();

  const chosen = $derived(review.chosenMap);

  // put again only for another map or another run: the lists are rebuilt far more often than that
  const key = $derived(chosen ? `${review.run?.id} ${chosen.id}` : "");

  $effect(() => {
    const d = drawing;
    if (!d) return;
    if (!key) return d.clearOverlay("results");
    untrack(() => {
      const o = chosen!;
      if (o.kind === "svg") {
        d.setOverlay("results", o.svg!, o.layer || null);
        const [x0, y0, x1, y1] = o.bbox;
        d.zoomTo((x0 + x1) / 2, (y0 + y1) / 2, Math.max(x1 - x0, y1 - y0) * 2.5 + 4);
      } else d.setOverlay("results", { image: `data:image/png;base64,${o.png_base64}`, bbox: [...o.bbox] }, o.layer || null, review.opacity);
    });
  });

  $effect(() => {
    if (chosen && chosen.kind !== "svg") drawing?.setOverlayOpacity("results", review.opacity);
  });

  $effect(() => {
    const d = drawing;
    void board; // the parts of a board read again may have moved
    if (!d?.board) return;
    const parts = d.board.footprints;
    d.setMarkers(review.visible.flatMap(({ n, finding }): Marker[] => {
      const at = place(finding, parts);
      return at ? [{ id: finding.id, n, severity: finding.severity, ...at }] : [];
    }), review.selected);
  });

  // leaving the step: the board goes back to how Setup uses it
  $effect(() => {
    const d = drawing;
    if (!d) return;
    const click = (e: Event) => review.select((e as CustomEvent<{ id: string }>).detail.id);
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
  <label class="pick">{STRINGS.map}
    <select id="map-select" value={chosen?.id ?? ""} disabled={!review.maps.length}
      onchange={(e) => (review.map = e.currentTarget.value)}>
      <option value="">{STRINGS.none}</option>
      {#each review.maps as o (o.id)}<option value={o.id}>{mapLabel(o)}</option>{/each}
    </select>
  </label>
  <label>{STRINGS.opacity}
    <input type="range" id="map-opacity" min="10" max="100" value={Math.round(review.opacity * 100)}
      disabled={!chosen || chosen.kind === "svg"} oninput={(e) => (review.opacity = +e.currentTarget.value / 100)} />
  </label>
</div>

<style>
  .mapbar { display: flex; flex-wrap: wrap; gap: 4px 16px; padding: 4px 12px; background: var(--panel-2);
    border-bottom: 1px solid var(--line); min-width: 0; }
  label { display: flex; align-items: center; gap: 8px; min-height: var(--target); min-width: 0; }
  .pick { flex: 1; min-width: 200px; }
  select { flex: 1; min-width: 0; min-height: var(--target); padding: 4px 8px; background: var(--bg); color: var(--text);
    border: 1px solid var(--line); border-radius: 6px; font: inherit; }
</style>
