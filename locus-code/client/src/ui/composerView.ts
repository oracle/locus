// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * The composer and the menu that opens under it.
 */

import { type ChipSpan, type EditorState, chipSpans, layoutEditor } from "../input/buffer";
import { type Line, type Segment, textWidth, truncate, truncateLine } from "../render/text";
import { S, type Style, colors, glyphs } from "../render/theme";
import type { AppState } from "../state/types";
import { boxLines } from "./itemParts";
import { type MenuState, promptOffer, type UiState } from "./state";
import type { Cursor, FrameContext, Widget } from "./widgets";

export const MENU_ROWS = 8;

/** One row of the editor: its text, with the chips (a paste, a picture) set apart from the words. */
function rowSegments(
  text: string,
  start: number,
  end: number,
  chips: readonly ChipSpan[],
): Segment[] {
  const out: Segment[] = [];
  let at = start;
  for (const chip of chips) {
    const from = Math.max(chip.start, start);
    const to = Math.min(chip.end, end);
    if (from >= to) continue;
    if (from > at) out.push({ text: text.slice(at, from) });
    out.push({ text: text.slice(from, to), style: S.info });
    at = to;
  }
  if (at < end || out.length === 0) out.push({ text: text.slice(at, end) });
  return out;
}

function editorRows(
  editor: EditorState,
  width: number,
  maxRows: number,
): { rows: Segment[][]; cursor: Cursor } {
  const layout = layoutEditor(editor, width);
  let first = 0;
  if (layout.rows.length > maxRows) {
    first = Math.min(
      Math.max(0, layout.cursorRow - Math.floor(maxRows / 2)),
      layout.rows.length - maxRows,
    );
  }
  const chips = chipSpans(editor);
  const rows = layout.rows
    .slice(first, first + maxRows)
    .map((row) => rowSegments(editor.text, row.start, row.end, chips));
  return { rows, cursor: { x: layout.cursorColumn, y: layout.cursorRow - first } };
}

/**
 * The input box, in at most `maxRows` rows. Under three rows there is no room
 * for a box: the input shows alone, on one line.
 */
export function composerView(
  app: AppState,
  ui: UiState,
  ctx: FrameContext,
  maxRows = Number.POSITIVE_INFINITY,
): Widget {
  const width = ctx.width;
  const textRoom = Math.max(10, width - 6);
  const shell = ui.shellMode;
  const borderStyle: Style = shell ? S.shell : S.dim;
  const marker: Segment = shell
    ? { text: `${glyphs.shellPrompt} `, style: { fg: colors.shell, bold: true } }
    : { text: `${glyphs.prompt} `, style: S.accentBold };
  const offer = promptOffer(app, ui);
  const placeholder =
    app.phase === "crashed"
      ? "The engine has stopped: /exit to quit"
      : shell
        ? "Run a command in the workspace"
        : offer.guessed
          ? offer.text
          : `Try "${offer.text}"`;
  // Said only where Tab does it: a guess or an example, in a prompt that takes messages.
  const hint = app.phase === "crashed" || shell ? "" : "  tab to use it";
  const fits = textWidth(placeholder) + textWidth(hint) <= textRoom;
  const empty: Line = [
    marker,
    { text: truncate(placeholder, textRoom), style: S.dim },
    ...(fits && hint ? [{ text: hint, style: S.dimItalic }] : []),
  ];

  if (maxRows < 3) {
    const { rows, cursor } = editorRows(ui.editor, textRoom, 1);
    const line: Line = ui.editor.text === "" ? empty : [marker, ...(rows[0] ?? [])];
    return { lines: [truncateLine(line, width)], cursor: { x: 2 + cursor.x, y: 0 } };
  }
  const editorMax = Math.max(1, Math.min(12, Math.max(3, Math.floor(ctx.rows / 3)), maxRows - 2));
  const { rows, cursor } = editorRows(ui.editor, textRoom, editorMax);

  const content: Line[] = [];
  if (ui.editor.text === "") content.push(empty);
  else rows.forEach((row, index) => content.push([index === 0 ? marker : { text: "  " }, ...row]));
  const lines = boxLines(content, width, borderStyle);
  return { lines, cursor: { x: 2 + 2 + cursor.x, y: 1 + cursor.y } };
}

/** The completion menu under the composer, in at most `maxRows` rows. */
export function menuView(menu: MenuState, width: number, maxRows = MENU_ROWS + 1): Line[] {
  const total = menu.items.length;
  if (maxRows <= 0 || total === 0) return [];
  // The position counter takes a row when the list does not show in full.
  let visible = Math.min(MENU_ROWS, total, maxRows);
  if (visible < total && maxRows > 1) visible = Math.min(visible, maxRows - 1);
  const first = Math.min(Math.max(0, menu.selected - visible + 1), Math.max(0, total - visible));
  const shown = menu.items.slice(first, first + visible);
  const labelWidth = Math.min(28, Math.max(...shown.map((item) => textWidth(item.label))));
  const out: Line[] = shown.map((item, offset) => {
    const selected = first + offset === menu.selected;
    const label = truncate(item.label, Math.max(8, width - 6));
    const row: Line = [
      { text: selected ? `  ${glyphs.pointer} ` : "    ", style: S.accent },
      {
        text: menu.kind === "slash" ? label.padEnd(labelWidth) : label,
        style: selected ? S.accentBold : undefined,
      },
    ];
    if (item.detail) row.push({ text: `  ${item.detail}`, style: S.dim });
    return truncateLine(row, width);
  });
  if (total > visible && maxRows > visible)
    out.push([{ text: `    ${menu.selected + 1} of ${total}`, style: S.dim }]);
  return out;
}
