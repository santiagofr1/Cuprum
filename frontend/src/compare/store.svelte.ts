// The two runs being compared and what the Compare step shows of them.
import * as api from "../api/client";
import type { BoardDrawing } from "../board/drawing";
import { defaultMap, mapsOf, type GroupMap, type Row } from "../review/logic";
import { views } from "../scales/logic";
import { scales } from "../scales/store.svelte";
import { filtered, numbered, type Comparison, type Filter, type RunInfo } from "./logic";

type Summary = Awaited<ReturnType<typeof api.runSummary>>;

export class CompareStore {
  runs = $state.raw<RunInfo[]>([]);
  /** The runs chosen; null follows the latest and the one before it. */
  beforeId = $state<string | null>(null);
  afterId = $state<string | null>(null);
  result = $state.raw<Comparison | null>(null);
  summaries = $state.raw<{ before: Summary; after: Summary } | null>(null);
  loaded = $state(false);
  error = $state("");
  filter = $state<Filter>("all");
  selected = $state<string | null>(null);
  split = $state(false);
  /** The map of both views; null is the first one, "" none. */
  map = $state<string | null>(null);

  drawing: BoardDrawing | null = null;
  private gen = 0;

  numbered = $derived(numbered(this.result?.findings ?? []));
  visible = $derived(filtered(this.numbered, this.filter));
  finding = $derived(this.visible.find((x) => x.finding.id === this.selected) ?? null);
  beforeMaps = $derived(mapsOf((this.summaries?.before.checks ?? []) as unknown as Row[]));
  afterMaps = $derived(mapsOf((this.summaries?.after.checks ?? []) as unknown as Row[]));
  /** Every map either run has. */
  maps = $derived<GroupMap[]>([...new Map([...this.beforeMaps, ...this.afterMaps].map((o) => [o.id, o])).values()]);
  mapId = $derived(this.map === "" ? ""
    : (this.maps.find((o) => o.id === this.map)?.id ?? defaultMap("Voltage", this.maps)?.id ?? ""));
  /** The map of each view of the split, and their colour scales. */
  shown = $derived((this.split ? [this.beforeMaps, this.afterMaps] : [[], []])
    .map((all) => all.find((o) => o.id === this.mapId) ?? null));
  views = $derived(views(this.shown, scales.choices));

  reset(): void {
    this.gen++;
    this.runs = [];
    this.beforeId = this.afterId = null;
    this.result = null;
    this.summaries = null;
    this.loaded = false;
    this.error = "";
    this.filter = "all";
    this.selected = null;
    this.split = false;
    this.map = null;
  }

  async load(): Promise<void> {
    const gen = ++this.gen;
    try {
      const runs = await api.runs();
      if (gen !== this.gen) return;
      this.runs = runs;
      const kept = (id: string | null) => (runs.some((r) => r.id === id) ? id : null);
      this.beforeId = kept(this.beforeId);
      this.afterId = kept(this.afterId);
      if (runs.length < 2) {
        this.result = this.summaries = null;
        this.error = "";
      } else {
        const after = this.afterId ?? runs[0].id;
        // the oldest run has none before it: it is compared with itself until another is chosen
        const before = this.beforeId ?? runs[runs.findIndex((r) => r.id === after) + 1]?.id ?? after;
        const [result, old, now] = await Promise.all([api.compare(before, after), api.runSummary(before), api.runSummary(after)]);
        if (gen !== this.gen) return;
        this.result = result;
        this.summaries = { before: old, after: now };
        this.error = "";
      }
    } catch (e) {
      if (gen !== this.gen) return;
      this.result = this.summaries = null;
      this.error = `Could not compare: ${(e as Error).message}`;
    }
    this.loaded = true;
  }

  choose(which: "before" | "after", id: string): void {
    // both are fixed from now on: changing one must not move the other
    // (the one already chosen wins over the one on screen, which may not have caught up)
    this.beforeId = which === "before" ? id : (this.beforeId ?? this.result?.before.id ?? null);
    this.afterId = which === "after" ? id : (this.afterId ?? this.result?.after.id ?? null);
    this.select(null);
    void this.load();
  }

  /** Select a finding and frame it on the board. */
  select(id: string | null): void {
    this.selected = id;
    const d = this.drawing;
    if (!d) return;
    d.clearMarks();
    d.clearSelection();
    const found = this.visible.find((x) => x.finding.id === id);
    if (found) d.showFinding(found.finding.where);
  }
}

export const compare = new CompareStore();
