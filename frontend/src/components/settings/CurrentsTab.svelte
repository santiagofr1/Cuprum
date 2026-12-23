<script lang="ts">
  // DC current cases. Each case injects current at pads of one net; the sum must be 0.
  import { onDestroy, untrack } from "svelte";
  import type { Board } from "../../api/client";
  import type { ClickInfo } from "../../board/types";
  import { addPoint, dirOf, forget, propose, removePoint, sumState } from "../../settings/currents";
  import type { Case } from "../../settings/draft";
  import { settings } from "../../settings/store.svelte";
  import CaseDetail from "./CaseDetail.svelte";
  import NewCase from "./NewCase.svelte";

  const STRINGS = {
    newCase: "New case",
    none: "No cases yet. Create one with \"New case\".",
    states: { ok: "sum 0", bad: "sum not 0", warn: "no amps", empty: "no points" },
    wrongNet: (pad: string, net: string, want: string) => `Pad ${pad} is on net "${net}", not "${want}". Ignored.`,
    notPad: "There is no pad there. Click a pad.",
    wrongCopper: (net: string, want: string) => `That copper belongs to "${net || "no net"}", not "${want}". Ignored.`,
    removed: (pad: string) => `Pad ${pad} removed from the case.`,
  };

  let { board }: { board: Board } = $props();

  const st = $derived(settings.cur);
  const cases = $derived(settings.draft.currents);
  const current = $derived(st.selected === null ? undefined : cases[st.selected]);
  // bumped when the board is drawn again: the marks are put back
  let drawn = $state(0);

  function stop() {
    st.mode = null;
    st.msg = "";
  }

  function select(i: number) {
    stop();
    st.selected = i;
    const c = cases[i];
    if (c) settings.selectNet(c.net);
  }

  function pick(info: ClickInfo) {
    const c = current;
    if (!c) return;
    st.msg = "";
    if (st.mode === "pad") {
      if (info.kind !== "pad") st.msg = STRINGS.notPad;
      else if (info.netName !== c.net) st.msg = STRINGS.wrongNet(info.pad!, info.netName!, c.net);
      else if (c.injections.some((x) => x.pad === info.pad)) {
        removePoint(st, c, c.injections.findIndex((x) => x.pad === info.pad));
        st.msg = STRINGS.removed(info.pad!);
      } else addPoint(st, c, { pad: info.pad, amps: 0 });
    } else if (st.mode === "free") {
      if (info.kind === "none" || info.netName !== c.net) st.msg = STRINGS.wrongCopper(info.netName ?? "", c.net);
      else addPoint(st, c, { x: info.x, y: info.y, layer: info.layer, amps: 0 });
    }
  }

  function setMode(mode: "pad" | "free") {
    const next = st.mode === mode ? null : mode;
    stop();
    st.mode = next;
  }

  function create(name: string, net: string) {
    const made: Case = { name, net, injections: [] };
    forget(st, made);
    cases.push(made);
    propose(st, cases[cases.length - 1], settings.config!.pad_proposals[net] || []);
    st.creating = false;
    select(cases.length - 1);
  }

  function remove() {
    const i = st.selected!;
    stop();
    st.selected = null;
    cases.splice(i, 1);
  }

  $effect(() => {
    const drawing = settings.drawing;
    if (!drawing) return;
    const again = () => untrack(() => drawn++);
    drawing.addEventListener("board", again);
    return () => drawing.removeEventListener("board", again);
  });

  $effect(() => {
    settings.drawing?.setPicker(st.mode && current ? pick : null);
  });

  // the points of the selected case on the board: green in, orange out
  $effect(() => {
    void drawn;
    const drawing = settings.drawing;
    if (!drawing) return;
    drawing.clearMarks();
    current?.injections.forEach((inj, j) => {
      const p = inj.pad ? board.pads.find((q) => q.id === inj.pad) : inj;
      if (p) drawing.mark(`inj-${j}`, p.x!, p.y!, dirOf(st, current, inj) > 0 ? "in" : "out", 2);
    });
  });

  onDestroy(() => {
    settings.cur.mode = null;
    settings.drawing?.setPicker(null);
    settings.drawing?.clearMarks();
  });
</script>

<svelte:window onkeydown={(e) => { if (e.key === "Escape" && st.mode) stop(); }} />

{#if cases.length}
  <div class="case-list">
    {#each cases as c, i (c)}
      {const state = $derived(c.injections.length ? sumState(c) : "empty")}
      <button type="button" class={["case-item", state, { sel: i === st.selected }]} aria-pressed={i === st.selected}
        data-case={c.name} onclick={() => select(i)}>
        <span class="dot" aria-hidden="true"></span><span class="name">{c.name}</span><span class="muted mono">{c.net}</span>
        <span class="muted small">{STRINGS.states[state]}</span>
        {#if c.scenario && c.scenario !== "main"}<span class="muted scen">{c.scenario}</span>{/if}
      </button>
    {/each}
  </div>
{:else}
  <p class="muted">{STRINGS.none}</p>
{/if}
{#if st.creating}
  <NewCase oncreate={create} oncancel={() => (st.creating = false)} />
{:else}
  <button type="button" id="case-new" onclick={() => (st.creating = true)}>{STRINGS.newCase}</button>
{/if}
{#if current && st.selected !== null}
  {#key current}
    <CaseDetail c={current} i={st.selected} {board} onsetmode={setMode} ondelete={remove} />
  {/key}
{/if}
