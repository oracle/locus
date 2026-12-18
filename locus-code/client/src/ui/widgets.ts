// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * The pieces every view is built from: what a view returns, and the rows
 * that dialogs share (a list of options that scrolls, a text field, a line of
 * key hints, the one-row form of a dialog that has no room for its box).
 */

import { type EditorState, layoutEditor } from "../input/buffer";
import {
  type Line,
  type Segment,
  graphemes,
  prefixLines,
  textWidth,
  truncate,
  truncateLine,
  wrapLine,
} from "../render/text";
import { S, glyphs } from "../render/theme";
import type { RenderContext } from "./itemParts";

export interface FrameContext extends RenderContext {
  rows: number;
}

export interface Cursor {
  x: number;
  y: number;
}

/** How far a dialog body scrolls, and how many rows one page moves it. */
export interface BodyScroll {
  max: number;
  page: number;
}

export interface Widget {
  lines: Line[];
  /** Cursor position relative to the widget's first line, or null. */
  cursor: Cursor | null;
  /** The line that names the keys; a passing hint is shown in its place. */
  hintRow?: number;
  /** Set when the body is taller than the dialog. */
  scroll?: BodyScroll | undefined;
}

/** Rows one option may take before its label is cut. */
export const OPTION_ROWS = 3;

export function optionRows(
  labels: Segment[][],
  selected: number,
  room: number,
  maxRows = OPTION_ROWS,
): Line[] {
  const out: Line[] = [];
  labels.forEach((label, index) => {
    const active = index === selected;
    const head: Line = [
      { text: active ? `${glyphs.pointer} ` : "  ", style: S.accent },
      { text: `${index + 1}. `, style: active ? S.accentBold : S.dim },
    ];
    const styled = active
      ? label.map((s) => ({ text: s.text, style: s.style ?? S.accentBold }))
      : label;
    const span = Math.max(8, room - 5);
    let rows = wrapLine(styled, span);
    if (rows.length > maxRows) {
      const last = rows[maxRows - 1]!;
      rows = [
        ...rows.slice(0, maxRows - 1),
        [...truncateLine(last, span - 1), { text: "…", style: S.dim }],
      ];
    }
    out.push(...prefixLines(rows, head, [{ text: "     " }]));
  });
  return out;
}

/**
 * A window of `room` rows on a list of one-row entries, around the selected
 * one. A row at either end says how many entries are out of sight there.
 */
export function windowRows(rows: Line[], selected: number, room: number): Line[] {
  const total = rows.length;
  if (total <= room) return rows;
  const at = Math.max(0, Math.min(selected, total - 1));
  const more = (count: number, arrow: string): Line => [
    { text: `  ${arrow} ${count} more`, style: S.dim },
  ];
  if (room <= 1) return [rows[at]!];
  if (room === 2) return [rows[at]!, more(total - 1, "↕")];
  const inner = room - 2;
  let start = Math.max(0, Math.min(at - Math.floor(inner / 2), total - inner));
  let end = start + inner;
  // An end with one entry out of sight shows that entry instead of a count.
  if (start <= 1) {
    start = 0;
    end = room - 1;
  } else if (end >= total - 1) {
    end = total;
    start = total - (room - 1);
  }
  const out: Line[] = [];
  if (start > 0) out.push(more(start, "↑"));
  out.push(...rows.slice(start, end));
  if (end < total) out.push(more(total - end, "↓"));
  return out;
}

/** The first `keep` rows of a text; the last one ends with an ellipsis when rows were dropped. */
export function cutRows(rows: Line[], keep: number, room: number): Line[] {
  if (rows.length <= keep) return rows;
  const last = rows[keep - 1]!;
  return [
    ...rows.slice(0, keep - 1),
    [...truncateLine(last, Math.max(1, room - 2)), { text: " …", style: S.dim }],
  ];
}

export function textField(
  editor: EditorState,
  room: number,
  prompt: string,
): { line: Line; x: number } {
  const layout = layoutEditor(editor, 10_000);
  const promptWidth = textWidth(prompt);
  const visible = Math.max(4, room - promptWidth - 1);
  const text = editor.text.replace(/\n/g, " ");
  // Keep the cursor in view by showing the end of a long value.
  const column = layout.cursorColumn;
  let shown = text;
  let x = column;
  if (textWidth(text) > visible) {
    const start = Math.max(0, column - visible + 1);
    shown = graphemes(text)
      .slice(start, start + visible)
      .join("");
    x = column - start;
  }
  return { line: [{ text: prompt, style: S.dim }, { text: shown }], x: promptWidth + x };
}

/** A text field for a secret: how much was typed, and nothing of what. */
export function secretField(
  editor: EditorState,
  room: number,
  prompt: string,
): { line: Line; x: number } {
  const promptWidth = textWidth(prompt);
  const count = graphemes(editor.text).length;
  const note = count > 0 ? `  ${count} character${count === 1 ? "" : "s"}, not shown` : "";
  const dots = Math.min(count, Math.max(1, room - promptWidth - textWidth(note) - 1));
  return {
    line: [
      { text: prompt, style: S.dim },
      { text: "•".repeat(dots) },
      { text: note, style: S.dim },
    ],
    x: promptWidth + dots,
  };
}

export function hintLine(text: string, width: number): Line {
  return [{ text: `  ${truncate(text, Math.max(8, width - 2))}`, style: S.dim }];
}

/**
 * A dialog in a window too short for its box: what is asked on one line (when
 * there are two), then the entry under the pointer with its position and the
 * keys, or the text field. Every key works as in the full dialog.
 */
export function compactDialog(
  what: Line,
  entry: { label: string; index: number; total: number } | null,
  field: { line: Line; x: number } | null,
  width: number,
  maxRows: number,
): Widget {
  const lines: Line[] = [];
  if (maxRows >= 2) lines.push(truncateLine(what, width));
  let cursor: Cursor | null = null;
  if (field) {
    lines.push(truncateLine([{ text: "  " }, ...field.line], width));
    cursor = { x: 2 + field.x, y: lines.length - 1 };
  } else if (entry) {
    const keys = `  ${entry.index + 1} of ${entry.total} · ↑↓ enter esc`;
    const number = `${entry.index + 1}. `;
    const nameRoom = width - 2 - textWidth(number) - textWidth(keys);
    const row: Line = [
      { text: `${glyphs.pointer} `, style: S.accent },
      { text: number, style: S.accentBold },
      { text: nameRoom >= 6 ? truncate(entry.label, nameRoom) : entry.label, style: S.accentBold },
    ];
    if (nameRoom >= 6) row.push({ text: keys, style: S.dim });
    lines.push(truncateLine(row, width));
  }
  return { lines, cursor, hintRow: 0 };
}
