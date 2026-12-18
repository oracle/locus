// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * The text editor behind the composer, as pure functions over an immutable
 * state. The cursor is a UTF-16 offset that always sits on a unit boundary,
 * where a unit is a grapheme cluster (so emoji and combining marks move and
 * delete as one) or a whole chip: a large paste or an attached picture.
 */
import { graphemeWidth, graphemes } from "../render/text";

/** A picture attached to the message being written. */
export interface EditorImage {
  mimeType: string;
  /** The picture, base64-encoded. */
  data: string;
  /** Its size before encoding. */
  bytes: number;
}

export interface EditorState {
  text: string;
  cursor: number;
  /** Last killed text, for yank. */
  kill: string;
  /** Contents of large pastes, shown in the text as chips. */
  pastes: Readonly<Record<number, string>>;
  nextPaste: number;
  /** Attached pictures, shown in the text as `[Image #n]` chips. */
  images: Readonly<Record<number, EditorImage>>;
  nextImage: number;
  /** Column that vertical movement tries to keep. */
  goalColumn: number | null;
}

export const EMPTY_EDITOR: EditorState = {
  text: "",
  cursor: 0,
  kill: "",
  pastes: {},
  nextPaste: 1,
  images: {},
  nextImage: 1,
  goalColumn: null,
};

export const PASTE_CHIP_CHARS = 2000;
export const PASTE_CHIP_LINES = 30;

