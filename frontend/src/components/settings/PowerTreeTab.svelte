<script lang="ts">
  // The power tree: the graph of the draft (computed by the server, live) and the forms to add blocks. The fields of the
  // selected block are in the inspector (TreeInspector.svelte).
  import { Background, Controls, SvelteFlow, type Edge, type Node } from "@xyflow/svelte";
  import "@xyflow/svelte/dist/style.css";
  import { untrack } from "svelte";
  import type { Board } from "../../api/client";
  import { canon, previewBody } from "../../settings/draft";
  import { settings } from "../../settings/store.svelte";
  import { blockPads, treeNodes, type TreeNode } from "../../settings/tree";
  import { NODE_WIDTH, treeLayout } from "../../settings/treeLayout";
  import TreeAdd from "./TreeAdd.svelte";
  import TreeBlock from "./TreeBlock.svelte";
  import TreeFit from "./TreeFit.svelte";

  const STRINGS = {
    empty: "No power tree yet. Add a source (where the power comes in) and a load (what draws current).",
    columns: "Sources → Regulators → Series links → Loads",
    errors: "Errors",
    problems: "Not computed",
  };

  let { board }: { board: Board } = $props();

  const nodeTypes = { block: TreeBlock };
  const tree = $derived(settings.tree ?? settings.config!.tree);
  const blocks = $derived(treeNodes(settings.draft, tree, settings.config!.regulators));
  const height = (b: TreeNode) => 62 + 15 * Math.max(b.lines.length, 1) + (b.note ? 15 : 0);

  let nodes = $state.raw<Node[]>([]);
  let edges = $state.raw<Edge[]>([]);
  $effect(() => {
    const at = treeLayout(blocks.map((b) => ({ id: b.id, kind: b.kind, parent: b.parent, height: height(b) })));
    const selected = settings.treeSel;
    nodes = blocks.map((b) => ({ id: b.id, type: "block", position: at[b.id], width: NODE_WIDTH,
      data: { block: b, selected: b.id === selected } }));
    const kinds = new Map(blocks.map((b) => [b.id, b.kind]));
    edges = blocks.filter((b) => b.parent && kinds.has(b.parent)).map((b) => {
      // a regulator fed by a regulator is in the same column: the edge goes down, not around
      const down = kinds.get(b.parent!) === b.kind;
      return { id: `${b.parent}>${b.id}`, source: b.parent!, target: b.id, sourceHandle: down ? "bottom" : null,
        targetHandle: down ? "top" : null, focusable: false, selectable: false };
    });
  });

  // computed again a moment after the draft's tree changes, and after the settings or the board are read again
  const key = $derived(canon(previewBody(settings.draft)));
  $effect(() => {
    void key;
    void settings.config;
    void board;
    const timer = setTimeout(() => untrack(() => void settings.preview()), 300);
    return () => clearTimeout(timer);
  });

  // the selected block on the board: its part, and a ring on each of its pads
  const selected = $derived(blocks.find((b) => b.id === settings.treeSel));
  const rings = $derived(selected ? canon(blockPads(settings.draft, selected.kind, selected.name)) : "[]");
  const part = $derived(selected && (selected.kind === "regulator" || selected.kind === "link") ? selected.name : "");
  $effect(() => {
    const drawing = settings.drawing;
    void board;
    if (!drawing || !part) return;
    drawing.selectFootprint(part);
    return () => drawing.selectFootprint([]);
  });
  $effect(() => {
    const drawing = settings.drawing;
    const wanted = JSON.parse(rings) as { pad: string; severity: "in" | "out" }[];
    if (!drawing) return;
    const made: string[] = [];
    wanted.forEach(({ pad, severity }, i) => {
      const p = board.pads.find((q) => q.id === pad);
      if (!p) return;
      made.push(`tree-${i}`);
      drawing.mark(`tree-${i}`, p.x, p.y, severity, 1.2);
    });
    return () => made.forEach((id) => drawing.clearMark(id));
  });

  // a click on the board outside of picking: the inspector goes back to the net
  $effect(() => {
    const drawing = settings.drawing;
    if (!drawing) return;
    const off = () => (settings.treeSel = null);
    drawing.addEventListener("pad-click", off);
    return () => drawing.removeEventListener("pad-click", off);
  });

  // what the server refused of the draft, then what is wrong in the tree itself
  const errors = $derived([...settings.treeErrors.map((e) => (e.path ? `${e.path}: ${e.message}` : e.message)), ...tree.errors]);
</script>

<div class="tree-tab">
  <TreeAdd {board} />
  {#if errors.length}
    <div class="tree-msg err" id="tree-errors" role="alert">
      <strong>{STRINGS.errors}</strong>
      <ul>{#each errors as e, i (i)}<li>{e}</li>{/each}</ul>
    </div>
  {/if}
  {#if tree.problems.length}
    <details class="tree-msg" id="tree-problems" open>
      <summary>{STRINGS.problems} ({tree.problems.length})</summary>
      <ul>{#each tree.problems as p, i (i)}<li>{p}</li>{/each}</ul>
    </details>
  {/if}
  {#if !Object.keys(settings.draft.sources).length && !Object.keys(settings.draft.loads).length}
    <p class="muted" id="tree-empty">{STRINGS.empty}</p>
  {/if}
  {#if blocks.length}
    <p class="muted small">{STRINGS.columns}</p>
    <div class="graph" id="tree-graph">
      <SvelteFlow bind:nodes bind:edges {nodeTypes} ariaLabelConfig={{ "controls.fitView.ariaLabel": "Show the whole tree" }}
        forceColorMode="dark" minZoom={0.3} maxZoom={1.5}
        nodesDraggable={false} nodesConnectable={false} nodesFocusable={false} edgesFocusable={false}
        elementsSelectable={false} deleteKey={[]} selectionKey={[]} multiSelectionKey={[]} panActivationKey={[]} zoomActivationKey={[]}>
        <Background />
        <Controls showLock={false} />
        <TreeFit ids={blocks.map((b) => b.id).join(" ")} />
      </SvelteFlow>
    </div>
  {/if}
</div>

<style>
  .tree-tab { height: 100%; display: flex; flex-direction: column; gap: 8px; }
  .graph { flex: 1; min-height: 320px; border: 1px solid var(--line); border-radius: 8px; overflow: hidden; }
  .graph :global(.svelte-flow) { --xy-background-color: var(--bg); --xy-edge-stroke: var(--muted); }
  /* the blocks are buttons: they take clicks though they are neither draggable nor selectable for the library */
  .graph :global(.svelte-flow__node) { pointer-events: all !important; }
  .graph :global(.svelte-flow__handle) { opacity: 0; }
  .graph :global(.svelte-flow__controls-button) { width: 32px; height: 32px; }
  .tree-msg { font-size: 12px; max-height: 110px; overflow: auto; flex: none; overflow-wrap: anywhere; }
  .tree-msg ul { margin: 4px 0; padding-left: 18px; }
  .tree-msg.err { color: var(--fail); }
  summary { cursor: pointer; color: var(--warn); }
</style>
