// The probes: whether the tool is on and the pins placed on the board, with what the run has at each.
import * as api from "../api/client";
import type { Pin } from "./logic";

export class ProbeStore {
  active = $state(false);
  pins = $state.raw<Pin[]>([]);
  private run = "";
  private gen = 0;

  async add(run: string, x: number, y: number, layer: string): Promise<void> {
    this.run = run;
    const pin: Pin = { n: this.pins.length + 1, x, y, layer, net: null, values: [], error: "", reading: true };
    this.pins = [...this.pins, pin];
    await this.read(pin);
  }

  /** Numbered again from 1: the first one left is what the others are compared with. */
  remove(n: number): void {
    this.pins = this.pins.filter((p) => p.n !== n).map((p, i) => ({ ...p, n: i + 1 }));
  }

  clear(): void {
    this.pins = [];
  }

  /** Another run: read it at the same points. */
  async use(run: string): Promise<void> {
    if (run === this.run) return;
    this.run = run;
    await Promise.all(this.pins.map((p) => this.read(p)));
  }

  reset(): void {
    this.gen++;
    this.active = false;
    this.pins = [];
    this.run = "";
  }

  private async read(pin: Pin): Promise<void> {
    const gen = this.gen, run = this.run;
    this.patch(pin, { reading: true });
    let found: Partial<Pin>;
    try {
      const answer = await api.probe(run, pin.x, pin.y, pin.layer);
      found = { net: answer.net, values: answer.values, error: "" };
    } catch (e) {
      found = { net: null, values: [], error: (e as Error).message };
    }
    if (gen !== this.gen || run !== this.run) return;
    this.patch(pin, { ...found, reading: false });
  }

  // the pin may have another number by now: it is known by its place
  private patch(pin: Pin, change: Partial<Pin>): void {
    this.pins = this.pins.map((p) => (p.x === pin.x && p.y === pin.y && p.layer === pin.layer ? { ...p, ...change } : p));
  }
}

export const probe = new ProbeStore();
