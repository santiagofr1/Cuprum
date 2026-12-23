<script lang="ts">
  import { Handle, Position, type NodeProps } from "@xyflow/svelte";
  import { settings } from "../../settings/store.svelte";
  import type { TreeNode } from "../../settings/tree";

  let { data }: NodeProps = $props();
  const block = $derived(data.block as TreeNode);
</script>

<Handle type="target" position={Position.Left} isConnectable={false} />
<Handle type="target" id="top" position={Position.Top} isConnectable={false} />
<button type="button" class={["block", "nopan", { sel: data.selected, ghost: block.note }]} data-node={block.id}
  aria-pressed={data.selected as boolean} title={block.why} onclick={() => (settings.treeSel = block.id)}>
  <span class="name mono">{block.name}</span>
  {#each block.lines as line, i (i)}<span class="values mono">{line}</span>{/each}
  {#if block.note}<span class="note">{block.note}</span>{/if}
  <span class="chip src-{block.source}" data-source={block.source}>{block.source}</span>
</button>
<Handle type="source" position={Position.Right} isConnectable={false} />
<Handle type="source" id="bottom" position={Position.Bottom} isConnectable={false} />

<style>
  .block { width: 100%; flex-direction: column; align-items: flex-start; gap: 2px; padding: 6px 8px; text-align: left; }
  .block.sel { border-color: var(--accent); }
  .block.ghost { border-style: dashed; }
  .name { font-weight: 600; font-size: 13px; overflow-wrap: anywhere; }
  .values { font-size: 10px; line-height: 15px; }
  .note { font-size: 11px; line-height: 15px; color: var(--muted); }
  .chip { font-size: 10px; padding: 0 6px; border-radius: 10px; border: 1px solid var(--c); color: var(--c); }
  .src-declared { --c: var(--prov-declared); }
  .src-inferred { --c: var(--prov-inferred); }
  .src-proposed { --c: var(--prov-proposed); border-style: dashed; }
</style>
