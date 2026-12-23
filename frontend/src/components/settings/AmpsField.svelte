<script lang="ts">
  // The current of a load: one number, or one per scenario.
  import { onMount } from "svelte";
  import { confirmValue, fieldView, getPath, setPath, unsetPath, type Path, type State } from "../../settings/draft";
  import { keepValue } from "../../settings/inputs";
  import { settings } from "../../settings/store.svelte";
  import ProvenanceChip from "../ProvenanceChip.svelte";
  import Errors from "./Errors.svelte";

  const STRINGS = {
    amps: "amps",
    perScenario: "Per scenario",
    scenario: "New scenario",
    addScenario: "Add scenario",
    remove: "Remove",
  };

  let { path, state: given }: { path: Path; state: State } = $props();

  let name = $state("");
  const value = $derived(getPath(settings.draft, path) as number | Record<string, number> | undefined);
  const table = $derived(typeof value === "object");
  const view = $derived(fieldView(settings.draft, settings.config?.declared ?? {}, path, given));
  const errorPath = $derived(path.join("."));
  const text = (v: number | undefined) => (v === undefined || v === null ? "" : String(v));

  // the whole value is written: the proposed mark is of `amps`, not of a scenario
  function put(next: number | Record<string, number> | undefined) {
    if (next === undefined || (typeof next === "object" && !Object.keys(next).length)) unsetPath(settings.draft, path);
    else setPath(settings.draft, path, next);
  }
  const without = (key: string) => Object.fromEntries(Object.entries(value as Record<string, number>).filter(([k]) => k !== key));

  function split(on: boolean) {
    const names = settings.config!.scenarios;
    if (on) put(Object.fromEntries(names.map((s) => [s, value as number])));
    else put(Object.values(value as Record<string, number>)[0]);
  }

  function add() {
    const s = name.trim();
    if (!s) return;
    put({ ...(value as Record<string, number>), [s]: 0 });
    name = "";
  }

  const confirm = () => confirmValue(settings.draft, path, given);
  onMount(() => {
    settings.confirmers.add(confirm);
    return () => settings.confirmers.delete(confirm);
  });
</script>

<div class={["amps", { "has-err": settings.errorsAt(errorPath).length }]} data-path={errorPath}>
  <ProvenanceChip source={view.source} why={view.why} label={STRINGS.amps} onconfirm={confirm} />
  <label class="inline"><input type="checkbox" checked={table} disabled={value === undefined} onchange={(e) => split(e.currentTarget.checked)} />
    {STRINGS.perScenario}</label>
  {#if table}
    {#each Object.entries(value as Record<string, number>) as [s, a] (s)}
      <div class="row">
        <span class="mono">{s}</span>
        <input type="number" class="num" min="0" step="any" aria-label="{STRINGS.amps} {s}" {@attach keepValue(text(a))}
          oninput={(e) => {
            const t = e.currentTarget.value.trim();
            if (t !== "") put({ ...(value as Record<string, number>), [s]: Number(t) });
          }} />
        <button type="button" aria-label="{STRINGS.remove} {s}" onclick={() => put(without(s))}>{STRINGS.remove}</button>
      </div>
    {/each}
    <div class="row">
      <input type="text" aria-label={STRINGS.scenario} placeholder={STRINGS.scenario} bind:value={name} />
      <button type="button" onclick={add}>{STRINGS.addScenario}</button>
    </div>
  {:else}
    <input type="number" class="num" min="0" step="any" aria-label={STRINGS.amps} placeholder="—"
      {@attach keepValue(text(value as number | undefined))}
      oninput={(e) => {
        const t = e.currentTarget.value.trim();
        put(t === "" ? undefined : Number(t));
      }} />
  {/if}
  <Errors path={errorPath} />
</div>

<style>
  .amps { display: flex; flex-direction: column; align-items: flex-start; gap: 4px; }
</style>
