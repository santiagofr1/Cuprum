<script lang="ts">
  // Name and net of a new current case.
  import { freeName } from "../../settings/currents";
  import { settings } from "../../settings/store.svelte";

  const STRINGS = {
    name: "Case name",
    net: "Net",
    searchNet: "Search net…",
    create: "Create",
    cancel: "Cancel",
    chosen: (net: string) => `Net: ${net}`,
    noChosen: "No net chosen",
    needName: "Enter a name and choose a net.",
    dupName: "A case with that name already exists.",
  };

  let { oncreate, oncancel }: { oncreate: (name: string, net: string) => void; oncancel: () => void } = $props();

  let name = $state("");
  let search = $state("");
  let filter = $state("");
  let chosen = $state(""); // the net picked; the highlight in the list is only the Enter target
  let index = $state(-1);
  let error = $state("");
  let list: HTMLSelectElement;

  const names = $derived(settings.config!.nets.map((n) => n.name).filter((n) => !n.startsWith("unconnected-")));
  const shown = $derived(names.filter((n) => n.toLowerCase().includes(filter)));

  $effect(() => {
    void shown;
    list.selectedIndex = chosen ? shown.indexOf(chosen) : index;
  });

  function choose(net: string) {
    chosen = net;
    search = net; // the list stays as filtered
    error = "";
  }

  function create() {
    const nm = name.trim(), net = chosen || (shown.length === 1 ? shown[0] : "");
    if (!nm || !net) error = STRINGS.needName;
    else if (settings.draft.currents.some((c) => c.name === nm)) error = STRINGS.dupName;
    else oncreate(nm, net);
  }

  function enter(e: KeyboardEvent) {
    if (e.key !== "Enter") return;
    e.preventDefault();
    const net = shown[Math.max(list.selectedIndex, 0)];
    if (net) choose(net);
  }

  function onSearch() {
    chosen = "";
    filter = search.trim().toLowerCase();
    index = filter && shown.length ? 0 : -1;
  }

  function searchKey(e: KeyboardEvent) {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return enter(e);
    e.preventDefault();
    if (!shown.length) return;
    index = Math.min(Math.max(list.selectedIndex + (e.key === "ArrowDown" ? 1 : -1), 0), shown.length - 1);
    list.selectedIndex = index;
  }

  const option = (e: Event) => (e.target instanceof HTMLOptionElement ? e.target.value : "");
</script>

<div class="panel-box">
  <input type="text" id="case-name" aria-label={STRINGS.name} placeholder={STRINGS.name} class="wide" bind:value={name}
    onkeydown={(e) => { if (e.key === "Enter") create(); }} />
  <input type="search" id="case-search" aria-label={STRINGS.searchNet} placeholder={STRINGS.searchNet} class="wide"
    bind:value={search} oninput={onSearch} onkeydown={searchKey} />
  <!-- svelte-ignore a11y_click_events_have_key_events -->
  <select size="6" class="wide" aria-label={STRINGS.net} bind:this={list} onkeydown={enter}
    onclick={(e) => { const net = option(e); if (net) choose(net); }}
    ondblclick={(e) => {
      const net = option(e);
      if (!net) return;
      choose(net);
      if (!name.trim()) name = freeName(settings.draft.currents, net);
      create();
    }}>
    {#each shown as net (net)}<option value={net}>{net}</option>{/each}
  </select>
  <div id="case-net-chosen" class="muted small">{chosen ? STRINGS.chosen(chosen) : STRINGS.noChosen}</div>
  {#if error}<div class="msg err" role="alert">{error}</div>{/if}
  <div class="btns">
    <button type="button" class="primary" id="case-create" onclick={create}>{STRINGS.create}</button>
    <button type="button" onclick={oncancel}>{STRINGS.cancel}</button>
  </div>
</div>
