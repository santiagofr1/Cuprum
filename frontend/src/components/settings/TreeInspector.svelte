<script lang="ts">
  // Every field of the selected block of the power tree.
  import { confirmValue } from "../../settings/draft";
  import data from "../../settings/schema.json";
  import { spec } from "../../settings/schema";
  import { settings } from "../../settings/store.svelte";
  import { fieldState, GROUP, needed, TABLE, treeNodes } from "../../settings/tree";
  import ProvenanceChip from "../ProvenanceChip.svelte";
  import AmpsField from "./AmpsField.svelte";
  import Errors from "./Errors.svelte";
  import Field from "./Field.svelte";
  import PadsField from "./PadsField.svelte";
  import type { Board } from "../../api/client";

  const STRINGS = {
    kinds: { source: "Source", regulator: "Regulator", link: "Series link", load: "Load" },
    needed: (field: string) => `${field}: needed to compute the tree`,
    confirm: "Confirm values",
    remove: "Remove",
    restore: "Restore",
    enabled: "enabled",
    on: "a series link",
  };

  let { board }: { board: Board } = $props();

  const tree = $derived(settings.tree ?? settings.config!.tree);
  const inferred = $derived(settings.config!.regulators);
  const block = $derived(treeNodes(settings.draft, tree, inferred).find((b) => b.id === settings.treeSel));
  const group = $derived(block && GROUP[block.kind]);
  const table = $derived(block && group ? settings.draft[group][block.name] : undefined);
  const keys = $derived(group ? Object.keys(data[TABLE[group]]) : []);
  const missing = $derived(block ? needed(block.kind, block.name, settings.draft, tree, inferred) : []);
  const off = $derived(table?.enabled === false);
  // a link found in the schematic is removed with enabled = false; a declared block with its table
  const removable = $derived(!!table || block?.kind === "link");

  const state = (key: string) => fieldState(block!.kind, block!.name, key, settings.draft, tree, inferred);

  function confirmAll() {
    for (const key of keys) {
      if (key === "enabled") confirmValue(settings.draft, [group!, block!.name, key], { value: null, source: "", why: "" });
      else confirmValue(settings.draft, [group!, block!.name, key], state(key).state);
    }
  }

  function remove() {
    const links = settings.draft.links, name = block!.name;
    if (off) {
      delete links[name];
    } else if (table) {
      delete settings.draft[group!][name];
      settings.treeSel = null;
    } else {
      links[name] = { enabled: false };
    }
  }
</script>

{#if block && group}
  <div class="setup tree-inspector" data-node={block.id}>
    <div class="head">
      <span class="muted">{STRINGS.kinds[block.kind]}</span> <strong class="mono">{block.name}</strong>
      <ProvenanceChip source={block.source} why={block.why} label={block.name} />
    </div>
    {#each block.lines as line, i (i)}<div class="mono small" data-field="values">{line}</div>{/each}
    {#if block.note}<div class="muted small">{block.note}</div>{/if}
    <Errors path="{group}.{block.name}" />
    {#each missing as field (field)}<div class="needed small">{STRINGS.needed(field)}</div>{/each}
    {#key block.id}
      {#each keys as key (key)}
        {const path = $derived([group, block.name, key])}
        <div class="tree-field" data-key={key}>
          <span class="lbl mono small" title={spec(TABLE[group], key).description}>{key}</span>
          {#if spec(TABLE[group], key).type === "array"}
            <PadsField {board} {path} table={TABLE[group]} field={key} state={state(key).state} />
          {:else if key === "amps"}
            <AmpsField {path} state={state(key).state} />
          {:else if key === "enabled"}
            <label class="inline"><input type="checkbox" aria-label={STRINGS.enabled} checked={!off}
              onchange={(e) => {
                const links = settings.draft.links;
                (links[block.name] ??= {}).enabled = e.currentTarget.checked;
              }} />{STRINGS.on}</label>
          {:else}
            {const view = $derived(state(key))}
            <Field table={TABLE[group]} {key} label="{key} {block.name}" {path} state={view.state}
              placeholder={view.placeholder} errorPath="{group}.{block.name}.{key}" />
          {/if}
        </div>
      {/each}
    {/key}
    <div class="btns">
      <button type="button" id="tree-confirm" onclick={confirmAll}>{STRINGS.confirm}</button>
      {#if removable}
        <button type="button" id="tree-remove" onclick={remove}>{off ? STRINGS.restore : STRINGS.remove}</button>
      {/if}
    </div>
  </div>
{/if}

<style>
  .tree-inspector { background: none; gap: 8px; }
  .head { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
  .needed { color: var(--prov-missing); }
  .tree-field { display: flex; flex-direction: column; gap: 4px; border-top: 1px solid var(--line); padding-top: 8px; }
  .lbl { color: var(--muted); }
</style>
