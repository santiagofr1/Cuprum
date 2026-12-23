<script lang="ts">
  // The selected finding: what it says, what it rests on, and what can be done about it.
  import { findingText, hasPlace } from "../../review/logic";
  import { review } from "../../review/store.svelte";
  import ProvenanceChip from "../ProvenanceChip.svelte";

  const STRINGS = {
    title: "Inspector",
    severity: { error: "Error", warning: "Warning", info: "Note" },
    newTag: "new",
    inputs: "Inputs used",
    noInputs: "No declared or inferred value: it comes from the board itself.",
    accept: "Accept with reason",
    reason: "Why this is fine",
    save: "Accept",
    change: "Change reason",
    accepted: "Accepted",
    nextRun: "It counts from the next run.",
    show: "Show in KiCad",
    previous: "Previous",
    next: "Next",
    of: (n: number, m: number) => `Finding ${n} · ${m} shown`,
  };

  const item = $derived(review.finding!);
  const finding = $derived(item.finding);
  const text = $derived(findingText(finding.message));
  const reason = $derived(review.reason(finding));
  const inRun = $derived(typeof (finding.data as { accepted?: unknown }).accepted === "string");
  // nothing a what-if run found is accepted for the board
  const acceptable = $derived(!review.run?.what_if && (finding.severity !== "info" || reason !== null));
  const inputs = $derived(finding.provenance as { what: string; source: string }[]);

  let draft = $state("");
  let error = $state("");
  let box = $state.raw<HTMLTextAreaElement>();

  $effect(() => {
    void review.selected;
    draft = "";
    error = "";
  });

  let asked = review.reasonAsked;
  $effect(() => {
    if (review.reasonAsked === asked || !box) return;
    asked = review.reasonAsked;
    box.focus();
  });

  async function accept(e: SubmitEvent) {
    e.preventDefault();
    error = await review.accept(finding.id, draft);
    if (!error) draft = "";
  }
</script>

<aside aria-label={STRINGS.title} id="finding-inspector" data-id={finding.id}>
  <h2 class="muted">{STRINGS.of(item.n, review.visible.length)}</h2>
  <p class="sev {finding.severity}">{STRINGS.severity[finding.severity]}{finding.new ? ` · ${STRINGS.newTag}` : ""}</p>
  <p class="muted check">{item.check.group} · {item.check.title}</p>
  <h3>{text.title}</h3>
  {#if text.body}<p>{text.body}</p>{/if}

  <h4>{STRINGS.inputs}</h4>
  {#if inputs.length}
    <ul>
      {#each inputs as p, i (i)}
        <li><span>{p.what}</span><ProvenanceChip source={p.source.split(" ")[0]} why={p.source} label={p.what} /></li>
      {/each}
    </ul>
  {:else}
    <p class="muted">{STRINGS.noInputs}</p>
  {/if}

  {#if reason !== null}
    <div id="accepted-reason">
      <h4>{STRINGS.accepted}</h4>
      <p>{reason}</p>
      {#if !inRun}<p class="muted">{STRINGS.nextRun}</p>{/if}
    </div>
  {/if}
  {#if acceptable}
    <form onsubmit={accept}>
      <label for="accept-reason">{reason === null ? STRINGS.accept : STRINGS.change}</label>
      <textarea id="accept-reason" rows="3" placeholder={STRINGS.reason} bind:value={draft} bind:this={box}></textarea>
      <button type="submit" id="accept-btn" disabled={!draft.trim()}>{STRINGS.save}</button>
      {#if error}<p class="err" role="alert">{error}</p>{/if}
    </form>
  {/if}

  {#if review.kicad && hasPlace(finding)}
    <button type="button" id="kicad-show" onclick={() => review.showInKicad(finding.id)}>{STRINGS.show}</button>
  {/if}
  {#if review.kicadMessage}<p class="muted" role="status">{review.kicadMessage}</p>{/if}

  <div class="nav">
    <button type="button" id="prev-finding" aria-keyshortcuts="K" onclick={() => review.step(-1)}>{STRINGS.previous}</button>
    <button type="button" id="next-finding" aria-keyshortcuts="J" onclick={() => review.step(1)}>{STRINGS.next}</button>
  </div>
</aside>

<style>
  aside { background: var(--panel); border-left: 1px solid var(--line); padding: 16px; overflow: auto; min-width: 0;
    overflow-wrap: anywhere; }
  aside > * + * { margin-top: 8px; }
  h2 { font-size: 12px; text-transform: uppercase; letter-spacing: .06em; }
  h3 { font-size: 15px; }
  h4 { font-size: 12px; color: var(--muted); padding-top: 8px; }
  .sev { font-weight: 600; }
  .sev.error { color: var(--fail); }
  .sev.warning { color: var(--warn); }
  .sev.info { color: var(--info); }
  .check { font-size: 12px; }
  ul { list-style: none; margin: 0; padding: 0; }
  li { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; padding: 4px 0;
    border-top: 1px solid var(--line); }
  form { display: flex; flex-direction: column; gap: 8px; align-items: flex-start; }
  textarea { width: 100%; padding: 6px 8px; background: var(--bg); color: var(--text); border: 1px solid var(--line);
    border-radius: 6px; font: inherit; resize: vertical; }
  .err { color: var(--fail); }
  .nav { display: flex; gap: 8px; padding-top: 8px; }
</style>
