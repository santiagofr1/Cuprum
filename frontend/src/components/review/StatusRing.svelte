<script lang="ts">
  // The status of a check or a group as a ring; the words always go next to it.
  import type { Status } from "../../review/logic";

  let { status }: { status: Status | undefined } = $props();
</script>

<svg class="st-ring {status ?? "notrun"}" viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="7" /></svg>

<style>
  .st-ring { width: 16px; height: 16px; flex: none; fill: none; stroke: var(--prov-default); stroke-width: 2.5; }
  .fail { stroke: var(--fail); }
  .warn { stroke: var(--warn); }
  .pass { stroke: var(--pass); }
  .info { stroke: var(--info); }
  .notrun, .skipped, .queued { stroke-dasharray: 3 3; }
  .running { stroke: var(--accent); stroke-dasharray: 30 14; animation: spin 1s linear infinite; transform-origin: center; }
  @keyframes spin { to { transform: rotate(360deg); } }
</style>
