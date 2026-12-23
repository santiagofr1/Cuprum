// The runs of the open project and what the Review step shows of them: the plan, the latest results, the run in
// progress, run on save, and the selection shared by the lists, the board and the inspector.
import * as api from "../api/client";
import type { BoardDrawing } from "../board/drawing";
import { views } from "../scales/logic";
import { scales } from "../scales/store.svelte";
import { settings } from "../settings/store.svelte";
import {
  acceptedReason, allFilters, defaultMap, filtered, groupsOf, mapsOf, numbered, partnerMap, place, rowsOf, selectedIds, step,
  type Change, type Filters, type PlannedCheck, type Row, type Run, type Status,
} from "./logic";

export type Mode = "quick" | "full";

const POLL_MS = 1000; // how often a watched project is asked for new runs
const UNSAVED = "The settings have unsaved changes. Save them before running?";

interface CheckEvent {
  id: string;
  status: Status;
  summary: string;
  elapsed_s: number;
}

interface ProgressEvent {
  checks?: { id: string; group: string; title: string }[];
  check?: string;
  state?: string;
  message?: string;
}

const why = (e: unknown) => (e as Error).message;

export class ReviewStore {
  plan = $state.raw<PlannedCheck[]>([]);
  run = $state.raw<Run | null>(null);
  running = $state(false);
  cancelling = $state(false);
  runId = $state<string | null>(null);
  /** The what-if run on show instead of the latest of the board. */
  viewing = $state<string | null>(null);
  /** The newest run with the what-if and the newest of the board. */
  whatIfRun = $state<string | null>(null);
  realRun = $state<string | null>(null);
  live = $state.raw<Row[]>([]); // the checks of the run in progress
  message = $state("");
  mode = $state<Mode>("full");
  pending = $state.raw<Change[]>([]);
  watch = $state.raw<{ enabled: boolean; mode: Mode }>({ enabled: false, mode: "quick" });
  modified = $state<number | null>(null);
  kicad = $state(false);
  kicadMessage = $state("");

  group = $state<string | null>(null);
  selected = $state<string | null>(null);
  filters = $state<Filters>(allFilters());
  /** The map chosen; null is the default of the group, "" none. */
  map = $state<string | null>(null);
  opacity = $state(0.8);
  /** Current arrows over the density maps. */
  arrows = $state(false);
  split = $state(false);
  /** The map of the second view; null is the partner of the first, "" none. */
  map2 = $state<string | null>(null);
  /** Bumped to ask the inspector for the reason box. */
  reasonAsked = $state(0);

  drawing: BoardDrawing | null = null;
  /** The server read the board again: show it. */
  onboard: () => Promise<void> = async () => {};

  private gen = 0;
  private events: EventSource | null = null;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private saving: Promise<void> = Promise.resolve();
  private board: string | null = null; // the one on screen, as the server names it
  private watchRun: string | null = null;
  private watchError: string | null = null;

  list = $derived<{ id: string; group: string; title: string }[]>(
    this.plan.length ? this.plan : this.running ? this.live : (this.run?.checks ?? []));
  rows = $derived(rowsOf(this.list, this.running ? this.live : (this.run?.checks ?? [])));
  /** The findings on show are those of the latest results, also while another run is going. */
  stored = $derived(rowsOf(this.list, this.run?.checks ?? []));
  groups = $derived(groupsOf(this.list));
  current = $derived(this.group && this.groups.includes(this.group) ? this.group : (this.groups[0] ?? ""));
  groupRows = $derived(this.rows.filter((r) => r.group === this.current));
  storedRows = $derived(this.stored.filter((r) => r.group === this.current));
  numbered = $derived(numbered(this.storedRows));
  accepted = $derived((settings.config?.accepted ?? []) as Record<string, unknown>[]);
  visible = $derived(filtered(this.numbered, this.filters, this.accepted));
  finding = $derived(this.visible.find((x) => x.finding.id === this.selected) ?? null);
  maps = $derived(mapsOf(this.storedRows));
  chosenMap = $derived(this.map === "" ? null
    : (this.maps.find((o) => o.id === this.map) ?? defaultMap(this.current, this.maps)));
  /** Any map of the run can be put beside the one of the group. */
  allMaps = $derived(mapsOf(this.stored));
  secondMap = $derived(!this.split || this.map2 === "" ? null
    : (this.allMaps.find((o) => o.id === this.map2) ?? partnerMap(this.chosenMap, this.allMaps)));
  /** The colour scales of the maps on the board. */
  views = $derived(views(this.split ? [this.chosenMap, this.secondMap] : [this.chosenMap], scales.choices));

