// The Compare step without the DOM: the findings in order with their numbers, the filters, the words for what changed
// and for how a value did.
import type { components } from "../api/schema";

type Schemas = components["schemas"];
export type Comparison = Schemas["Comparison"];
export type ComparedFinding = Schemas["ComparedFinding"];
export type ComparedValue = Schemas["ComparedValue"];
export type RunInfo = Schemas["RunInfo"];
export type State = ComparedFinding["state"];
export type Filter = "all" | State;

export interface Numbered {
  n: number;
  finding: ComparedFinding;
}

export const FILTERS: Filter[] = ["all", "new", "fixed", "still"];
const STATE_ORDER: Record<State, number> = { new: 0, fixed: 1, still: 2 };
const SEVERITY_ORDER = { error: 0, warning: 1, info: 2 };

/** New first, then fixed, then what is still there; in each the errors first. The numbers stay when filtered. */
export function numbered(findings: ComparedFinding[]): Numbered[] {
  return [...findings]
    .sort((a, b) => STATE_ORDER[a.state] - STATE_ORDER[b.state] || SEVERITY_ORDER[a.severity] - SEVERITY_ORDER[b.severity])
    .map((finding, i) => ({ n: i + 1, finding }));
}

export const filtered = (list: Numbered[], filter: Filter): Numbered[] =>
  filter === "all" ? list : list.filter((x) => x.finding.state === filter);

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

/** What changed, in words. */
export function changeText({ counts, not_compared }: Pick<Comparison, "counts" | "not_compared">): string {
  const parts = counts.new || counts.fixed || counts.still
    ? [
      counts.new ? `${plural(counts.new, "new problem")}` : "No new problem",
      counts.fixed ? `${counts.fixed} fixed` : "none fixed",
      counts.still ? `${counts.still} still there` : "none left from before",
    ].join(", ") + "."
    : "No errors or warnings in either run.";
  return not_compared.length
    ? `${parts} ${plural(not_compared.length, "check")} not compared: not run in both.`
    : parts;
}

export const STATE_TEXT: Record<State, string> = {
  new: "New: the run before did not have it.",
  fixed: "Fixed: the run before had it and this one does not.",
  still: "Still there: both runs have it.",
};

export const figure = (v: number | null): string => (v === null ? "–" : String(+v.toPrecision(3)));

export interface Change {
  kind: "better" | "worse" | "same" | "unknown";
  text: string;
}

/** How a value changed, with an arrow for the direction and a word for whether that is good. */
export function change({ before, after, better, unit }: ComparedValue): Change {
  if (before === null || after === null) return { kind: "unknown", text: before === null ? "only now" : "only before" };
  if (figure(before) === figure(after)) return { kind: "same", text: "same" };
  const up = after > before;
  const kind = up === (better === "higher") ? "better" : "worse";
  return { kind, text: `${up ? "↑ +" : "↓ −"}${figure(Math.abs(after - before))} ${unit}, ${kind}` };
}

export const KINDS: Record<ComparedValue["kind"], string> = {
  drop: "Max voltage drop", temperature: "Copper temperature", loop: "Hot loop area", clearance: "Failing clearance pairs",
};

/** The two runs compared unless others are chosen: the newest of the board and the one of the board before it; a what-if
 *  run is only compared when asked for. `runs` is newest first. */
export function pickRuns(runs: RunInfo[], before: string | null, after: string | null): { before: string; after: string } {
  const now = after ?? (runs.find((r) => !r.what_if) ?? runs[0]).id;
  const older = runs.slice(runs.findIndex((r) => r.id === now) + 1).find((r) => !r.what_if)?.id;
  // the oldest run has none before it: it is compared with itself until another is chosen
  return { before: before ?? older ?? now, after: now };
}

/** "23 Dec 15:02 · full", to tell the runs apart. */
export function runName(run: RunInfo): string {
  const at = new Date(run.started);
  const two = (n: number) => String(n).padStart(2, "0");
  const month = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][at.getMonth()];
  return [`${at.getDate()} ${month} ${two(at.getHours())}:${two(at.getMinutes())}:${two(at.getSeconds())}`, run.mode,
    run.what_if ? "what-if" : ""]
    .filter(Boolean).join(" · ");
}
