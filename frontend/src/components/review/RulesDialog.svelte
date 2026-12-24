<script lang="ts">
  // The rule files of the project (cuprum_rules/*.py): read them, then trust them or stop. Nothing here runs them.
  import * as api from "../../api/client";
  import { review } from "../../review/store.svelte";

  const STRINGS = {
    title: "Rules of this project",
    warning: "These files are Python programs that came with the project. Trusted, they can do anything you can do on this computer. Trust them only after reading them.",
    trusted: "Trusted on this computer: runs execute them. A change to any of these files asks again.",
    untrusted: "Not trusted: runs do not execute them.",
    blocked: (why: string) => `These rules cannot be trusted: ${why}.`,
    none: "There are no rule files now.",
    helper: "helper of the rules",
    close: "Close",
    trust: "Trust these files",
    revoke: "Stop trusting",
  };

  let dialog: HTMLDialogElement;
  let rules = $state.raw<api.Rules | null>(null);
  let busy = $state(false);
  let error = $state("");

  export async function show(): Promise<void> {
    rules = null;
    error = "";
    dialog.showModal();
    await ask(api.getRules);
  }

  async function ask(request: () => Promise<api.Rules>) {
    busy = true;
    error = "";
    try {
      rules = await request();
      await review.refreshPlan();
    } catch (e) {
      error = (e as Error).message;
      rules = await api.getRules().catch(() => rules); // what is there now, to be read before asking again
    } finally {
      busy = false;
    }
  }
</script>

<dialog bind:this={dialog} id="rules-dialog" aria-labelledby="rules-title">
  <h2 id="rules-title">{STRINGS.title}</h2>
  {#if rules}
    <p class="warning">{STRINGS.warning}</p>
    <p id="rules-state">
      {rules.problem ? STRINGS.blocked(rules.problem) : !rules.files.length ? STRINGS.none : rules.trusted ? STRINGS.trusted : STRINGS.untrusted}
    </p>
    {#each rules.files as f (f.name)}
      <details open>
        <summary class="mono">{rules.folder}/{f.name}{f.check ? ` · ${f.check}` : ` · ${STRINGS.helper}`}</summary>
        <pre>{f.text}</pre>
      </details>
    {/each}
  {/if}
  {#if error}<p class="warning" role="alert">{error}</p>{/if}
  <div class="buttons">
    <button type="button" onclick={() => dialog.close()}>{STRINGS.close}</button>
    {#if rules?.trusted}
      <button type="button" id="rules-revoke" disabled={busy} onclick={() => ask(api.untrustRules)}>{STRINGS.revoke}</button>
    {:else if rules?.digest}
      <button type="button" id="rules-trust" class="primary" disabled={busy}
        onclick={() => ask(() => api.trustRules(rules!.digest!))}>{STRINGS.trust}</button>
    {/if}
  </div>
</dialog>

<style>
  dialog {
    width: min(720px, calc(100% - 32px)); max-height: calc(100% - 32px); background: var(--panel-2); color: var(--text);
    border: 1px solid var(--line); border-radius: 8px; padding: 16px 20px; text-align: left;
  }
  dialog::backdrop { background: rgb(0 0 0 / .6); }
  h2 { font-size: 16px; margin-bottom: 8px; }
  p { margin-bottom: 8px; }
  .warning { color: var(--cmp-new); font-size: 12px; }
  summary { min-height: var(--target); display: flex; align-items: center; cursor: pointer; overflow-wrap: anywhere; }
  pre { margin: 0 0 8px; padding: 8px; max-height: 40vh; overflow: auto; background: var(--bg); border: 1px solid var(--line);
    border-radius: 6px; font: 12px/1.5 var(--mono); }
  .buttons { display: flex; justify-content: flex-end; gap: 8px; }
</style>
