<script lang="ts">
  // Kind and highest voltage of every net; clicking a row selects the net on the board.
  import { untrack } from "svelte";
  import { getPath, P } from "../../settings/draft";
  import { settings } from "../../settings/store.svelte";
  import Field from "./Field.svelte";
  import HiddenMarks from "./HiddenMarks.svelte";

  const STRINGS = {
    filter: "Filter nets…",
    onlyPower: "power and analog only",
    net: "Net",
    kind: "Kind",
    vmax: "V max",
    none: "No net matches",
    low: (v: number) => `can reach ${v} V`,
    kinds: { power: "power", ground: "ground", switching: "switching", analog: "analog",
      highspeed: "high speed", signal: "signal" },
  };
  const SHOWN = ["power", "analog", "switching"];

  let text = $state("");
  let only = $state(true);
  let selected = $state("");

  const rows = $derived.by(() => {
    const nets = settings.config!.nets, wanted = text.trim().toLowerCase(), power = only;
    // a row does not leave the list while its kind is being edited
    return untrack(() => nets.filter((n) => {
      const kind = (getPath(settings.draft, ["nets", n.name, "kind"]) ?? n.kind.value) as string;
      return (!power || SHOWN.includes(kind)) && (!wanted || n.name.toLowerCase().includes(wanted));
    }));
  });

  function select(name: string) {
    selected = name;
    settings.selectNet(name);
  }
</script>

<div class="toolbar">
  <input type="search" class="filter" aria-label={STRINGS.filter} placeholder={STRINGS.filter} bind:value={text} />
  <label class="inline"><input type="checkbox" bind:checked={only} />{STRINGS.onlyPower}</label>
</div>
<table class="grid nets">
  <thead><tr><th>{STRINGS.net}</th><th>{STRINGS.kind}</th><th>{STRINGS.vmax}</th></tr></thead>
  <tbody>
    {#each rows as n (n.name)}
      <tr class={["pick", { sel: selected === n.name }]} data-net={n.name} onclick={() => select(n.name)}>
        <td class="name">
          <button type="button" class="rowname mono" title={n.name}>{n.name}</button>
          {#if n.v_low}<div class="msg err small v-low" title={n.v_low.why}>{STRINGS.low(n.v_low.value)}</div>{/if}
          <HiddenMarks table={["nets", n.name]} keys={["v_min", "moves_with"]} />
        </td>
        <td><Field table="TomlNetSettings" key="kind" label="{STRINGS.kind} {n.name}" path={["nets", n.name, "kind"]}
          state={n.kind} errorPath={P.net(n.name, "kind")} choices={STRINGS.kinds} /></td>
        <td><Field table="TomlNetSettings" key="v_max" label="{STRINGS.vmax} {n.name}" path={["nets", n.name, "v_max"]}
          state={n.v_max} errorPath={P.net(n.name, "v_max")} /></td>
      </tr>
    {:else}
      <tr><td colspan="3" class="muted">{STRINGS.none}</td></tr>
    {/each}
  </tbody>
</table>
