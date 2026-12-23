import * as api from "../api/client";
import type { Run } from "./thermal";

/** The latest stored results, null without any (asked in two steps: a project with no run is not an error). */
export async function lastRun(): Promise<Run | null> {
  try {
    return (await api.runs()).length ? await api.latestRun() : null;
  } catch {
    return null;
  }
}
