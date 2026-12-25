// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * The picker: a list to choose one entry from, with a filter.
 */

import { type Line, sanitize, textWidth, truncate, truncateLine, wrapText } from "../render/text";
import { S, glyphs } from "../render/theme";
import { boxLines } from "./itemParts";
import { type PickerState, pickerMatches } from "./state";
import {
  type Cursor,
  type FrameContext,
  type Widget,
  compactDialog,
  hintLine,
  textField,
} from "./widgets";

const PICKER_ROWS = 10;

/** A picker (sessions, models, modes), fitted into `maxRows` rows. */
export function pickerView(
  picker: PickerState,
  ctx: FrameContext,
  maxRows = Number.POSITIVE_INFINITY,
): Widget {
  const width = ctx.width;
  const room = Math.max(10, width - 4);
  const matches = pickerMatches(picker);
  const nothing = picker.request.items.length === 0 ? picker.request.empty : "No match";

  // Two borders, the filter and the key hints, then at least one entry.
  const listRoom = maxRows - 4;
  if (listRoom < 1) {
    const chosen = matches[picker.selected];
    const what: Line = [{ text: picker.request.title, style: S.accentBold }];
    if (picker.filter.text !== "")
      what.push({ text: `  filter: ${picker.filter.text.replace(/\n/g, " ")}`, style: S.dim });
    const entry = chosen
      ? { label: sanitize(chosen.label), index: picker.selected, total: matches.length }
      : { label: nothing, index: 0, total: 1 };
    return compactDialog(what, entry, null, width, maxRows);
  }

  const content: Line[] = [];
  // The note goes under the list, where there is room for it beside one entry at least.
  const noted = picker.request.note ? wrapText(sanitize(picker.request.note), room, S.dim) : [];
  const note = listRoom - noted.length - 1 >= 1 ? noted : [];
  const field = textField(picker.filter, room, "filter: ");
  content.push(field.line);
  const cursor: Cursor = { x: 2 + field.x, y: 1 };

  if (matches.length === 0) {
    content.push([{ text: nothing, style: S.dim }]);
  } else {
    // The position counter takes a row when the list does not show in full.
    const entryRoom = note.length > 0 ? listRoom - note.length - 1 : listRoom;
    let visible = Math.min(PICKER_ROWS, matches.length, entryRoom);
    if (visible < matches.length && entryRoom > 1) visible = Math.min(visible, entryRoom - 1);
    const first = Math.min(
      Math.max(0, picker.selected - visible + 1),
      Math.max(0, matches.length - visible),
    );
    const shown = matches.slice(first, first + visible);
    const detailWidth = Math.min(
      Math.floor(room / 2),
      Math.max(0, ...shown.map((item) => textWidth(item.detail))),
    );
    for (let offset = 0; offset < shown.length; offset += 1) {
      const item = shown[offset]!;
      const active = first + offset === picker.selected;
      const current = item.id === picker.request.current;
      const labelRoom = Math.max(8, room - 2 - (detailWidth > 0 ? detailWidth + 2 : 0));
      const label = truncate(sanitize(item.label) + (current ? "  (current)" : ""), labelRoom);
      const row: Line = [
        { text: active ? `${glyphs.pointer} ` : "  ", style: S.accent },
        { text: label, style: active ? S.accentBold : undefined },
      ];
      if (detailWidth > 0) {
        const detail = truncate(sanitize(item.detail), detailWidth);
        const gap = room - 2 - textWidth(label) - textWidth(detail);
        row.push({ text: " ".repeat(Math.max(2, gap)) }, { text: detail, style: S.dim });
      }
      content.push(truncateLine(row, room));
    }
    if (matches.length > visible && entryRoom > visible)
      content.push([{ text: `  ${picker.selected + 1} of ${matches.length}`, style: S.dim }]);
  }
  if (note.length > 0) content.push([], ...note);
  const lines = boxLines(content, width, S.accent, [
    { text: picker.request.title, style: S.accentBold },
  ]);
  lines.push(hintLine("enter to select · esc to close · type to filter", width));
  return { lines, cursor, hintRow: lines.length - 1 };
}
