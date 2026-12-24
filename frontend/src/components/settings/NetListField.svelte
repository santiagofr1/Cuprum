<script lang="ts">
  // The nets of one side of a barrier: chips to remove them and a list to add more.
  import { onMount } from "svelte";
  import { confirmValue, fieldView, getPath, setPath, unsetPath, type Path, type State } from "../../settings/draft";
  import { spec } from "../../settings/schema";
  import { settings } from "../../settings/store.svelte";
  import ProvenanceChip from "../ProvenanceChip.svelte";
  import Errors from "./Errors.svelte";

  const STRINGS = {
    add: "Add net…",
    remove: "Remove net",
    why: "the nets on this side of the barrier",
  };

  let { path, errorPath, label, taken }: {
    path: Path;
    errorPath: string;
    label: string;
    /** Nets on the other side. */
    taken: string[];
  } = $props();

  const given: State = { value: null, source: "missing", why: STRINGS.why };
  const nets = $derived((getPath(settings.draft, path) as string[] | undefined) ?? []);
  const view = $derived(fieldView(settings.draft, settings.config?.declared ?? {}, path, given));
  const free = $derived(settings.config!.nets.map((n) => n.name).filter((n) => !nets.includes(n) && !taken.includes(n)));

  function put(next: string[]) {
    if (next.length) setPath(settings.draft, path, next);
    else unsetPath(settings.draft, path);
  }

  const confirm = () => confirmValue(settings.draft, path, given);
  onMount(() => {
    settings.confirmers.add(confirm);
    return () => settings.confirmers.delete(confirm);
  });
</script>

<div class={["nets-field", { "has-err": settings.errorsAt(errorPath).length }]} data-path={errorPath}>
  <div class="chips">
    {#each nets as net (net)}
      <button type="button" class="chip on mono" data-net={net} aria-label="{STRINGS.remove} {net}"
        onclick={() => put(nets.filter((n) => n !== net))}>{net} ×</button>
    {/each}
    <select aria-label={label} title={spec("TomlBarrierSettings", "a").description} onchange={(e) => {
      const net = e.currentTarget.value;
      e.currentTarget.value = "";
      if (net) put([...nets, net]);
    }}>
      <option value="">{STRINGS.add}</option>
      {#each free as net (net)}<option value={net}>{net}</option>{/each}
    </select>
    <ProvenanceChip source={view.source} why={view.why} {label} onconfirm={confirm} />
  </div>
  <Errors path={errorPath} />
</div>