  reason(f: Parameters<typeof acceptedReason>[0]): string | null {
    return acceptedReason(f, this.accepted);
  }

  // ---- project ----
  /** Forget everything of the previous project. */
  reset(): void {
    this.gen++;
    this.events?.close();
    this.events = null;
    this.poll(false); // the server stopped watching when the project changed
    this.plan = [];
    this.run = null;
    this.running = false;
    this.cancelling = false;
    this.runId = null;
    this.viewing = this.whatIfRun = this.realRun = null;
    this.live = [];
    this.message = "";
    this.pending = [];
    this.watch = { enabled: false, mode: "quick" };
    this.modified = null;
    this.kicad = false;
    this.kicadMessage = "";
    this.group = null;
    this.selected = null;
    this.filters = allFilters();
    this.map = null;
    this.split = false;
    this.arrows = false;
    this.map2 = null;
    this.board = null;
    this.watchRun = null;
    this.watchError = null;
    this.drawing?.clearOverlay("results");
    this.drawing?.setMarkers([]);
  }

  /** Read what the server has of the project, and follow a run that is going. */
  async init(): Promise<void> {
    const gen = this.gen;
    await this.refresh();
    const status = await api.getWatch().catch(() => null);
    if (!status || gen !== this.gen) return;
    // watched: the board drawn may be older than the one the server has now, so the first run that is followed reads it
    this.board = status.enabled ? null : status.board;
    this.watchRun = status.run_id;
    if (status.enabled) {
      this.watch = { enabled: true, mode: status.mode };
      this.poll(true);
    }
    if (status.running && status.run_id && !this.running) this.follow(status.run_id);
  }

  async refresh(): Promise<void> {
    await Promise.all([this.refreshPlan(), this.refreshRun()]);
    await this.refreshState();
  }

  async refreshPlan(): Promise<void> {
    const gen = this.gen;
    const plan = await api.checks().catch(() => null);
    if (plan && gen === this.gen) this.plan = plan;
  }

  private async refreshRun(): Promise<void> {
    const gen = this.gen;
    try {
      // asked in two steps: a project with no run is not an error
      const runs = await api.runs();
      if (gen !== this.gen) return;
      this.realRun = runs.find((r) => !r.what_if)?.id ?? null;
      this.whatIfRun = runs.find((r) => r.what_if)?.id ?? null;
      if (this.viewing && !runs.some((r) => r.id === this.viewing)) this.viewing = null;
      const run = this.viewing ? await api.runById(this.viewing) : this.realRun ? await api.latestRun() : null;
      if (gen === this.gen) this.run = run;
    } catch {
      // the server is away: keep what there is
    }
  }

  /** Show a what-if run, or (null) the latest of the board. */
  async view(id: string | null): Promise<void> {
    this.viewing = id;
    this.map = null;
    this.select(null);
    await this.refreshRun();
  }

  async refreshState(): Promise<void> {
    const gen = this.gen;
    const status = await api.getWatch().catch(() => null);
    if (status && gen === this.gen) this.modified = status.modified;
  }

  // ---- run on save ----
  async setWatch(enabled: boolean, mode: Mode): Promise<void> {
    const gen = this.gen;
    try {
      const status = await api.putWatch({ enabled, mode });
      if (gen !== this.gen) return;
      if (status.enabled && !this.watch.enabled) this.board = null; // the first watched run reads the board again
      this.watch = { enabled: status.enabled, mode: status.mode };
      this.watchRun = status.run_id;
      this.message = "";
      this.poll(status.enabled);
    } catch (e) {
      this.watch = { ...this.watch, mode };
      this.message = `Could not set run on save: ${why(e)}`;
    }
  }

