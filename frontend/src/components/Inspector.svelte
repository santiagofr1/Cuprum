<script lang="ts">
  import type { Board, Pad } from "../api/client";
  import TreeInspector from "./settings/TreeInspector.svelte";

  const STRINGS = {
    title: "Inspector",
    empty: "Nothing selected. Click a pad on the board to see its net; press Escape to clear.",
    noBoard: "No board yet. Use \"Open project\" to load one.",
    pad: "Pad",
    net: "Net",
    layers: "Layers",
    padCount: "Pads on the net",
    noNet: "no net",
  };

  let { board, net, pad, tree = false }: {
    board: Board | null;
    net: number | null;
    pad: Pad | null;
    tree?: boolean; // a block of the power tree is selected: its fields instead of the net
  } = $props();

  const netName = $derived(board?.nets.find((n) => n.code === net)?.name || STRINGS.noNet);
  const hasNet = $derived(netName !== STRINGS.noNet);
  const padCount = $derived(board?.pads.filter((p) => p.net === net).length ?? 0);
</script>

<aside aria-label={STRINGS.title}>
  <h2>{STRINGS.title}</h2>
  {#if board && tree}
    <TreeInspector {board} />
  {:else if board && net !== null}
    <dl>
      {#if pad}<dt>{STRINGS.pad}</dt><dd class="mono" data-field="pad">{pad.id}</dd>{/if}
      <dt>{STRINGS.net}</dt><dd class="mono" data-field="net">{netName}</dd>
      {#if pad}<dt>{STRINGS.layers}</dt><dd class="mono" data-field="layers">{pad.layers.join(", ")}</dd>{/if}
      {#if hasNet}<dt>{STRINGS.padCount}</dt><dd class="mono" data-field="count">{padCount}</dd>{/if}
    </dl>
  {:else}
    <p class="muted empty">{board ? STRINGS.empty : STRINGS.noBoard}</p>
  {/if}
</aside>

<style>
  aside { background: var(--panel); border-left: 1px solid var(--line); padding: 16px; overflow: auto; }
  h2 { font-size: 12px; text-transform: uppercase; letter-spacing: .06em; color: var(--muted); margin-bottom: 12px; }
  dl { display: grid; grid-template-columns: auto 1fr; gap: 8px 16px; margin: 0; }
  dt { color: var(--muted); }
  dd { margin: 0; overflow-wrap: anywhere; }
</style>
