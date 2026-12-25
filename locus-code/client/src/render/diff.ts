// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * File changes as line diffs: a header row, then hunks with line numbers and
 * `+` / `-` markers. Colour is an addition, never the only signal.
 */
import { structuredPatch } from "diff";
import { BLANK, hardWrapLine, padLine, reveal, type Line } from "./text";
import { colors, diffTints, type Background, type Style } from "./theme";

export interface DiffInput {
  path: string;
  /** `null` or `undefined`: the file is new. */
  oldText?: string | null;
  newText: string;
}

export interface DiffStats {
  created: boolean;
  additions: number;
  removals: number;
}

export interface DiffOptions {
  /** Rows of diff body to show before the expand hint; `null` shows all. */
  maxLines?: number | null;
  /** Tint added and removed rows with a background (needs 256 colours). */
  tint?: boolean;
  background?: Background;
  /** Shown instead of the absolute path in the header. */
  displayPath?: string;
  header?: boolean;
  /** The change has not been made yet: the header says what would happen. */
  proposed?: boolean;
}

interface Row {
  kind: "add" | "del" | "ctx" | "gap";
  number: number | null;
  text: string;
}

const MAX_DIFF_CHARS = 4_000_000;
const EXPAND_HINT = "(ctrl+o to expand)";

function splitLines(text: string): string[] {
  if (text === "") return [];
  const lines = text.split("\n");
  if (lines[lines.length - 1] === "") lines.pop();
  return lines;
}

function computeRows(input: DiffInput): { rows: Row[]; stats: DiffStats } {
  const newText = input.newText;
  if (input.oldText === null || input.oldText === undefined) {
    const lines = splitLines(newText);
    return {
      rows: lines.map((text, index) => ({ kind: "add" as const, number: index + 1, text })),
      stats: { created: true, additions: lines.length, removals: 0 },
    };
  }
  const oldText = input.oldText;
  const rows: Row[] = [];
  let additions = 0;
  let removals = 0;
  const patch =
    oldText.length + newText.length > MAX_DIFF_CHARS
      ? undefined
      : structuredPatch("a", "b", oldText, newText, undefined, undefined, {
          context: 3,
          timeout: 2000,
        });
  if (!patch) {
    // Too large or too slow to diff: report sizes only.
    return {
      rows: [],
      stats: {
        created: false,
        additions: splitLines(newText).length,
        removals: splitLines(oldText).length,
      },
    };
  }
  patch.hunks.forEach((hunk, index) => {
    if (index > 0) rows.push({ kind: "gap", number: null, text: "" });
    let oldNumber = hunk.oldStart;
    let newNumber = hunk.newStart;
    for (const raw of hunk.lines) {
      const marker = raw[0];
      const text = raw.slice(1);
      if (marker === "+") {
        rows.push({ kind: "add", number: newNumber, text });
        newNumber += 1;
        additions += 1;
      } else if (marker === "-") {
        rows.push({ kind: "del", number: oldNumber, text });
        oldNumber += 1;
        removals += 1;
      } else if (marker === " ") {
        rows.push({ kind: "ctx", number: newNumber, text });
        oldNumber += 1;
        newNumber += 1;
      }
      // "\ No newline at end of file" markers are not shown.
    }
  });
  return { rows, stats: { created: false, additions, removals } };
}

export function diffStats(input: DiffInput): DiffStats {
  return computeRows(input).stats;
}

const plural = (count: number, word: string): string => `${count} ${word}${count === 1 ? "" : "s"}`;

/**
 * The line above a diff. For a change that was made: `Updated path with N
 * additions and M removals`, `Created path with N lines`. For one that is
 * only proposed (an approval dialog, a call still running): `Update path
 * (N additions, M removals)`, `Create path (N lines)`.
 */
export function diffHeadline(stats: DiffStats, displayPath: string, proposed = false): Line {
  const path = { text: displayPath, style: { bold: true } as Style };
  if (stats.created) {
    const lines = plural(stats.additions, "line");
    return proposed
      ? [{ text: "Create " }, path, { text: ` (${lines})` }]
      : [{ text: "Created " }, path, { text: ` with ${lines}` }];
  }
  const changes: string[] = [];
  if (stats.additions > 0 || stats.removals === 0)
    changes.push(plural(stats.additions, "addition"));
  if (stats.removals > 0) changes.push(plural(stats.removals, "removal"));
  return proposed
    ? [{ text: "Update " }, path, { text: ` (${changes.join(", ")})` }]
    : [{ text: "Updated " }, path, { text: ` with ${changes.join(" and ")}` }];
}

/** Renders a file change. Every returned line fits in `width` cells. */
export function renderDiff(input: DiffInput, width: number, options: DiffOptions = {}): Line[] {
  const { rows, stats } = computeRows(input);
  const out: Line[] = [];
  const room = Math.max(20, width);
  if (options.header !== false) {
    const headline = diffHeadline(
      stats,
      reveal(options.displayPath ?? input.path),
      options.proposed === true,
    );
    out.push(...hardWrapLine(headline, room));
  }
  if (rows.length === 0) return out;

  const tint = diffTints[options.background ?? "dark"];
  const addStyle: Style = options.tint
    ? { bg: tint.addBg, fg: tint.addFg }
    : { fg: colors.success };
  const delStyle: Style = options.tint ? { bg: tint.delBg, fg: tint.delFg } : { fg: colors.error };
  const numberWidth = String(rows.reduce((max, row) => Math.max(max, row.number ?? 0), 1)).length;
  // number, space, marker, space
  const gutter = numberWidth + 3;
  const textRoom = Math.max(8, room - gutter);

  const body: Line[] = [];
  for (const row of rows) {
    if (row.kind === "gap") {
      body.push([{ text: " ".repeat(numberWidth - 1) + "…", style: { dim: true } }]);
      continue;
    }
    const style = row.kind === "add" ? addStyle : row.kind === "del" ? delStyle : undefined;
    const marker = row.kind === "add" ? "+" : row.kind === "del" ? "-" : " ";
    // File content, which a person can be asked to approve: every character
    // of a line is shown, and nothing in it is obeyed.
    const text = reveal(row.text, "crlf");
    const pieces = text === "" ? [BLANK] : hardWrapLine([{ text, style }], textRoom);
    pieces.forEach((piece, index) => {
      const number =
        index === 0 ? String(row.number ?? "").padStart(numberWidth) : " ".repeat(numberWidth);
      const numberStyle: Style = style?.bg ? style : { dim: true };
      const head: Line = [
        { text: `${number} `, style: numberStyle },
        { text: `${marker} `, style: style ?? { dim: true } },
      ];
      const full: Line = [...head, ...piece];
      body.push(style?.bg ? padLine(full, room, style) : full);
    });
  }

  const cap = options.maxLines;
  if (cap !== null && cap !== undefined && body.length > cap + 1) {
    out.push(...body.slice(0, cap));
    out.push([{ text: `… +${body.length - cap} lines ${EXPAND_HINT}`, style: { dim: true } }]);
  } else {
    out.push(...body);
  }
  return out;
}
