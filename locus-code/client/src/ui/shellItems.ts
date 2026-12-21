// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * A command the person ran with `!`: the command, then its output.
 */

import { BLANK, type Line, hardWrapLine, prefixLines, sanitize, wrapText } from "../render/text";
import { S, colors, glyphs } from "../render/theme";
import type { ShellItem } from "../state/types";
import {
  EXPAND_HINT,
  RESULT_INDENT,
  RESULT_PREFIX,
  RESULT_WIDTH,
  type RenderContext,
} from "./itemParts";

/** Rows of output a `!` command shows before the earlier lines are left out. */
const SHELL_ROWS = 30;

/** Rows one line of that output may take before the rest of the line is left out. */
const SHELL_LINE_ROWS = 3;

/** One line of command output, wrapped; a very long line keeps its first rows and says what is missing. */
function shellLineRows(ln: string, room: number, maxRows: number): Line[] {
  if (ln === "") return [BLANK];
  if (!Number.isFinite(maxRows)) return hardWrapLine([{ text: ln }], room);
  // No need to wrap a hundred thousand characters to keep three rows of them.
  const rows = hardWrapLine([{ text: ln.slice(0, room * (maxRows + 1)) }], room);
  if (rows.length <= maxRows && ln.length <= room * (maxRows + 1)) return rows;
  const kept = rows.slice(0, maxRows);
  const shown = kept.reduce(
    (count, row) => count + row.reduce((n, segment) => n + segment.text.length, 0),
    0,
  );
  if (shown >= ln.length) return kept;
  return [
    ...kept,
    [
      {
        text: `… ${(ln.length - shown).toLocaleString("en-US")} characters not shown ${EXPAND_HINT}`,
        style: S.dim,
      },
    ],
  ];
}

export function renderShell(item: ShellItem, ctx: RenderContext): Line[] {
  const room = Math.max(10, ctx.width - 2);
  const head = prefixLines(
    wrapText(sanitize(item.command), room),
    [{ text: `${glyphs.shellPrompt} `, style: { fg: colors.shell, bold: true } }],
    [{ text: "  " }],
  );
  const bodyRoom = Math.max(10, ctx.width - RESULT_WIDTH);
  const body: Line[] = [];
  if (item.running) {
    body.push([{ text: "Running…", style: S.dim }]);
  } else if (item.error) {
    body.push(...wrapText(sanitize(item.error), bodyRoom, S.error));
  } else {
    const lines = sanitize(item.output).replace(/\n+$/, "").split("\n");
    const hasOutput = !(lines.length === 1 && lines[0] === "");
    if (hasOutput) {
      // A budget of rows, not of lines: one very long line is not a screenful.
      // The end of the output is kept, where a command says how it went.
      const budget = ctx.detail ? Infinity : SHELL_ROWS;
      const perLine = ctx.detail ? Infinity : SHELL_LINE_ROWS;
      const shown: Line[][] = [];
      let used = 0;
      let first = lines.length;
      while (first > 0) {
        const rows = shellLineRows(lines[first - 1]!, bodyRoom, perLine);
        if (used + rows.length > budget && shown.length > 0) break;
        shown.unshift(rows);
        used += rows.length;
        first -= 1;
      }
      if (first > 0) body.push([{ text: `… +${first} lines ${EXPAND_HINT}`, style: S.dim }]);
      for (const rows of shown) body.push(...rows);
    }
    if (item.exitCode !== null && item.exitCode !== 0)
      body.push([{ text: `exit ${item.exitCode}`, style: S.error }]);
    else if (!hasOutput) body.push([{ text: "(no output)", style: S.dim }]);
  }
  return [...head, ...prefixLines(body, RESULT_PREFIX, RESULT_INDENT)];
}
