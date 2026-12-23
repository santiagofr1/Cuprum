// The editing of a current case, without DOM: entries and exits, and the split of a total among them.
import type { Case, Injection } from "./draft";

/** What the Currents tab remembers besides the draft. */
export interface CaseMemory {
  dirs: Map<string, number>; // point -> 1 in, -1 out, while its amps are 0
  proposed: Map<string, string>; // point -> why it was proposed
  totals: Map<string, number>; // case name -> A typed as its total
}

export interface Proposal {
  pad: string;
  dir: number;
  why: string;
}

export const dirKey = (c: Case, inj: Injection): string => `${c.name}|${inj.pad || `${inj.x},${inj.y},${inj.layer}`}`;

/** The direction of a point is the sign of its amps; zero has none, so it is remembered. */
export const dirOf = (m: CaseMemory, c: Case, inj: Injection): number =>
  inj.amps ? Math.sign(inj.amps) : (m.dirs.get(dirKey(c, inj)) ?? 1);

export const sumOf = (c: Case): number => c.injections.reduce((a, i) => a + i.amps, 0);

export const sumState = (c: Case): "warn" | "ok" | "bad" =>
  c.injections.every((i) => !i.amps) ? "warn" : Math.abs(sumOf(c)) < 1e-6 ? "ok" : "bad";

export const fmt = (v: number): string => String(Math.round(v * 1e6) / 1e6);

/** A total typed for the case: each side takes it, in equal parts per part (and per pad within a part). */
export function spread(m: CaseMemory, c: Case): void {
  const total = m.totals.get(c.name);
  if (total === undefined) return;
  for (const side of [1, -1]) {
    const parts = new Map<string, Injection[]>();
    for (const inj of c.injections.filter((x) => dirOf(m, c, x) === side)) {
      const part = inj.pad ? inj.pad.slice(0, inj.pad.lastIndexOf(".")) : dirKey(c, inj);
      parts.set(part, [...(parts.get(part) || []), inj]);
    }
    for (const pads of parts.values()) {
      for (const inj of pads) {
        m.dirs.set(dirKey(c, inj), side);
        inj.amps = side * (total / parts.size / pads.length);
      }
    }
  }
}

export const totalOf = (m: CaseMemory, c: Case): number =>
  m.totals.get(c.name) ?? Math.max(...[1, -1].map((s) => c.injections.reduce((a, x) => a + Math.max(0, s * x.amps), 0)));

/** Points that are edited are no longer proposed. */
export function unmarkPoints(c: Case): void {
  if (!c.proposed?.includes("injections")) return;
  c.proposed = c.proposed.filter((k) => k !== "injections");
  if (!c.proposed.length) delete c.proposed;
}

/** The first point of a case is an entry, the following ones exits. */
export function addPoint(m: CaseMemory, c: Case, inj: Injection, d = c.injections.length ? -1 : 1): void {
  unmarkPoints(c);
  m.dirs.set(dirKey(c, inj), d);
  c.injections.push(inj);
  spread(m, c);
}

export function removePoint(m: CaseMemory, c: Case, j: number): void {
  unmarkPoints(c);
  m.proposed.delete(dirKey(c, c.injections[j]));
  c.injections.splice(j, 1);
  spread(m, c);
}

export function forget(m: CaseMemory, c: Case): void {
  for (const map of [m.dirs, m.proposed]) {
    for (const k of [...map.keys()]) if (k.startsWith(`${c.name}|`)) map.delete(k);
  }
  m.totals.delete(c.name);
}

export function propose(m: CaseMemory, c: Case, proposals: Proposal[]): void {
  for (const p of proposals) {
    const inj = { pad: p.pad, amps: 0 };
    addPoint(m, c, inj, p.dir);
    m.proposed.set(dirKey(c, inj), p.why);
  }
}

/** A case name from a net that no case has yet. */
export function freeName(cases: Case[], net: string): string {
  const base = net.replace(/^\//, "");
  let name = base;
  for (let k = 2; cases.some((c) => c.name === name); k++) name = `${base} ${k}`;
  return name;
}
