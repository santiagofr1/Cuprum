// What cuprum/report.py puts in the page: one JSON block for each of these.
import type { Board } from "../api/client";
import type { Run } from "../review/logic";
import type { Config } from "./inputs";

export interface Meta {
  project: string;
  generated: string;
  commit: string;
  version: string;
  /** Picture of each map for print, by map id. */
  static: Record<string, string>;
}

export interface ReportData {
  board: Board;
  results: Run;
  config: Config;
  meta: Meta;
}

const read = <T>(id: string): T => JSON.parse(document.getElementById(`${id}-data`)!.textContent!) as T;

export const reportData = (): ReportData => ({
  board: read<Board>("board"),
  results: read<Run>("results"),
  config: read<Config>("config"),
  meta: read<Meta>("meta"),
});
