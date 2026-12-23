<script lang="ts">
  // Says, over the board, that a run on show is not of the board as it is.
  import type { Snippet } from "svelte";

  let { title, changes, actions }: { title: string; changes: string[]; actions?: Snippet } = $props();
</script>

<div class="what-if" role="note">
  <strong>{title}</strong>
  <span class="mono">{changes.join(" · ")}</span>
  {@render actions?.()}
</div>

<style>
  .what-if { flex-basis: 100%; display: flex; flex-wrap: wrap; align-items: center; gap: 4px 12px; min-width: 0; margin: 4px 0;
    padding: 4px 10px; border: 2px solid var(--whatif); border-radius: 6px; font-size: 13px; }
  strong { color: var(--whatif); }
  span { min-width: 0; overflow-wrap: anywhere; font-size: 12px; }
</style>
