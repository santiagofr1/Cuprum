// The colour scales chosen, per map id, kept in the browser for the project.
import { isAuto, type Choice } from "./logic";

const KEY = "cuprum.scales";

export class ScaleStore {
  choices = $state.raw<Record<string, Choice>>({});
  private key = KEY;

  /** Take those kept for a project (`id`: its path). */
  open(id: string): void {
    this.key = `${KEY}:${id}`;
    try {
      const kept = JSON.parse(localStorage.getItem(this.key) ?? "{}") as unknown;
      this.choices = kept && typeof kept === "object" ? (kept as Record<string, Choice>) : {};
    } catch {
      this.choices = {};
    }
  }

  set(ids: string[], choice: Choice): void {
    const next = { ...this.choices };
    const clean = Object.fromEntries(Object.entries(choice).filter(([, v]) => v !== undefined)) as Choice;
    for (const id of ids) {
      if (isAuto(clean)) delete next[id];
      else next[id] = clean;
    }
    this.choices = next;
    try {
      localStorage.setItem(this.key, JSON.stringify(next));
    } catch {
      // no storage: the choice lasts as long as the page
    }
  }
}

export const scales = new ScaleStore();
