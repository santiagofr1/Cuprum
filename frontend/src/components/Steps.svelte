<script lang="ts" module>
  export const STEPS = ["Setup", "Review", "Compare"] as const;
  export type Step = (typeof STEPS)[number];
</script>

<script lang="ts">
  let { step = $bindable() }: { step: Step } = $props();
</script>

<nav aria-label="Steps">
  {#each STEPS as name, i (name)}
    <button type="button" aria-current={step === name ? "step" : undefined} onclick={() => (step = name)}>
      <!-- neutral until the interface knows the status of the step -->
      <svg class="ring" viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="7" /></svg>
      {i + 1} {name}
    </button>
  {/each}
</nav>

<style>
  nav { display: flex; flex-direction: column; gap: 4px; padding: 8px; background: var(--panel); }
  button { justify-content: flex-start; background: none; border-color: transparent; color: var(--muted); }
  button[aria-current] { color: var(--accent); border-color: var(--accent); }
  .ring { width: 16px; height: 16px; flex: none; fill: none; stroke: var(--prov-default); stroke-width: 2.5; }
</style>