  private poll(on: boolean): void {
    if (this.timer !== null) clearTimeout(this.timer);
    this.timer = null;
    if (!on) return;
    const tick = async () => {
      const status = await api.getWatch().catch(() => null); // the server is away: ask again
      if (timer !== this.timer) return; // switched off or restarted meanwhile
      if (status) {
        this.modified = status.modified;
        if (!status.enabled) {
          this.watch = { ...this.watch, enabled: false }; // switched off from elsewhere
          return;
        }
        if (status.error && status.error !== this.watchError && !this.running) this.message = `Could not run: ${status.error}`;
        this.watchError = status.error;
        if (!this.running && status.run_id && status.run_id !== this.watchRun) this.follow(status.run_id);
      }
      timer = this.timer = setTimeout(tick, POLL_MS);
    };
    let timer = (this.timer = setTimeout(tick, POLL_MS));
  }

  // ---- the checks to run ----
  choose(ids: string[], on: boolean): void {
    const change = { ids, on };
    this.pending = [...this.pending, change];
    this.message = "";
    this.saving = this.saving.then(() => this.saveSelection(change));
  }

  private async saveSelection(change: Change): Promise<void> {
    if (!this.pending.includes(change)) return; // another project was opened meanwhile
    const on = selectedIds(this.plan, [change]);
    let error = "";
    try {
      const saved = await api.setSelection([...on]);
      settings.noteRevision(saved.previous_revision, saved.revision);
    } catch (e) {
      error = `Could not save the selection: ${why(e)}`;
    }
    if (!this.pending.includes(change)) return;
    if (error) this.message = error; // the boxes go back to what is saved
    else this.plan = this.plan.map((c) => (c.selectable ? { ...c, selected: on.has(c.id) } : c));
    this.pending = this.pending.filter((c) => c !== change);
    void this.refreshState();
  }

  // ---- run ----
  async start(whatIf = false): Promise<void> {
    if (this.running) return;
    const gen = this.gen;
    if (settings.dirty) {
      if (!window.confirm(UNSAVED)) return;
      await settings.save();
      if (settings.dirty) {
        this.message = "Not run: the settings could not be saved, see Setup";
        return;
      }
    }
    if (this.pending.length) { // the run uses the stored selection: let the saves land first
      await this.saving;
      if (this.message) return;
    }
    if (gen !== this.gen || this.running) return;
    this.begin(null);
    try {
      const { id } = await api.startRun(this.mode, whatIf);
      if (gen !== this.gen) return;
      this.runId = this.watchRun = id;
      this.listen(id);
    } catch (e) {
      if (gen !== this.gen) return;
      this.running = false;
      this.message = `Could not run: ${why(e)}`;
    }
  }

  /** A run the page did not start: run on save, or one going when the page opened. */
  private follow(id: string): void {
    this.begin(id);
    this.watchRun = id;
    this.listen(id);
  }

  private begin(id: string | null): void {
    this.running = true;
    this.cancelling = false;
    this.runId = id; // known when the server answers; Cancel waits for it
    this.live = [];
    this.message = "";
  }

  // the events of a run until it ends; they are replayed from the first one, so none is lost
  private listen(id: string): void {
    const gen = this.gen;
    const events = new EventSource(`/api/run/${id}/events`);
    this.events = events;
    events.addEventListener("progress", (e) => this.progress(JSON.parse(e.data) as ProgressEvent));
    events.addEventListener("check", (e) => {
      const done = JSON.parse(e.data) as CheckEvent;
      this.live = this.live.map((r) => (r.id === done.id
        ? { ...r, status: done.status, summary: done.summary, elapsed_s: done.elapsed_s } : r));
    });
    events.addEventListener("done", async (e) => {
      events.close();
      const done = JSON.parse(e.data) as { cancelled?: boolean; error?: string; what_if?: boolean };
      if (!done.cancelled && !done.error) { // such a run wrote nothing: keep the previous results
        this.viewing = done.what_if ? id : null;
        this.selected = null;
        await this.refreshRun();
      }
      if (gen !== this.gen) return;
      const status = await api.getWatch().catch(() => null);
      if (status?.board && status.board !== this.board) { // the run read the board again
        this.board = status.board;
        await this.onboard();
      }
      await this.refreshPlan();
      if (gen !== this.gen) return;
      this.modified = status?.modified ?? this.modified;
      this.running = false;
      this.cancelling = false;
      this.message = done.cancelled ? "Run cancelled" : done.error ? `Could not run: ${done.error}` : "";
      this.map = null;
    });
    events.onerror = () => {
      if (events.readyState === EventSource.CLOSED && this.running && gen === this.gen) {
        this.running = false;
        this.message = "Could not run";
      }
    };
  }

