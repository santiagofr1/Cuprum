<script lang="ts">
  // Heatsink data of a part: θjc, θcs, the name of its heatsink and the θsa of that heatsink.
  import { onMount } from "svelte";
  import type { components } from "../../api/schema";
  import { fieldView, getPath, P, setPath, unmark, unsetPath } from "../../settings/draft";
  import { keepValue } from "../../settings/inputs";
  import { settings } from "../../settings/store.svelte";
  import ProvenanceChip from "../ProvenanceChip.svelte";
  import Errors from "./Errors.svelte";
  import Field from "./Field.svelte";

  const STRINGS = {
    hint: "Tj = ambient + θsa × power of every part on the heatsink + P × (θcs + θjc). θsa is for the airflow you have.",
    thetaJc: "θjc",
    thetaCs: "θcs",
    thetaSa: "θsa",
    unit: "K/W",
    name: "Heatsink name",
    ownSink: "its own heatsink, named after the part",
    saWhy: (name: string) => `heatsink '${name}' to ambient`,
    shared: (refs: string[]) => `shared by ${refs.join(", ")}`,
  };

  let { part, mounted }: { part: components["schemas"]["PartRow"]; mounted: boolean } = $props();

  type PartRow = components["schemas"]["PartRow"];
  const ref = $derived(part.ref);
  const isMounted = (p: PartRow) => (getPath(settings.draft, ["parts", p.ref, "heatsink"]) ?? p.heatsink.value) === true;
  const sinkOf = (r: string) => (getPath(settings.draft, ["parts", r, "sink"]) as string | undefined) || r;
  const declared = $derived((getPath(settings.draft, ["parts", ref, "sink"]) as string | undefined) || "");
  const name = $derived(sinkOf(ref));
  const onSinks = $derived(settings.config!.parts.filter(isMounted));
  const names = $derived([...new Set([...Object.keys(settings.draft.heatsinks), ...onSinks.map((p) => sinkOf(p.ref))])].sort());
  const sharing = $derived(onSinks.filter((p) => sinkOf(p.ref) === name).map((p) => p.ref));
  // as the server said, and then what the draft says over it
  const nameView = $derived(fieldView(settings.draft, settings.config!.declared, ["parts", ref, "sink"],
    { value: declared || null, source: "default", why: STRINGS.ownSink }));

  function setName(text: string) {
    const t = text.trim();
    if (t && t !== ref) setPath(settings.draft, ["parts", ref, "sink"], t);
    else unsetPath(settings.draft, ["parts", ref, "sink"]);
  }

  const confirm = () => unmark(settings.draft, ["parts", ref, "sink"]);
  onMount(() => {
    settings.confirmers.add(confirm);
    return () => settings.confirmers.delete(confirm);
  });
</script>

<div class="hs-editor">
  <p class="muted small">{STRINGS.hint}</p>
  <div class="hs-line">
    {#each [["theta_jc", STRINGS.thetaJc], ["theta_cs", STRINGS.thetaCs]] as const as [key, label] (key)}
      <span class="muted">{label}</span>
      <Field table="TomlPartSettings" {key} label="{label} {ref}" path={["parts", ref, key]} state={part[key]}
        errorPath={P.part(ref, key)} />
      <span class="muted">{STRINGS.unit}</span>
    {/each}
  </div>
  <div class="hs-line">
    <span class="muted">{STRINGS.name}</span>
    <span class="field" data-path={P.part(ref, "sink")}>
      <input type="text" class="sink-name" aria-label="{STRINGS.name} {ref}" placeholder={ref} {@attach keepValue(declared)}
        oninput={(e) => setName(e.currentTarget.value)} onblur={(e) => (e.currentTarget.value = declared)} />
      {#if nameView.source === "proposed"}
        <ProvenanceChip source="proposed" why={nameView.why} label="{STRINGS.name} {ref}" onconfirm={confirm} />
      {:else}
        <ProvenanceChip source={declared ? "declared" : "default"} why={declared ? "" : STRINGS.ownSink} />
      {/if}
      <Errors path={P.part(ref, "sink")} />
    </span>
  </div>
  <div class="chips">
    {#if mounted}
      {#each names as n (n)}
        <button type="button" class={["chip", { on: n === name }]} aria-pressed={n === name} data-sink={n}
          onmousedown={(e) => e.preventDefault()}
          onclick={(e) => {
            const input = e.currentTarget.closest(".hs-editor")!.querySelector<HTMLInputElement>(".sink-name")!;
            input.value = n === ref ? "" : n;
            setName(n);
          }}>{n}</button>
      {/each}
    {/if}
  </div>
  {#if mounted}
    <div class="hs-line">
      <span class="hs-sa">
        <span class="muted">{STRINGS.thetaSa}</span>
        {#key name}
          <Field table="TomlHeatsinkSettings" key="theta_sa" label="{STRINGS.thetaSa} {name}"
            path={["heatsinks", name, "theta_sa"]} state={{ value: null, source: "missing", why: STRINGS.saWhy(name) }}
            errorPath={P.heatsink(name, "theta_sa")} />
        {/key}
        <span class="muted">{STRINGS.unit}</span>
      </span>
      <span class="muted small hs-shared">{sharing.length > 1 ? STRINGS.shared(sharing) : ""}</span>
    </div>
  {/if}
</div>
