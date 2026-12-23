<script lang="ts">
  // Frames the whole tree again when its blocks change (inside SvelteFlow, which gives the view).
  import { useSvelteFlow } from "@xyflow/svelte";

  let { ids }: { ids: string } = $props();

  const { fitView } = useSvelteFlow();
  // after the new blocks were measured; `ids` is a string, so an edit that keeps the blocks does not move the view
  $effect(() => {
    void ids;
    const timer = setTimeout(() => void fitView({ padding: 0.05, maxZoom: 1 }), 100);
    return () => clearTimeout(timer);
  });
</script>