const CHIP = /\[Pasted text #(\d+) \+(\d+) lines\]/g;
/** A picture label; group 1 is its number. */
const IMAGE_LABEL = /\[Image #(\d+)\]/g;
/** Either chip: group 1 is a paste number, group 3 a picture number. */
const ANY_CHIP = /\[Pasted text #(\d+) \+(\d+) lines\]|\[Image #(\d+)\]/g;

export function imageLabel(id: number): string {
  return `[Image #${id}]`;
}

export function editorFromText(text: string, base: EditorState = EMPTY_EDITOR): EditorState {
  return { ...base, text, cursor: text.length, goalColumn: null };
}

interface Unit {
  start: number;
  end: number;
  text: string;
  width: number;
}

/** A chip in the text: a paste or a picture this editor holds. */
export interface ChipSpan {
  start: number;
  end: number;
  kind: "paste" | "image";
  id: number;
}

/** Where the chips are. A label whose paste or picture is not held is plain text. */
export function chipSpans(state: Pick<EditorState, "text" | "pastes" | "images">): ChipSpan[] {
  const spans: ChipSpan[] = [];
  ANY_CHIP.lastIndex = 0;
  for (let match = ANY_CHIP.exec(state.text); match !== null; match = ANY_CHIP.exec(state.text)) {
    const paste = match[1] !== undefined;
    const id = Number(paste ? match[1] : match[3]);
    if (!(id in (paste ? state.pastes : state.images))) continue;
    spans.push({
      start: match.index,
      end: match.index + match[0].length,
      kind: paste ? "paste" : "image",
      id,
    });
  }
  return spans;
}

/** Splits the text into editing units: chips first, grapheme clusters otherwise. */
function unitsOf(state: Pick<EditorState, "text" | "pastes" | "images">): Unit[] {
  const { text } = state;
  const units: Unit[] = [];
  const pushPlain = (from: number, to: number): void => {
    let offset = from;
    for (const cluster of graphemes(text.slice(from, to))) {
      const width = cluster === "\n" ? 0 : graphemeWidth(cluster);
      units.push({ start: offset, end: offset + cluster.length, text: cluster, width });
      offset += cluster.length;
    }
  };
  let last = 0;
  for (const span of chipSpans(state)) {
    pushPlain(last, span.start);
    units.push({
      start: span.start,
      end: span.end,
      text: text.slice(span.start, span.end),
      width: span.end - span.start,
    });
    last = span.end;
  }
  pushPlain(last, text.length);
  return units;
}

function unitIndexAt(units: Unit[], cursor: number): number {
  // Index of the first unit starting at or after the cursor.
  let low = 0;
  let high = units.length;
  while (low < high) {
    const mid = (low + high) >> 1;
    if (units[mid]!.start < cursor) low = mid + 1;
    else high = mid;
  }
  return low;
}

function withCursor(state: EditorState, cursor: number): EditorState {
  return cursor === state.cursor && state.goalColumn === null
    ? state
    : { ...state, cursor, goalColumn: null };
}

function replaceRange(
  state: EditorState,
  from: number,
  to: number,
  insert: string,
  kill?: string,
): EditorState {
  return {
    ...state,
    text: state.text.slice(0, from) + insert + state.text.slice(to),
    cursor: from + insert.length,
    kill: kill !== undefined && kill !== "" ? kill : state.kill,
    goalColumn: null,
  };
}

/** Typed text: control characters are dropped and tabs become spaces. */
function cleanTyped(text: string): string {
  return (
    text
      .replace(/\r\n?/g, "\n")
      .replace(/\t/g, "    ")
      // eslint-disable-next-line no-control-regex
      .replace(/[\u0000-\u0009\u000b-\u001f\u007f-\u009f]/g, "")
  );
}

export function insertText(state: EditorState, text: string): EditorState {
  const clean = cleanTyped(text);
  if (clean === "") return state;
  return replaceRange(state, state.cursor, state.cursor, clean);
}

/**
 * Inserts pasted text verbatim. A very large paste is kept aside and shown as
 * a chip (`[Pasted text #1 +42 lines]`) that `expandPastes` turns back into
 * the content when the message is sent.
 */
export function pasteText(state: EditorState, text: string): EditorState {
  const normalised = text.replace(/\r\n?/g, "\n");
  const lines = normalised.split("\n").length;
  if (normalised.length <= PASTE_CHIP_CHARS && lines <= PASTE_CHIP_LINES)
    return insertText(state, normalised);
  const id = state.nextPaste;
  const chip = `[Pasted text #${id} +${lines} lines]`;
  const next = replaceRange(state, state.cursor, state.cursor, chip);
  return { ...next, pastes: { ...state.pastes, [id]: normalised }, nextPaste: id + 1 };
}

/** The text to send: every chip replaced by the paste it stands for. */
export function expandPastes(state: Pick<EditorState, "text" | "pastes">): string {
  return state.text.replace(CHIP, (whole, id: string) => state.pastes[Number(id)] ?? whole);
}

/** The numbers of the picture labels written in `text`, in order, repeats included. */
export function imageLabels(text: string): number[] {
  return [...text.matchAll(IMAGE_LABEL)].map((match) => Number(match[1]));
}

/** How many pictures the text refers to and this editor holds. */
export function attachedImages(state: Pick<EditorState, "text" | "pastes" | "images">): number {
  return new Set(
    chipSpans(state)
      .filter((span) => span.kind === "image")
      .map((span) => span.id),
  ).size;
}

/**
 * Attaches a picture: its chip goes in at the cursor, set off from the words
 * around it by a space. The number is one no label in the text carries, so a
 * label left over from an earlier message never comes to mean this picture.
 */
export function insertImage(state: EditorState, image: EditorImage): EditorState {
  const id = Math.max(state.nextImage, ...imageLabels(state.text).map((used) => used + 1));
  const before = state.text[state.cursor - 1];
  const lead = before !== undefined && !/\s/.test(before) ? " " : "";
  const next = replaceRange(state, state.cursor, state.cursor, `${lead}${imageLabel(id)} `);
  return { ...next, images: { ...state.images, [id]: image }, nextImage: id + 1 };
}

/** An editor holding `text` and the pictures its labels 1..n stand for. */
export function editorWithImages(
  text: string,
  images: readonly EditorImage[],
  base: EditorState = EMPTY_EDITOR,
): EditorState {
  const held: Record<number, EditorImage> = {};
  images.forEach((image, index) => {
    held[index + 1] = image;
  });
  return { ...editorFromText(text, base), images: held, nextImage: images.length + 1 };
}

/**
 * The message to send: the text with every paste chip expanded, and the
 * pictures it refers to. Pictures are numbered 1..n in the order their labels
 * first appear, and picture k is the one `[Image #k]` stands for; a picture
 * whose label was deleted is not sent. A label that stands for no picture is
 * left as written, unless it would read as one of the pictures sent: then it
 * says that nothing is attached to it.
 */
export function composeMessage(state: Pick<EditorState, "text" | "pastes" | "images">): {
  text: string;
  images: EditorImage[];
} {
  const images: EditorImage[] = [];
  const numbers = new Map<number, number>();
  // Text as written or pasted, and the pictures between: a label inside a
  // paste is words, never a picture.
  const parts: (string | number)[] = [];
  let last = 0;
  for (const span of chipSpans(state)) {
    parts.push(state.text.slice(last, span.start));
    last = span.end;
    if (span.kind === "paste") {
      parts.push(state.pastes[span.id]!);
      continue;
    }
    let number = numbers.get(span.id);
    if (number === undefined) {
      images.push(state.images[span.id]!);
      number = images.length;
      numbers.set(span.id, number);
    }
    parts.push(number);
  }
  parts.push(state.text.slice(last));
  const unattached = (text: string): string =>
    text.replace(IMAGE_LABEL, (whole, id: string) =>
      Number(id) <= images.length ? `[Image #${id}: not attached]` : whole,
    );
  // Neighbouring text is read as one piece: a label is never missed for
  // lying across two of them.
  let text = "";
  let run = "";
  for (const part of parts) {
    if (typeof part === "string") {
      run += part;
      continue;
    }
    text += unattached(run) + imageLabel(part);
    run = "";
  }
  return { text: text + unattached(run), images };
}

export function moveLeft(state: EditorState): EditorState {
  const units = unitsOf(state);
  const index = unitIndexAt(units, state.cursor);
  return index === 0 ? withCursor(state, 0) : withCursor(state, units[index - 1]!.start);
}

export function moveRight(state: EditorState): EditorState {
  const units = unitsOf(state);
  const index = unitIndexAt(units, state.cursor);
  return index >= units.length
    ? withCursor(state, state.text.length)
    : withCursor(state, units[index]!.end);
}

const WORD = /[\p{L}\p{N}_]/u;

function wordStartBefore(state: EditorState, isWord: (unit: Unit) => boolean): number {
  const units = unitsOf(state);
  let index = unitIndexAt(units, state.cursor);
  while (index > 0 && !isWord(units[index - 1]!)) index -= 1;
  while (index > 0 && isWord(units[index - 1]!)) index -= 1;
  return index >= units.length ? state.text.length : units[index]!.start;
}

function wordEndAfter(state: EditorState, isWord: (unit: Unit) => boolean): number {
  const units = unitsOf(state);
  let index = unitIndexAt(units, state.cursor);
  while (index < units.length && !isWord(units[index]!)) index += 1;
  while (index < units.length && isWord(units[index]!)) index += 1;
  return index >= units.length ? state.text.length : units[index]!.start;
}

const isWordUnit = (unit: Unit): boolean => unit.text.length > 4 || WORD.test(unit.text);
const isNonSpace = (unit: Unit): boolean => !/^\s+$/.test(unit.text);

export function moveWordLeft(state: EditorState): EditorState {
  return withCursor(state, wordStartBefore(state, isWordUnit));
}

export function moveWordRight(state: EditorState): EditorState {
  return withCursor(state, wordEndAfter(state, isWordUnit));
}

/** Start of the logical line (after the previous newline). */
export function moveLineStart(state: EditorState): EditorState {
  return withCursor(state, state.text.lastIndexOf("\n", state.cursor - 1) + 1);
}

export function moveLineEnd(state: EditorState): EditorState {
  const end = state.text.indexOf("\n", state.cursor);
  return withCursor(state, end === -1 ? state.text.length : end);
}

export function backspace(state: EditorState): EditorState {
  const units = unitsOf(state);
  const index = unitIndexAt(units, state.cursor);
  if (index === 0) return state;
  return replaceRange(state, units[index - 1]!.start, state.cursor, "");
}

export function deleteForward(state: EditorState): EditorState {
  const units = unitsOf(state);
  const index = unitIndexAt(units, state.cursor);
  if (index >= units.length) return state;
  return replaceRange(state, state.cursor, units[index]!.end, "");
}

/** Ctrl+W: delete back to the previous whitespace. */
export function deleteWordBackward(state: EditorState): EditorState {
  const from = wordStartBefore(state, isNonSpace);
  return from === state.cursor
    ? state
    : replaceRange(state, from, state.cursor, "", state.text.slice(from, state.cursor));
}

/** Alt+Backspace: delete back over one word (letters and digits). */
export function deleteWordBackwardAlnum(state: EditorState): EditorState {
  const from = wordStartBefore(state, isWordUnit);
  return from === state.cursor
    ? state
    : replaceRange(state, from, state.cursor, "", state.text.slice(from, state.cursor));
}

export function deleteWordForward(state: EditorState): EditorState {
  const to = wordEndAfter(state, isWordUnit);
  if (to === state.cursor) return state;
  const next = replaceRange(state, state.cursor, to, "", state.text.slice(state.cursor, to));
  return { ...next, cursor: state.cursor };
}

/** Ctrl+K: kill to the end of the line (or the newline itself when at the end). */
export function killToEnd(state: EditorState): EditorState {
  let end = state.text.indexOf("\n", state.cursor);
  if (end === -1) end = state.text.length;
  if (end === state.cursor && end < state.text.length) end += 1;
  if (end === state.cursor) return state;
  const next = replaceRange(state, state.cursor, end, "", state.text.slice(state.cursor, end));
  return { ...next, cursor: state.cursor };
}

/** Ctrl+U: kill to the start of the line. */
export function killToStart(state: EditorState): EditorState {
  const start = state.text.lastIndexOf("\n", state.cursor - 1) + 1;
  if (start === state.cursor) return state;
  return replaceRange(state, start, state.cursor, "", state.text.slice(start, state.cursor));
}

export function yank(state: EditorState): EditorState {
  return state.kill === "" ? state : replaceRange(state, state.cursor, state.cursor, state.kill);
}

export interface VisualRow {
  /** Offsets into the text; `end` excludes the newline that ends the row. */
  start: number;
  end: number;
  text: string;
  width: number;
}

export interface Layout {
  rows: VisualRow[];
  cursorRow: number;
  cursorColumn: number;
}

/**
 * Wraps the text into visual rows of at most `width` cells, breaking after a
 * space where one exists, and locates the cursor.
 */
export function layoutEditor(
  state: Pick<EditorState, "text" | "pastes" | "images" | "cursor">,
  width: number,
): Layout {
  const limit = Math.max(2, width);
  const units = unitsOf(state);
  const rows: VisualRow[] = [];
  let rowStart = 0;
  let rowWidth = 0;
  let rowUnits: Unit[] = [];
  // Index in rowUnits just after the last space: the preferred break.
  let breakAt = -1;

  const closeRow = (end: number): void => {
    rows.push({ start: rowStart, end, text: state.text.slice(rowStart, end), width: rowWidth });
  };

  for (const unit of units) {
    if (unit.text === "\n") {
      closeRow(unit.start);
      rowStart = unit.end;
      rowWidth = 0;
      rowUnits = [];
      breakAt = -1;
      continue;
    }
    if (rowWidth + unit.width > limit && rowUnits.length > 0) {
      if (breakAt > 0 && breakAt < rowUnits.length && unit.text !== " ") {
        // Move the unfinished word to the next row.
        const carried = rowUnits.slice(breakAt);
        const carriedWidth = carried.reduce((sum, u) => sum + u.width, 0);
        const breakOffset = carried[0]!.start;
        rowWidth -= carriedWidth;
        closeRow(breakOffset);
        rowStart = breakOffset;
        rowUnits = carried;
        rowWidth = carriedWidth;
      } else {
        closeRow(unit.start);
        rowStart = unit.start;
        rowUnits = [];
        rowWidth = 0;
      }
      breakAt = -1;
    }
    rowUnits.push(unit);
    rowWidth += unit.width;
    if (unit.text === " ") breakAt = rowUnits.length;
  }
  closeRow(state.text.length);

  // The cursor belongs to the last row that starts at or before it.
  let cursorRow = 0;
  for (let index = 0; index < rows.length; index += 1) {
    if (rows[index]!.start <= state.cursor) cursorRow = index;
    else break;
  }
  const row = rows[cursorRow]!;
  let cursorColumn = 0;
  for (const unit of units) {
    if (unit.start < row.start) continue;
    if (unit.start >= state.cursor) break;
    cursorColumn += unit.width;
  }
  return { rows, cursorRow, cursorColumn };
}

function offsetAtColumn(state: EditorState, row: VisualRow, column: number): number {
  let used = 0;
  let offset = row.start;
  for (const unit of unitsOf(state)) {
    if (unit.start < row.start) continue;
    if (unit.start >= row.end) break;
    if (used + unit.width > column) break;
    used += unit.width;
    offset = unit.end;
  }
  return offset;
}

function moveVertical(
  state: EditorState,
  width: number,
  delta: -1 | 1,
): { state: EditorState; moved: boolean } {
  const layout = layoutEditor(state, width);
  const target = layout.cursorRow + delta;
  if (target < 0 || target >= layout.rows.length) return { state, moved: false };
  const goal = state.goalColumn ?? layout.cursorColumn;
  const cursor = offsetAtColumn(state, layout.rows[target]!, goal);
  return { state: { ...state, cursor, goalColumn: goal }, moved: true };
}

/** Moves one visual row up; `moved` is false on the first row. */
export function moveUp(state: EditorState, width: number): { state: EditorState; moved: boolean } {
  return moveVertical(state, width, -1);
}

/** Moves one visual row down; `moved` is false on the last row. */
export function moveDown(
  state: EditorState,
  width: number,
): { state: EditorState; moved: boolean } {
  return moveVertical(state, width, 1);
}

export function isEmpty(state: EditorState): boolean {
  return state.text.length === 0;
}
