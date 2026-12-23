<script lang="ts">
  import { tick, untrack } from "svelte";
  import * as api from "../api/client";
  import { ago } from "../lib/ago";
  import Icon from "./Icon.svelte";

  const STRINGS = {
    title: "Open a KiCad project",
    close: "Close",
    searchLabel: "Search projects by name or folder",
    in: "in:",
    change: "change",
    changeTitle: "Search in the folder being browsed",
    loading: "Loading board and schematic…",
    loadError: "Could not open the project",
    recent: "Recent",
    browse: "Browse",
    up: "Up",
    hidden: "hidden folders",
    noResults: "No projects found",
    searching: "Searching…",
    truncated: "Showing the first results; narrow the search",
    noRecent: "No recent projects",
    empty: "Empty folder",
    remove: "Remove",
    missing: "missing",
    kicad: "KiCad",
  };

  let { visible, hasProject, onopened, onclose, beforeopen = () => true }: {
    visible: boolean;
    hasProject: boolean;
    onopened: (data: api.Opened) => void | Promise<void>;
    onclose: () => void;
    beforeopen?: () => boolean;
  } = $props();

  let input: HTMLInputElement;
  let list = $state<HTMLDivElement>();
  let query = $state("");
  let root = $state<string | null>(null); // search root (null = server default, the home folder)
  let home: string | null = null;
  let folder = $state.raw<api.Folder | null>(null);
  let hidden = $state(false);
  let recents = $state.raw<api.Recent[]>([]);
  let found = $state.raw<api.Search | null>(null); // null: nothing searched
  let searching = $state(false);
  let searchError = $state("");
  let active = $state(-1);
  let error = $state("");
  let busy = $state(false);
  let timer: ReturnType<typeof setTimeout> | null = null;
  let seq = 0;

  const crumbs = $derived.by(() => {
    const parts = (folder?.dir ?? "").split("/").filter(Boolean);
    return [{ label: "/", path: "/" }, ...parts.map((label, i) => ({ label, path: "/" + parts.slice(0, i + 1).join("/") }))];
  });

  $effect(() => {
    if (visible) untrack(() => void show());
  });

  async function show() {
    error = "";
    busy = false;
    await tick();
    input.focus();
    await Promise.all([loadRecent(), browse(folder?.dir ?? null)]);
    if (root === null) root = home;
  }

  async function open(path: string) {
    if (!beforeopen()) return;
    error = "";
    busy = true;
    try {
      const data = await api.open(path);
      onclose();
      await onopened(data);
    } catch (e) {
      error = `${STRINGS.loadError}: ${(e as Error).message}`;
    } finally {
      busy = false;
    }
  }

  // ---- search ----
  function schedule() {
    if (timer) clearTimeout(timer);
    timer = setTimeout(() => void search(), 300);
  }

  async function search() {
    if (timer) clearTimeout(timer);
    timer = null;
    const q = query.trim();
    const mine = ++seq;
    found = null;
    searchError = "";
    active = -1;
    searching = !!q;
    if (!q) return;
    try {
      const data = await api.search(q, root);
      if (mine !== seq) return;
      found = data;
      active = data.results.length ? 0 : -1;
    } catch (e) {
      if (mine === seq) searchError = (e as Error).message;
    } finally {
      if (mine === seq) searching = false;
    }
  }

  async function key(e: KeyboardEvent) {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      const n = found?.results.length ?? 0;
      if (!n) return;
      e.preventDefault();
      active = (active + (e.key === "ArrowDown" ? 1 : n - 1)) % n;
      await tick();
      list?.querySelector(".active")?.scrollIntoView({ block: "nearest" });
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (timer) await search(); // a pending debounce: search first
      const r = found?.results[Math.max(active, 0)];
      if (r) await open(r.pro);
    }
  }

  // ---- recent ----
  async function loadRecent() {
    try {
      recents = await api.recent();
    } catch {
      recents = []; // shown empty
    }
  }

  async function remove(pro: string) {
    try {
      recents = await api.removeRecent(pro);
    } catch (e) {
      error = (e as Error).message;
    }
  }

  // ---- browse ----
  async function browse(dir: string | null) {
    try {
      folder = await api.browse(dir, hidden);
    } catch (e) {
      error = (e as Error).message;
      return;
    }
    error = "";
    home ??= folder.dir;
  }

  function changeRoot() {
    root = folder?.dir ?? null;
    void search();
  }

  function escape(e: KeyboardEvent) {
    if (e.key === "Escape" && visible && hasProject) onclose();
  }
</script>

<svelte:window onkeydown={escape} />

