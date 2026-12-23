// The settings of the open project: what the server said, the draft over it, and saving it.
import { SvelteMap } from "svelte/reactivity";
import * as api from "../api/client";
import type { BoardDrawing } from "../board/drawing";
import type { CaseMemory } from "./currents";
import {
  clone, isDirty, missingCount, normalize, previewBody, saveBody, type Draft, type Settings,
} from "./draft";

export interface FieldError {
  path: string;
  message: string;
}

export interface CurrentsUi extends CaseMemory {
  selected: number | null;
  mode: "pad" | "free" | null;
  msg: string;
  creating: boolean;
  others: boolean;
}

export type Tree = Settings["tree"];

export type Status = { kind: "saving" } | { kind: "saved"; path: string } | { kind: "conflict"; message: string } | null;

class CurrentsState implements CurrentsUi {
  selected = $state<number | null>(null);
  mode = $state<"pad" | "free" | null>(null);
  msg = $state("");
  creating = $state(false);
  others = $state(false);
  dirs = new SvelteMap<string, number>();
  proposed = new SvelteMap<string, string>();
  totals = new SvelteMap<string, number>();
}

export class SettingsStore {
  config = $state.raw<Settings | null>(null);
  draft = $state<Draft>(normalize({}));
  errors = $state.raw<FieldError[]>([]);
  status = $state.raw<Status>(null);
  loadError = $state("");
  cur = $state.raw(new CurrentsState());
  tab = $state(0);
  /** The id of the selected node of the power tree. */
  treeSel = $state<string | null>(null);
  /** The power tree of the draft (POST /api/tree) and what was wrong with its values. */
  tree = $state.raw<Tree | null>(null);
  treeErrors = $state.raw<FieldError[]>([]);
  private treeSeq = 0;
  dirty = $derived(!!this.config && isDirty(this.draft, this.config.declared));
  missing = $derived(this.config ? missingCount(this.config, this.draft) : 0);
  /** What a table cell refused (by its path, as JSON): the text stays in the cell and the draft keeps its value. */
  readonly cellErrors = new SvelteMap<string, { text: string; message: string }>();
  /** The "Confirm" of everything now on screen. */
  readonly confirmers = new Set<() => void>();
  drawing: BoardDrawing | null = null;
  private seq = 0;

  /** Forget everything of the previous project. */
  reset(): void {
    this.seq++;
    this.drawing?.setPicker(null);
    this.drawing?.clearMarks();
    this.config = null;
    this.draft = normalize({});
    this.errors = [];
    this.status = null;
    this.loadError = "";
    this.cur = new CurrentsState();
    this.tab = 0;
    this.cellErrors.clear();
    this.treeSel = null;
    this.clearTree();
  }

  private clearTree(): void {
    this.treeSeq++;
    this.tree = null;
    this.treeErrors = [];
  }

  async preview(): Promise<void> {
    if (!this.config) return;
    const mine = ++this.treeSeq;
    try {
      const tree = await api.previewTree(previewBody(clone(this.draft)));
      if (mine !== this.treeSeq) return;
      this.tree = tree;
      this.treeErrors = [];
    } catch (e) {
      if (mine !== this.treeSeq) return;
      const body = e instanceof api.ApiError ? (e.body as { errors?: FieldError[] } | null) : null;
      this.treeErrors = body?.errors ?? [{ path: "", message: `Could not compute the tree: ${(e as Error).message}` }];
    }
  }

  private adopt(config: Settings): void {
    this.config = config;
    this.draft = normalize(clone(config.declared) as Partial<Draft>);
    this.errors = [];
    this.clearTree();
  }

  async load(): Promise<void> {
    const mine = ++this.seq;
    try {
      const config = await api.getConfig();
      if (mine !== this.seq) return;
      this.adopt(config);
      this.cellErrors.clear();
      this.status = null;
      this.loadError = "";
    } catch (e) {
      if (mine === this.seq) this.loadError = (e as Error).message;
    }
  }

  /** cuprum.toml was rewritten keeping what the forms hold: saving after it is no conflict. */
  noteRevision(previous: string, revision: string): void {
    if (this.config && previous === this.config.toml_revision) this.config.toml_revision = revision;
  }

  /** A finding was accepted and the file written: take the new view, or only its revision over unsaved changes. */
  accepted(view: Settings): void {
    if (!this.config) return;
    if (!this.dirty) return this.adopt(view);
    this.config = { ...this.config, accepted: view.accepted, toml_revision: view.toml_revision };
  }

  confirmAll(): void {
    for (const confirm of [...this.confirmers]) confirm();
  }

  async save(): Promise<void> {
    if (!this.config || !this.dirty || this.status?.kind === "saving") return;
    const mine = this.seq;
    this.status = { kind: "saving" };
    try {
      const config = await api.putConfig({ ...saveBody(clone(this.draft), this.config.declared), base_revision: this.config.toml_revision });
      if (mine !== this.seq) return;
      this.adopt(config);
      this.cur.proposed.clear(); // what was saved is confirmed
      this.status = { kind: "saved", path: config.toml_path };
    } catch (e) {
      if (mine !== this.seq) return;
      this.status = null;
      const body = e instanceof api.ApiError ? (e.body as { errors?: FieldError[]; conflict?: boolean } | null) : null;
      if (e instanceof api.ApiError && e.status === 409 && body?.conflict) {
        this.errors = [];
        this.status = { kind: "conflict", message: e.message };
      } else if (e instanceof api.ApiError && e.status === 400 && body?.errors) {
        this.errors = body.errors;
      } else {
        this.errors = [{ path: "", message: `Could not save: ${(e as Error).message}` }];
      }
    }
  }

  errorsAt(path: string): FieldError[] {
    const found = [...this.errors, ...this.treeErrors].filter((e) => e.path === path);
    return found.filter((e, i) => found.findIndex((o) => o.message === e.message) === i);
  }

  selectNet(name: string): void {
    const net = this.drawing?.board?.nets.find((n) => n.name === name);
    if (net) this.drawing!.selectNet(net.code);
  }
}

export const settings = new SettingsStore();
