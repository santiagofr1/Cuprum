<script lang="ts">
  // The Probe toggle over the board. While on, a click on either view places a pin; the pins stay on the views.
  import { untrack } from "svelte";
  import type { BoardDrawing } from "../../board/drawing";
  import type { ClickInfo } from "../../board/types";
  import { probeLayer } from "../../probe/logic";
  import { probe } from "../../probe/store.svelte";
  import { review } from "../../review/store.svelte";

  const STRINGS = { probe: "Probe", tip: "Read the values at points of the board (P)" };

  let { drawing, second }: { drawing: BoardDrawing | null; second: BoardDrawing | null } = $props();

  // the clicks of one view, while the tool is on; another tool taking them turns it off
  function take(d: BoardDrawing, map: () => string | undefined) {
    const pick = (info: ClickInfo) => {
      if (!review.run) return;
      const layer = probeLayer(map(), info.layer, d.layerNames, d.layerVisible, d.flipped);
      void probe.add(review.run.id, info.x, info.y, layer);
    };
    const taken = (e: Event) => {
      if ((e as CustomEvent).detail !== pick) probe.active = false;
    };
    d.setTool(pick);
    d.addEventListener("tool", taken);
    return () => {
      d.removeEventListener("tool", taken);
      if (d.activeTool === pick) d.setTool(null);
    };
  }

  $effect(() => {
    const d = drawing;
    if (!d || !probe.active) return;
    return untrack(() => take(d, () => review.chosenMap?.layer));
  });

  $effect(() => {
    const d = second;
    if (!d || !probe.active) return;
    return untrack(() => take(d, () => review.secondMap?.layer));
  });

  const marks = $derived(probe.pins.map(({ n, x, y }) => ({ n, x, y })));

  $effect(() => {
    drawing?.setPins(marks);
  });

  $effect(() => {
    second?.setPins(marks);
  });

  $effect(() => {
    const run = review.run?.id;
    if (run) untrack(() => void probe.use(run));
  });

  // leaving the step: the tool is left and the pins wait for the next visit
  $effect(() => {
    const d = drawing;
    if (!d) return;
    return () => {
      probe.active = false;
      d.setPins([]);
    };
  });
</script>

<button type="button" id="probe-btn" aria-pressed={probe.active} disabled={!review.run} title={STRINGS.tip}
  onclick={() => (probe.active = !probe.active)}>{STRINGS.probe}</button>

<style>
  button[aria-pressed="true"] { border-color: var(--accent); color: var(--accent); }
</style>