<section id="picker" hidden={!visible} aria-labelledby="pk-title">
  <div class="column">
    <div class="head">
      <h1 id="pk-title">{STRINGS.title}</h1>
      {#if hasProject}
        <button id="pk-close" type="button" onclick={onclose}><Icon name="close" />{STRINGS.close}</button>
      {/if}
    </div>
    <div class={{ busy }} inert={busy}>
      <input id="pk-search" type="search" autocomplete="off" aria-label={STRINGS.searchLabel} placeholder={STRINGS.searchLabel}
        bind:this={input} bind:value={query} oninput={schedule} onkeydown={key} />
      <div class="root muted">
        {STRINGS.in} <span class="mono">{root ?? ""}</span>
        <button id="pk-root-change" type="button" title={STRINGS.changeTitle} onclick={changeRoot}>{STRINGS.change}</button>
      </div>
      {#if searching || searchError || found}
        <div id="pk-results" class="list" bind:this={list}>
          {#if searching}
            <p class="empty">{STRINGS.searching}</p>
          {:else if searchError}
            <p class="empty">{searchError}</p>
          {:else if found}
            {#each found.results as r, i (r.pro)}
              <button type="button" class={["row", { active: i === active }]} data-pro={r.pro} onclick={() => open(r.pro)}>
                <Icon name="project" />
                <span class="main"><span class="name">{r.name}</span><span class="path">{r.dir}</span></span>
              </button>
            {:else}
              <p class="empty">{STRINGS.noResults}</p>
            {/each}
            {#if found.truncated}<p class="empty">{STRINGS.truncated}</p>{/if}
          {/if}
        </div>
      {/if}
    </div>
    {#if busy}<p id="pk-progress" role="status">{STRINGS.loading}</p>{/if}
    {#if error}<p id="pk-error" role="alert">{error}</p>{/if}
    <div class={{ busy }} inert={busy}>
      <h2>{STRINGS.recent}</h2>
      <div id="pk-recent" class="list">
        {#each recents as r (r.pro)}
          <div class={["line", { gone: !r.exists }]}>
            <button type="button" class="row" data-pro={r.pro} disabled={!r.exists} onclick={() => open(r.pro)}>
              <Icon name="project" />
              <span class="main"><span class="name">{r.name}</span><span class="path">{r.pro}</span></span>
              <span class="time muted">{r.exists ? ago(r.opened_at) : STRINGS.missing}</span>
            </button>
            {#if !r.exists}
              <button type="button" class="remove" onclick={() => remove(r.pro)}>{STRINGS.remove}</button>
            {/if}
          </div>
        {:else}
          <p class="empty">{STRINGS.noRecent}</p>
        {/each}
      </div>
      <h2>{STRINGS.browse}</h2>
      <div class="bar">
        <button id="pk-up" type="button" disabled={!folder?.parent} onclick={() => folder?.parent && browse(folder.parent)}>
          <Icon name="up" />{STRINGS.up}
        </button>
        <div id="pk-crumbs" class="crumbs">
          {#each crumbs as c, i (c.path)}
            {#if i > 1}<span class="muted">/</span>{/if}
            <button type="button" onclick={() => browse(c.path)}>{c.label}</button>
          {/each}
        </div>
        <label><input id="pk-hidden" type="checkbox" bind:checked={hidden} onchange={() => browse(folder?.dir ?? null)} /> {STRINGS.hidden}</label>
      </div>
      <div id="pk-browse" class="list">
        {#each folder?.entries ?? [] as x (x.path)}
          <button type="button" class="row" data-path={x.path} onclick={() => (x.kind === "dir" ? browse(x.path) : open(x.path))}>
            <Icon name={x.kind === "dir" ? "folder" : "project"} />
            <span class="main"><span class={{ name: x.kind !== "dir" }}>{x.name}</span></span>
            {#if x.kind === "dir" && x.has_project}<span class="tag">{STRINGS.kicad}</span>{/if}
          </button>
        {:else}
          <p class="empty">{STRINGS.empty}</p>
        {/each}
      </div>
    </div>
  </div>
</section>

<style>
  section { position: absolute; inset: 0; z-index: 20; background: var(--bg); overflow: auto; }
  .column { width: 760px; max-width: calc(100% - 32px); margin: 0 auto; padding: 32px 0 64px; }
  .head { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 16px; }
  h1 { font-size: 22px; font-weight: 600; }
  h2 { font-size: 12px; text-transform: uppercase; letter-spacing: .06em; color: var(--muted); margin: 28px 0 8px; }
  input[type="search"] {
    width: 100%; min-height: var(--target); background: var(--panel-2); color: var(--text); border: 1px solid var(--line);
    border-radius: 6px; padding: 10px 12px; font: inherit; font-size: 15px;
  }
  .root { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; font-size: 12px; margin-top: 6px; overflow-wrap: anywhere; }
  .root button { color: var(--accent); }
  .list { margin-top: 8px; border: 1px solid var(--line); border-radius: 6px; background: var(--panel); }
  .list > :not(:last-child) { border-bottom: 1px solid var(--line); }
  .line { display: flex; align-items: center; gap: 8px; }
  .row {
    width: 100%; justify-content: flex-start; gap: 10px; text-align: left; border: 0; border-radius: 0; background: none;
    padding: 8px 12px;
  }
  .line .row { flex: 1; min-width: 0; }
  .row:hover:not(:disabled), .row.active { background: #22262d; }
  .row.active { box-shadow: inset 2px 0 0 var(--accent); }
  .gone { padding-right: 8px; }
  .gone .row { opacity: .6; }
  .main { flex: 1; min-width: 0; display: flex; flex-direction: column; }
  .name { font-weight: 600; }
  .path { color: var(--muted); font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .time { font-size: 12px; white-space: nowrap; }
  .tag { font-size: 11px; color: var(--accent); border: 1px solid var(--accent); border-radius: 3px; padding: 0 5px; }
  .empty { padding: 12px; color: var(--muted); font-size: 13px; }
  .bar { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; }
  .crumbs { flex: 1; display: flex; flex-wrap: wrap; align-items: center; min-width: 0; }
  .crumbs button { border-color: transparent; background: none; padding: 6px; overflow-wrap: anywhere; }
  .bar label { display: flex; align-items: center; gap: 8px; min-height: var(--target); }
  #pk-progress { margin-top: 12px; color: var(--accent); }
  #pk-error { margin-top: 12px; color: var(--fail); overflow-wrap: anywhere; }
  .busy { opacity: .5; }
</style>
