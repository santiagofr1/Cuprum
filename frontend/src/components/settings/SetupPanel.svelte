<script lang="ts">
  // The Setup forms: the tabs, and the footer that says what is unsaved and saves it.
  import { tick } from "svelte";
  import type { Board } from "../../api/client";
  import { settings } from "../../settings/store.svelte";
  import CurrentsTab from "./CurrentsTab.svelte";
  import EnvironmentTab from "./EnvironmentTab.svelte";
  import FiltersTab from "./FiltersTab.svelte";
  import HeatsinksTab from "./HeatsinksTab.svelte";
  import IsolationTab from "./IsolationTab.svelte";
  import LoadsTab from "./LoadsTab.svelte";
  import MechanicsTab from "./MechanicsTab.svelte";
  import NetsTab from "./NetsTab.svelte";
  import PartsTab from "./PartsTab.svelte";
  import PowerTreeTab from "./PowerTreeTab.svelte";
  import StackupTab from "./StackupTab.svelte";

  const STRINGS = {
    title: "Setup",
    tabs: ["Power tree", "Environment", "Nets", "Parts", "Loads", "Heatsinks", "Currents", "Stackup", "Isolation", "Checks", "Mechanics"],
    loading: "Reading the settings…",
    noBoard: "No board yet. Use \"Open project\" to load one.",
    loadError: "Could not read the settings",
    save: "Save",
    confirmAll: "Confirm all visible",
    dirty: "Unsaved changes",
    clean: "All saved",
    saving: "Saving…",
    saved: (path: string) => `Saved to ${path}`,
    reload: "Reload",
    errors: (n: number) => `${n} ${n === 1 ? "error" : "errors"}`,
  };

  let { board, onrunwhatif }: { board: Board | null; onrunwhatif: () => void } = $props();

  let tablist = $state.raw<HTMLDivElement>();

  // the row scrolls: a tab opened from elsewhere is brought into it
  $effect(() => {
    tablist?.querySelector(`#tab-${settings.tab}`)?.scrollIntoView({ block: "nearest", inline: "nearest" });
  });

  async function key(e: KeyboardEvent) {
    const n = STRINGS.tabs.length;
    const to = { ArrowRight: (settings.tab + 1) % n, ArrowLeft: (settings.tab + n - 1) % n, Home: 0, End: n - 1 }[e.key];
    if (to === undefined) return;
    e.preventDefault();
    settings.tab = to;
    await tick();
    tablist?.querySelectorAll("button")[to].focus();
  }

  function shortcut(e: KeyboardEvent) {
    if (!(e.ctrlKey || e.metaKey) || e.key.toLowerCase() !== "s") return;
    e.preventDefault(); // not the browser's "save page"
    void settings.save();
  }
</script>

<svelte:window onkeydown={shortcut} />

<section class="setup" aria-label={STRINGS.title}>
  <div class="tabs" role="tablist" tabindex="-1" bind:this={tablist} onkeydown={key}>
    {#each STRINGS.tabs as name, i (name)}
      <button type="button" role="tab" id="tab-{i}" aria-selected={settings.tab === i} aria-controls="tab-body"
        tabindex={settings.tab === i ? 0 : -1} onclick={() => (settings.tab = i)}>{name}</button>
    {/each}
  </div>
  <div id="tab-body" role="tabpanel" aria-labelledby="tab-{settings.tab}">
    {#if settings.config && board}
      {#if settings.tab === 0}<PowerTreeTab {board} />
      {:else if settings.tab === 1}<EnvironmentTab />
      {:else if settings.tab === 2}<NetsTab />
      {:else if settings.tab === 3}<PartsTab />
      {:else if settings.tab === 4}<LoadsTab {board} />
      {:else if settings.tab === 5}<HeatsinksTab />
      {:else if settings.tab === 6}<CurrentsTab {board} />
      {:else if settings.tab === 7}<StackupTab onrun={onrunwhatif} />
      {:else if settings.tab === 8}<IsolationTab />
      {:else if settings.tab === 9}<FiltersTab />
      {:else}<MechanicsTab />{/if}
    {:else if settings.loadError}
      <p class="msg err">{STRINGS.loadError}: {settings.loadError}</p>
    {:else}
      <p class="muted">{board ? STRINGS.loading : STRINGS.noBoard}</p>
    {/if}
  </div>
  {#if settings.config}
    <footer>
      <div id="form-status" role="status"
        class={settings.errors.length || settings.status?.kind === "conflict" ? "err" : settings.status?.kind === "saved" ? "ok" : ""}>
        {#if settings.status?.kind === "conflict"}
          <div id="conflict-msg">{settings.status.message}</div>
          <button type="button" id="conflict-reload" onclick={() => settings.load()}>{STRINGS.reload}</button>
        {:else if settings.status?.kind === "saving"}
          {STRINGS.saving}
        {:else if settings.errors.length}
          <strong>{STRINGS.errors(settings.errors.length)}</strong>
          <ul>
            {#each settings.errors as e, i (i)}<li>{e.path ? `${e.path}: ${e.message}` : e.message}</li>{/each}
          </ul>
        {:else if settings.status?.kind === "saved"}
          {STRINGS.saved(settings.status.path)}
        {/if}
      </div>
      <div class="foot-row">
        <span id="dirty" class={settings.dirty ? "dirty" : "clean"}>{settings.dirty ? STRINGS.dirty : STRINGS.clean}</span>
        <span class="spacer"></span>
        <button type="button" id="confirm-all" onclick={() => settings.confirmAll()}>{STRINGS.confirmAll}</button>
        <button type="button" id="save" class="primary" disabled={!settings.dirty} onclick={() => settings.save()}>{STRINGS.save}</button>
      </div>
    </footer>
  {/if}
</section>
