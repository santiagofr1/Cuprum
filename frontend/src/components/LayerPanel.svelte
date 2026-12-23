<script lang="ts">
  import type { Snippet } from "svelte";
  import type { BoardDrawing } from "../board/drawing";
  import type { Visibility } from "../board/types";
  import Icon from "./Icon.svelte";

  const STRINGS = {
    layers: "Layers",
    pads: "Pads",
    vias: "Vias",
    footprints: "Parts",
    references: "References",
    overlays: "Maps",
    flip: "View from below",
    fit: "Fit",
  };
  const KINDS: (keyof Visibility)[] = ["pads", "vias", "footprints", "references", "overlays"];

  let { drawing, children }: { drawing: BoardDrawing | null; children?: Snippet } = $props();

  interface Snapshot {
    layers: { name: string; color: string; on: boolean }[];
    visible: Visibility;
    flipped: boolean;
  }
  let shown = $state.raw<Snapshot | null>(null);
  // closed until asked for: open, it covers part of the board
  let expanded = $state(false);

  function read(d: BoardDrawing): Snapshot | null {
    if (!d.board) return null;
    return {
      layers: d.layerNames.map((name) => ({ name, color: d.layerColors[name], on: d.layerVisible[name] })),
      visible: { ...d.visible },
      flipped: d.flipped,
    };
  }

  $effect(() => {
    const d = drawing;
    if (!d) return;
    const sync = () => (shown = read(d));
    // "view": a box ticked here, so that reading the board again is seen as a change
    d.addEventListener("board", sync);
    d.addEventListener("view", sync);
    sync();
    return () => {
      d.removeEventListener("board", sync);
      d.removeEventListener("view", sync);
    };
  });

  const checked = (e: Event) => (e.currentTarget as HTMLInputElement).checked;
</script>

{#if shown && drawing}
  <div class="tools">
    <button type="button" aria-expanded={expanded} aria-controls="layer-panel" onclick={() => (expanded = !expanded)}>
      <Icon name="layers" />{STRINGS.layers}
    </button>
    <button type="button" onclick={() => drawing.fit()}><Icon name="fit" />{STRINGS.fit}</button>
    {@render children?.()}
  </div>
  <div id="layer-panel" class="layer-panel" role="group" aria-label={STRINGS.layers} hidden={!expanded}>
    {#each shown.layers as layer (layer.name)}
      <label>
        <input type="checkbox" checked={layer.on} onchange={(e) => drawing.setLayerVisible(layer.name, checked(e))} />
        <span class="swatch" style:background={layer.color}></span>{layer.name}
      </label>
    {/each}
    <hr />
    {#each KINDS as kind (kind)}
      <label>
        <input type="checkbox" checked={shown.visible[kind]} onchange={(e) => drawing.setVisible(kind, checked(e))} />
        {STRINGS[kind]}
      </label>
    {/each}
    <hr />
    <label>
      <input type="checkbox" checked={shown.flipped} onchange={(e) => drawing.setFlipped(checked(e))} />
      {STRINGS.flip}
    </label>
  </div>
{/if}

<style>
  .tools { position: absolute; top: 8px; right: 8px; display: flex; gap: 8px; }
  .layer-panel {
    position: absolute; top: 8px; left: 8px; max-height: calc(100% - 16px); overflow: auto; min-width: 160px;
    background: var(--panel); border: 1px solid var(--line); border-radius: 8px; padding: 4px 12px;
  }
  label { display: flex; align-items: center; gap: 8px; min-height: var(--target); cursor: pointer; }
  hr { border: 0; border-top: 1px solid var(--line); margin: 2px 0; }
  .swatch { width: 12px; height: 12px; border-radius: 3px; flex: none; }
  @media (max-width: 899px) {
    .layer-panel { top: 60px; max-height: calc(100% - 68px); }
  }
</style>
