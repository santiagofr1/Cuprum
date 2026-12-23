<script lang="ts">
  // A new block: its name (sources and loads) or its part (regulators and links).
  import { tick } from "svelte";
  import type { Board } from "../../api/client";
  import { settings } from "../../settings/store.svelte";
  import { GROUP } from "../../settings/tree";
  import type { Kind } from "../../settings/treeLayout";
  import { spec } from "../../settings/schema";

  const STRINGS = {
    add: { source: "Add source", regulator: "Add regulator", link: "Add series link", load: "Add load" },
    name: "Name",
    ref: "Part (reference)",
    type: "Type",
    create: "Create",
    cancel: "Cancel",
    needName: "It needs a name",
    taken: (name: string) => `${name} is already declared`,
    noPart: (name: string) => `Part ${name} does not exist on the board`,
    needType: "Choose its type",
  };
  const KINDS: Kind[] = ["source", "regulator", "link", "load"];

  let { board }: { board: Board } = $props();

  let kind = $state<Kind | null>(null);
  let name = $state("");
  let type = $state("");
  let error = $state("");
  let input = $state.raw<HTMLInputElement>();
  const byRef = $derived(kind === "regulator" || kind === "link");
  const refs = $derived(board.footprints.map((f) => f.ref).sort((a, b) => a.localeCompare(b, undefined, { numeric: true })));

  async function start(k: Kind) {
    kind = k;
    name = type = error = "";
    await tick();
    input?.focus();
  }

  function create(e: SubmitEvent) {
    e.preventDefault();
    const k = kind!, group = GROUP[k], wanted = name.trim();
    if (!wanted) error = STRINGS.needName;
    else if (settings.draft[group][wanted]) error = STRINGS.taken(wanted);
    else if (byRef && !refs.includes(wanted)) error = STRINGS.noPart(wanted);
    else if (k === "regulator" && !type && !settings.config!.regulators.some((r) => r.ref === wanted)) error = STRINGS.needType;
    else {
      // a table without values is not written: a regulator gets its type, a link says it is one
      settings.draft[group][wanted] = k === "link" ? { enabled: true }
        : k === "regulator" ? { type: type || settings.config!.regulators.find((r) => r.ref === wanted)!.type } : {};
      settings.treeSel = `${k}:${wanted}`;
      kind = null;
    }
  }
</script>

<div class="btns">
  {#each KINDS as k (k)}
    <button type="button" id="add-{k}" class={{ on: kind === k }} onclick={() => start(k)}>{STRINGS.add[k]}</button>
  {/each}
</div>
{#if kind}
  <form class="panel-box add" onsubmit={create}>
    <label class="row"><span>{byRef ? STRINGS.ref : STRINGS.name}</span>
      <input type="text" id="tree-name" autocomplete="off" list={byRef ? "tree-refs" : undefined} bind:value={name}
        bind:this={input} />
    </label>
    <datalist id="tree-refs">{#each refs as ref (ref)}<option value={ref}></option>{/each}</datalist>
    {#if kind === "regulator"}
      <label class="row"><span>{STRINGS.type}</span>
        <select id="tree-type" bind:value={type}>
          <option value="">—</option>
          {#each spec("TomlRegulatorSettings", "type").enum! as t (t)}<option value={t}>{t}</option>{/each}
        </select>
      </label>
    {/if}
    {#if error}<div class="field-err" role="alert">{error}</div>{/if}
    <div class="btns">
      <button type="submit" id="tree-create" class="primary">{STRINGS.create}</button>
      <button type="button" onclick={() => (kind = null)}>{STRINGS.cancel}</button>
    </div>
  </form>
{/if}