  private progress(d: ProgressEvent): void {
    if (d.checks) this.live = d.checks.map((c) => ({ ...c, status: "queued", findings: [], overlays: [] }));
    else if (d.state === "running") {
      this.live = this.live.map((r) => (r.id === d.check && r.status === "queued" ? { ...r, status: "running" } : r));
    }
    if (d.message) this.message = d.message;
  }

  async cancel(): Promise<void> {
    if (!this.runId) return;
    this.cancelling = true;
    try {
      await api.cancelRun(this.runId);
    } catch (e) {
      if (e instanceof api.ApiError && e.status === 409) return; // it finished on its own
      this.cancelling = false;
      this.message = `Could not cancel: ${why(e)}`;
    }
  }

  // ---- selection ----
  openGroup(group: string): void {
    if (group === this.current) return;
    this.group = group;
    this.selected = null;
    this.map = null;
    this.drawing?.clearSelection();
  }

  /** Select a finding, and show it on the board: framed with `zoom`, else moving only when it is off screen. */
  select(id: string | null, zoom = false): void {
    this.selected = id;
    const d = this.drawing;
    const found = this.visible.find((x) => x.finding.id === id);
    if (!d) return;
    d.clearMarks();
    d.clearSelection();
    if (!found) return;
    const where = found.finding.where;
    if (zoom) return d.showFinding(where, ({ error: "fail", warning: "warn", info: "info" } as const)[found.finding.severity]);
    const net = d.board?.nets.find((n) => n.name === where.net);
    if (net) d.selectNet(net.code);
    const at = d.board ? place(found.finding, d.board.footprints) : null;
    if (at && !d.isShown(at.x, at.y)) d.fit();
  }

  step(by: 1 | -1): void {
    const id = step(this.visible, this.selected, by);
    if (id) this.select(id);
  }

  focusPart(ref: string): void {
    this.selected = null;
    this.drawing?.clearMarks();
    this.drawing?.clearSelection();
    this.drawing?.selectFootprint(ref);
  }

  /** Show a via or plated hole of the via table on the board. */
  locate(at: { x: number; y: number; net: string; layer: string }, mark: "fail" | "warn" | "info"): void {
    this.selected = null;
    this.drawing?.showFinding(at, mark);
  }

  // ---- KiCad ----
  async checkKicad(): Promise<void> {
    const gen = this.gen;
    const status = await api.kicad().catch(() => null);
    if (gen === this.gen) this.kicad = !!status?.available;
  }

  private async askKicad<T>(call: () => Promise<T>, done: (answer: T) => string): Promise<void> {
    try {
      this.kicadMessage = done(await call());
    } catch (e) {
      this.kicadMessage = `KiCad: ${why(e)}`;
    }
  }

  showInKicad(id: string): Promise<void> {
    return this.askKicad(() => api.kicadShow(id, this.run!.id),
      (d) => `Selected ${d.selected} ${d.selected === 1 ? "object" : "objects"} in KiCad`);
  }

  markInKicad(): Promise<void> {
    return this.askKicad(() => api.kicadMark(this.run!.id), (d) => [
      `${d.added} markers in KiCad's DRC dialog (reopen it if it was open)`,
      d.without_place ? `${d.without_place} without a place` : "", d.left_out ? `${d.left_out} more left out` : "",
    ].filter(Boolean).join(", "));
  }

  clearKicad(): Promise<void> {
    return this.askKicad(() => api.kicadClear(), () => "Markers removed (reopen KiCad's DRC dialog if it was open)");
  }

  /** Accept the finding with a reason; the error message, or "" when it was saved. */
  async accept(id: string, reason: string): Promise<string> {
    if (!this.run) return "";
    try {
      settings.accepted(await api.accept(this.run.id, { id, reason, base_revision: settings.config?.toml_revision ?? null }));
      void this.refreshState();
      return "";
    } catch (e) {
      const body = e instanceof api.ApiError ? (e.body as { errors?: { message: string }[] } | null) : null;
      return body?.errors?.map((x) => x.message).join("; ") ?? why(e);
    }
  }
}

export const review = new ReviewStore();
