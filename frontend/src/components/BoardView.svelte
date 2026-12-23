<script lang="ts">
  import { onMount, untrack } from "svelte";
  import type { Board } from "../api/client";
  import { SvgBoard } from "../board/svg";

  let { board, keepView = false, instance = $bindable(null), id = "viewer" }: {
    board: Board | null;
    keepView?: boolean;
    instance?: SvgBoard | null;
    id?: string;
  } = $props();

  let container: HTMLDivElement;

  onMount(() => {
    const drawing = new SvgBoard(container);
    instance = drawing;
    return () => drawing.destroy();
  });

  $effect(() => {
    const next = board, drawing = instance;
    if (!next || !drawing) return;
    untrack(() => {
      if (next === drawing.board) return;
      if (!keepView) drawing.clearSelection(); // the nets of another board have other codes
      drawing.setBoard(next, { keepView });
    });
  });
</script>

<div {id} bind:this={container}></div>
