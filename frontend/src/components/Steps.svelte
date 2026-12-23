<script lang="ts" module>
  export const STEPS = ["Setup", "Review", "Compare"] as const;
  export type Step = (typeof STEPS)[number];
</script>

<script lang="ts">
  const STRINGS = { missing: (n: number) => `${n} missing` };

  /** `missing` is null while the settings are not known; `review` is the worst status of the checks. */
  let { step = $bindable(), missing = null, review = "" }: { step: Step; missing?: number | null; review?: string } = $props();
</script>

<nav aria-label="Steps">
  {#each STEPS as name, i (name)}
    <button type="button" aria-current={step === name ? "step" : undefined} onclick={() => (step = name)}>
      <!-- neutral until the interface knows the status of the step -->
      <svg class="ring {name === "Setup" && missing !== null ? (missing ? "missing" : "done") : name === "Review" ? review : ""}" data-ring={name} viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="7" /></svg>
      {i + 1} {name}
      {#if name === "Review" && review}<span class="sr">{review}</span>{/if}
      {#if name === "Setup" && missing}<span class="count" id="missing-count">{STRINGS.missing(missing)}</span>{/if}
    </button>
  {/each}
</nav>

<style>
  nav { display: flex; flex-direction: column; gap: 4px; padding: 8px; background: var(--panel); }
  button { justify-content: flex-start; background: none; border-color: transparent; color: var(--muted); }
  button[aria-current] { color: var(--accent); border-color: var(--accent); }
  .ring { width: 16px; height: 16px; flex: none; fill: none; stroke: var(--prov-default); stroke-width: 2.5; }
  .ring.missing { stroke: var(--prov-missing); }
  .ring.done, .ring.pass { stroke: var(--pass); }
  .ring.fail { stroke: var(--fail); }
  .ring.warn { stroke: var(--warn); }
  .ring.info { stroke: var(--info); }
  .ring.running { stroke: var(--accent); }
  .sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
  .count { font-size: 11px; color: var(--prov-missing); white-space: nowrap; }
</style>
