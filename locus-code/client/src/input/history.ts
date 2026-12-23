// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * Prompt history: the newest 500 prompts per project, kept as JSON lines in
 * `~/.locus/history.jsonl` (`$LOCUS_CODE_HOME/history.jsonl` when set). Reading and writing are best effort: a
 * history that cannot be saved never gets in the way of a prompt.
 */
import { appendFileSync, existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname } from "node:path";

export const HISTORY_LIMIT = 500;
const COMPACT_ABOVE = 4000;

export interface HistoryStore {
  /** Prompts of this project, oldest first. */
  entries(): readonly string[];
  add(text: string): void;
}

interface Record_ {
  project: string;
  text: string;
  ts: number;
}

function parseLines(content: string): Record_[] {
  const out: Record_[] = [];
  for (const raw of content.split("\n")) {
    if (raw.trim() === "") continue;
    try {
      const value = JSON.parse(raw) as Partial<Record_>;
      if (typeof value.project === "string" && typeof value.text === "string") {
        out.push({
          project: value.project,
          text: value.text,
          ts: typeof value.ts === "number" ? value.ts : 0,
        });
      }
    } catch {
      // A damaged line is skipped.
    }
  }
  return out;
}

export function memoryHistory(initial: readonly string[] = []): HistoryStore {
  const list = initial.slice(-HISTORY_LIMIT);
  return {
    entries: () => list,
    add(text: string): void {
      if (text.trim() === "" || list[list.length - 1] === text) return;
      list.push(text);
      if (list.length > HISTORY_LIMIT) list.splice(0, list.length - HISTORY_LIMIT);
    },
  };
}

export function fileHistory(
  path: string,
  project: string,
  now: () => number = Date.now,
): HistoryStore {
  let all: Record_[] = [];
  try {
    if (existsSync(path)) all = parseLines(readFileSync(path, "utf8"));
  } catch {
    all = [];
  }
  if (all.length > COMPACT_ABOVE) {
    // Keep the newest prompts of every project and rewrite the file.
    const counts = new Map<string, number>();
    const kept: Record_[] = [];
    for (let index = all.length - 1; index >= 0; index -= 1) {
      const record = all[index]!;
      const count = counts.get(record.project) ?? 0;
      if (count >= HISTORY_LIMIT) continue;
      counts.set(record.project, count + 1);
      kept.push(record);
    }
    kept.reverse();
    all = kept;
    try {
      writeFileSync(path, all.map((record) => JSON.stringify(record)).join("\n") + "\n", {
        mode: 0o600,
      });
    } catch {
      // Compaction is an optimisation only.
    }
  }
  const memory = memoryHistory(
    all.filter((record) => record.project === project).map((record) => record.text),
  );
  return {
    entries: () => memory.entries(),
    add(text: string): void {
      const before = memory.entries().length;
      const last = memory.entries()[before - 1];
      memory.add(text);
      if (text.trim() === "" || last === text) return;
      try {
        mkdirSync(dirname(path), { recursive: true });
        appendFileSync(path, JSON.stringify({ project, text, ts: now() }) + "\n", { mode: 0o600 });
      } catch {
        // Not saved; the prompt still goes out.
      }
    },
  };
}

/** Where the user is while walking the history; `index` 0 is the newest entry. */
export interface HistoryCursor {
  index: number | null;
  /** The text being edited before the walk began. */
  draft: string;
}

export const NO_HISTORY: HistoryCursor = { index: null, draft: "" };

export function historyPrevious(
  entries: readonly string[],
  cursor: HistoryCursor,
  current: string,
): { cursor: HistoryCursor; text: string } | null {
  const index = cursor.index === null ? 0 : cursor.index + 1;
  if (index >= entries.length) return null;
  return {
    cursor: { index, draft: cursor.index === null ? current : cursor.draft },
    text: entries[entries.length - 1 - index]!,
  };
}

export function historyNext(
  entries: readonly string[],
  cursor: HistoryCursor,
): { cursor: HistoryCursor; text: string } | null {
  if (cursor.index === null) return null;
  if (cursor.index === 0) return { cursor: NO_HISTORY, text: cursor.draft };
  const index = cursor.index - 1;
  return { cursor: { index, draft: cursor.draft }, text: entries[entries.length - 1 - index]! };
}
