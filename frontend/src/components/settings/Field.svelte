<script lang="ts">
  // One value of cuprum.toml: the control its schema asks for, where the value comes from, and its errors.
  import { onMount } from "svelte";
  import { confirmValue, fieldView, setPath, unsetPath, type Path, type State } from "../../settings/draft";
  import { keepValue } from "../../settings/inputs";
  import { spec, type TableName } from "../../settings/schema";
  import { settings } from "../../settings/store.svelte";
  import ProvenanceChip from "../ProvenanceChip.svelte";
  import Errors from "./Errors.svelte";

  let { table, key, path, state, errorPath = "", label, disabled = false, choices = {}, placeholder = "—", optional = false, oninput }: {
    table: TableName;
    key: string;
    path: Path;
    state: State;
    errorPath?: string;
    label: string;
    disabled?: boolean;
    choices?: Record<string, string>;
    placeholder?: string;
    oninput?: () => void;
    /** A list of choices that can also say nothing. */
    optional?: boolean;
  } = $props();

  // a table of values (copper_um) has its limits on each of them
  const info = $derived(spec(table, key).values ?? spec(table, key));
  const help = $derived(spec(table, key).description ?? "");
  const view = $derived(fieldView(settings.draft, settings.config?.declared ?? {}, path, state));
  const text = $derived(view.value === null || view.value === undefined ? "" : String(view.value));
  const min = $derived(info.minimum ?? info.exclusiveMinimum);

  function commit(value: unknown) {
    if (value === undefined) unsetPath(settings.draft, path);
    else setPath(settings.draft, path, value);
    oninput?.();
  }

  const confirm = () => confirmValue(settings.draft, path, state);

  onMount(() => {
    settings.confirmers.add(confirm);
    return () => settings.confirmers.delete(confirm);
  });

  const pick = (value: string) => (node: HTMLSelectElement) => {
    node.selectedIndex = [...node.options].findIndex((o) => o.value === value);
  };
</script>

<!-- a click in a field does not also pick its row -->
<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
<div class={["field", { "has-err": errorPath && settings.errorsAt(errorPath).length }]} data-path={errorPath || null}
  onclick={(e) => e.stopPropagation()}>
  {#if info.enum}
    <select aria-label={label} title={help} {disabled} {@attach pick(text)} onchange={(e) => {
      const chosen = e.currentTarget.value;
      commit(chosen === "" ? undefined : info.type === "integer" ? Number(chosen) : chosen);
    }}>
      {#if optional}<option value="">{placeholder}</option>{/if}
      {#each info.enum as option (option)}<option value={option}>{choices[option] ?? option}</option>{/each}
    </select>
  {:else if info.type === "boolean"}
    <label class="box"><input type="checkbox" aria-label={label} title={help} {disabled} checked={view.value === true}
      onchange={(e) => commit(e.currentTarget.checked)} /></label>
  {:else if info.type === "number" || info.type === "integer"}
    <input type="number" class="num" aria-label={label} title={help} {disabled} {placeholder} {min} max={info.maximum}
      step="any" {@attach keepValue(text)}
      oninput={(e) => {
        const t = e.currentTarget.value.trim();
        commit(t === "" ? undefined : Number(t));
      }} />
  {:else}
    <input type="text" aria-label={label} title={help} {disabled} {placeholder} {@attach keepValue(text)}
      oninput={(e) => commit(e.currentTarget.value === "" ? undefined : e.currentTarget.value)} />
  {/if}
  <ProvenanceChip source={view.source} why={view.why} {help} {label} onconfirm={confirm} />
  {#if errorPath}<Errors path={errorPath} />{/if}
</div>

<style>
  .field { display: inline-flex; flex-direction: column; align-items: flex-start; gap: 4px; min-width: 0; max-width: 100%; }
  .box { display: inline-flex; align-items: center; justify-content: center; min-width: var(--target); min-height: var(--target); }
</style>
