<script lang="ts" module>
  export const STEPS = ["Setup", "Review", "Compare"] as const;
  export type Step = (typeof STEPS)[number];
</script>

<script lang="ts">
  const STRINGS = { missing: (n: number) => `${n} missing` };

  /** `missing` is null while the settings are not known. */
  let { step = $bindable(), missing = null }: { step: Step; missing?: number | null } = $props();
</script>

<nav aria-label="Steps">
  {#each STEPS as name, i (name)}
    <button type="button" aria-current={step === name ? "step" : undefined} onclick={() => (step = name)}>
      <!-- neutral until the interface knows the status of the step -->
      <svg class="ring {name === "Setup" && missing !== null ? (missing ? "missing" : "done") : ""}" viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="7" /></svg>
      {i + 1} {name}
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
  .ring.done { stroke: var(--pass); }
  .count { font-size: 11px; color: var(--prov-missing); white-space: nowrap; }
</style>
