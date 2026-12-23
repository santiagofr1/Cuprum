<script lang="ts">
  // The other view of the split: the same board, moving with the first one.
  import { untrack } from "svelte";
  import type { Board } from "../api/client";
  import type { BoardDrawing } from "../board/drawing";
  import { linkViews } from "../board/split";
  import type { SvgBoard } from "../board/svg";
  import BoardView from "./BoardView.svelte";

  let { primary, board, label, instance = $bindable(null) }: {
    primary: BoardDrawing | null;
    board: Board | null;
    label: string;
    instance?: SvgBoard | null;
  } = $props();

  $effect(() => {
    const a = primary, b = instance;
    if (!a || !b) return;
    // half as wide now: fit again, and the second view follows
    return untrack(() => linkViews(a, b, () => requestAnimationFrame(() => a.fit())));
  });
</script>

<div class="board second">
  <BoardView {board} id="viewer2" bind:instance />
  <span class="pane-name">{label}</span>
</div>
