// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * Styled text as data. Every renderer in this directory is a pure function
 * that returns `Line[]`; a line is a list of styled segments and never holds
 * a newline. Widths are terminal cells, measured per grapheme cluster.
 */
import stringWidth from "string-width";
import type { Style } from "./theme";

export interface Segment {
  text: string;
  /** Absent and undefined mean the same: plain text. */
  style?: Style | undefined;
}
export type Line = Segment[];

const segmenter = new Intl.Segmenter(undefined, { granularity: "grapheme" });

/** Splits a string into grapheme clusters (user-perceived characters). */
export function graphemes(text: string): string[] {
  // Fast path: printable ASCII is one cluster per code unit.
  if (/^[\x20-\x7e]*$/.test(text)) return text.split("");
  const out: string[] = [];
  for (const part of segmenter.segment(text)) out.push(part.segment);
  return out;
}

/** Width of one grapheme cluster in terminal cells (0, 1 or 2). */
export function graphemeWidth(cluster: string): number {
  if (cluster.length === 1) {
    const code = cluster.charCodeAt(0);
    if (code >= 0x20 && code < 0x7f) return 1;
    if (code < 0x20 || code === 0x7f) return 0;
  }
  return stringWidth(cluster);
}

/** Width of a string in terminal cells. */
export function textWidth(text: string): number {
  if (/^[\x20-\x7e]*$/.test(text)) return text.length;
  let width = 0;
  for (const cluster of graphemes(text)) width += graphemeWidth(cluster);
  return width;
}

export function lineWidth(line: Line): number {
  let width = 0;
  for (const segment of line) width += textWidth(segment.text);
  return width;
}

export function lineText(line: Line): string {
  return line.map((segment) => segment.text).join("");
}

// CSI, OSC (terminated by BEL or ST) and two-character escape sequences.
const ANSI_PATTERN =
  // eslint-disable-next-line no-control-regex
  /\u001b\[[0-?]*[ -/]*[@-~]|\u001b\][^\u0007\u001b]*(?:\u0007|\u001b\\)|\u001b[@-Z\\-_]|\u009b[0-?]*[ -/]*[@-~]/g;
// C0 controls other than tab and newline, DEL, and C1 controls.
// eslint-disable-next-line no-control-regex
const CONTROL_PATTERN = /[\u0000-\u0008\u000b-\u001f\u007f-\u009f]/g;

/** Replaces tabs with spaces up to the next tab stop. */
export function expandTabs(text: string, tabWidth = 4): string {
  if (!text.includes("\t")) return text;
  let out = "";
  let column = 0;
  for (const cluster of graphemes(text)) {
    if (cluster === "\t") {
      const pad = tabWidth - (column % tabWidth);
      out += " ".repeat(pad);
      column += pad;
    } else if (cluster === "\n") {
      out += cluster;
      column = 0;
    } else {
      out += cluster;
      column += graphemeWidth(cluster);
    }
  }
  return out;
}

/** Shown in place of a carriage return inside a line of file content. */
export const CR_MARK = "␍";

/**
 * Makes untrusted text safe to print: escape sequences and control characters
 * are removed and tabs become spaces. Newlines are kept, and CRLF line ends
 * read as newlines.
 *
 * A carriage return inside a line is handled as `carriageReturn` says.
 * "overwrite" (the default) is what a terminal does with the output of a
 * command: the last write of each line stays, as with a progress bar. "mark"
 * is for the content of a file, where nothing was overwritten: the line stays
 * whole and the carriage return shows as a visible mark.
 *
 * This is for text that is only read. What a person is asked to approve goes
 * through `reveal`, which removes nothing.
 */
export function sanitize(text: string, carriageReturn: "overwrite" | "mark" = "overwrite"): string {
  let out = text.replace(ANSI_PATTERN, "");
  if (out.includes("\r")) {
    out = out.replace(/\r\n/g, "\n");
    if (carriageReturn === "mark") {
      out = out.replace(/\r$/, "").replace(/\r/g, CR_MARK);
    } else {
      out = out
        .split("\n")
        .map((line) => {
          const parts = line.split("\r");
          for (let i = parts.length - 1; i >= 0; i -= 1) {
            if (parts[i] !== "") return parts[i]!;
          }
          return "";
        })
        .join("\n");
    }
  }
  out = out.replace(CONTROL_PATTERN, "");
  return expandTabs(out);
}

// What `reveal` shows as a mark. The control characters a terminal obeys: C0
// other than tab and newline, DEL and C1. And the characters that draw
// nothing themselves: the line and paragraph separators, zero-width
// characters, joiners, selectors, tags, and the marks that turn the direction
// of the text around them.
const HIDDEN_PATTERN =
  // eslint-disable-next-line no-control-regex
  /[\u0000-\u0008\u000b-\u001f\u007f-\u009f\u2028\u2029\p{Default_Ignorable_Code_Point}\p{Bidi_Control}]/gu;

// One pictograph of an emoji, with a skin tone or a presentation selector.
const PICTOGRAPH = String.raw`\p{Extended_Pictographic}(?:[\u{1f3fb}-\u{1f3ff}]|\ufe0e|\ufe0f)?`;
// An emoji of several code points: pictographs held together by zero-width
// joiners, or a keycap. Its joiners and selectors belong to a picture that is
// drawn, so they hide nothing.
const EMOJI_PATTERN = new RegExp(
  String.raw`^(?:${PICTOGRAPH}(?:\u200d${PICTOGRAPH})*|[0-9#*]\ufe0f\u20e3)$`,
  "u",
);

/** True for one character that `reveal` shows as a mark: it is obeyed, or draws nothing. */
export function isHidden(character: string): boolean {
  return character.search(HIDDEN_PATTERN) !== -1;
}

/**
 * What stands for a character that is not printed as it is: its control
 * picture (`␛`, `␍`) where Unicode has one, its code point (`‹U+202E›`)
 * otherwise.
 */
function hiddenMark(character: string): string {
  const code = character.codePointAt(0) ?? 0;
  if (code < 0x20) return String.fromCodePoint(0x2400 + code);
  if (code === 0x7f) return "\u2421";
  return `‹U+${code.toString(16).toUpperCase().padStart(4, "0")}›`;
}

/**
 * Makes text that a person is asked to approve safe to print without taking
 * anything out of it: a command, an address, a path, the arguments of a tool,
 * the lines of a file change. What is drawn is what the engine holds.
 *
 * Every character a terminal would obey, and every character that draws
 * nothing or reorders what is drawn, is replaced by a visible mark: an escape
 * character, a carriage return, a zero-width space, a direction mark. The
 * text of an escape sequence stays, after the mark of its escape character.
 * An emoji is drawn as it is. Newlines are kept and tabs become spaces.
 *
 * `lineEnds` says what ends a line. "lf" (the default) is a command, where
 * a shell takes every carriage return as a character: each one is shown.
 * "crlf" is the content of a file, where a carriage return before a newline
 * or at the very end belongs to the line end: CRLF reads as a newline, and
 * only a carriage return inside a line is shown.
 */
export function reveal(text: string, lineEnds: "lf" | "crlf" = "lf"): string {
  let out = text;
  if (lineEnds === "crlf") out = out.replace(/\r\n/g, "\n").replace(/\r$/, "");
  if (out.search(HIDDEN_PATTERN) === -1) return expandTabs(out);
  let shown = "";
  for (const cluster of graphemes(out))
    shown += EMOJI_PATTERN.test(cluster) ? cluster : cluster.replace(HIDDEN_PATTERN, hiddenMark);
  return expandTabs(shown);
}

/** Cuts text to `width` cells, ending with an ellipsis when it was cut. */
export function truncate(text: string, width: number, ellipsis = "…"): string {
  if (width <= 0) return "";
  if (textWidth(text) <= width) return text;
  const room = width - textWidth(ellipsis);
  if (room <= 0) return ellipsis.slice(0, width);
  let out = "";
  let used = 0;
  for (const cluster of graphemes(text)) {
    const w = graphemeWidth(cluster);
    if (used + w > room) break;
    out += cluster;
    used += w;
  }
  return out + ellipsis;
}

/** Cuts text to `width` cells keeping the end, starting with an ellipsis. */
export function truncateStart(text: string, width: number, ellipsis = "…"): string {
  if (width <= 0) return "";
  if (textWidth(text) <= width) return text;
  const room = width - textWidth(ellipsis);
  if (room <= 0) return ellipsis.slice(0, width);
  const clusters = graphemes(text);
  let out = "";
  let used = 0;
  for (let i = clusters.length - 1; i >= 0; i -= 1) {
    const w = graphemeWidth(clusters[i]!);
    if (used + w > room) break;
    out = clusters[i]! + out;
    used += w;
  }
  return ellipsis + out;
}

function styleKey(style: Style | undefined): string {
  if (!style) return "";
  return [
    style.fg ?? "",
    style.bg ?? "",
    style.bold ? "b" : "",
    style.dim ? "d" : "",
    style.italic ? "i" : "",
    style.underline ? "u" : "",
    style.strike ? "s" : "",
    style.inverse ? "v" : "",
  ].join("|");
}

export function sameStyle(a: Style | undefined, b: Style | undefined): boolean {
  return a === b || styleKey(a) === styleKey(b);
}

/** Merges two styles; the second wins where both set an attribute. */
export function mergeStyle(base: Style | undefined, extra: Style | undefined): Style | undefined {
  if (!base) return extra;
  if (!extra) return base;
  return { ...base, ...extra };
}

/** Joins neighbouring segments that share a style and drops empty ones. */
export function compact(line: Line): Line {
  const out: Line = [];
  for (const segment of line) {
    if (segment.text === "") continue;
    const last = out[out.length - 1];
    if (last && sameStyle(last.style, segment.style)) {
      last.text += segment.text;
    } else {
      out.push({ text: segment.text, style: segment.style });
    }
  }
  return out;
}

/** Cuts a styled line to `width` cells, ending with an ellipsis when cut. */
export function truncateLine(ln: Line, width: number, ellipsis = "…"): Line {
  if (lineWidth(ln) <= width) return ln;
  const room = Math.max(0, width - textWidth(ellipsis));
  const out: Line = [];
  let used = 0;
  let lastStyle: Style | undefined;
  outer: for (const segment of ln) {
    let text = "";
    for (const cluster of graphemes(segment.text)) {
      const w = graphemeWidth(cluster);
      if (used + w > room) {
        if (text) out.push({ text, style: segment.style });
        lastStyle = segment.style;
        break outer;
      }
      text += cluster;
      used += w;
    }
    if (text) out.push({ text, style: segment.style });
    lastStyle = segment.style;
  }
  if (width > 0) {
    // On a tinted row the ellipsis keeps the row's colours; elsewhere it is dim.
    let style: Style = { dim: true };
    if (lastStyle?.bg)
      style = lastStyle.fg ? { bg: lastStyle.bg, fg: lastStyle.fg } : { bg: lastStyle.bg };
    out.push({ text: ellipsis, style });
  }
  return out;
}

/** Pads a line with spaces (in `style`) to exactly `width` cells. */
export function padLine(ln: Line, width: number, style?: Style): Line {
  const missing = width - lineWidth(ln);
  if (missing <= 0) return ln;
  return [...ln, { text: " ".repeat(missing), style }];
}

interface Atom {
  text: string;
  width: number;
  style: Style | undefined;
  space: boolean;
}

function atomsOf(ln: Line): (Atom | "\n")[] {
  const atoms: (Atom | "\n")[] = [];
  for (const segment of ln) {
    for (const cluster of graphemes(segment.text)) {
      if (cluster === "\n" || cluster === "\r\n") {
        atoms.push("\n");
        continue;
      }
      const width = graphemeWidth(cluster);
      atoms.push({ text: cluster, width, style: segment.style, space: cluster === " " });
    }
  }
  return atoms;
}

function atomsToLine(atoms: Atom[]): Line {
  return compact(atoms.map((a) => ({ text: a.text, style: a.style })));
}

/**
 * Word-wraps a styled line to `width` cells. Breaks at spaces; a word longer
 * than the width is split; wide characters may break anywhere. Leading
 * whitespace of the first row is kept, the whitespace at a break is dropped.
 * Newlines inside segments force a break. Never returns a row wider than
 * `width` (for widths of two cells or more).
 */
export function wrapLine(ln: Line, width: number): Line[] {
  const limit = Math.max(2, width);
  const rows: Line[] = [];
  let row: Atom[] = [];
  let rowWidth = 0;
  let rowHasWord = false;
  // True when the current row exists because the previous one overflowed.
  let continuation = false;
  let word: Atom[] = [];
  let wordWidth = 0;

  const pushRow = (byWrap: boolean): void => {
    if (byWrap) {
      for (let last = row.at(-1); last?.space; last = row.at(-1)) {
        row.pop();
        rowWidth -= last.width;
      }
    }
    rows.push(atomsToLine(row));
    row = [];
    rowWidth = 0;
    rowHasWord = false;
    continuation = byWrap;
  };

  const flushWord = (): void => {
    if (word.length === 0) return;
    if (rowWidth + wordWidth > limit && rowHasWord) pushRow(true);
    if (rowWidth + wordWidth <= limit) {
      row.push(...word);
      rowWidth += wordWidth;
    } else {
      // The word alone does not fit: split it cell by cell.
      for (const atom of word) {
        if (rowWidth + atom.width > limit && rowWidth > 0) pushRow(true);
        row.push(atom);
        rowWidth += atom.width;
      }
    }
    rowHasWord = true;
    word = [];
    wordWidth = 0;
  };

  for (const atom of atomsOf(ln)) {
    if (atom === "\n") {
      flushWord();
      pushRow(false);
      continue;
    }
    if (atom.space) {
      flushWord();
      // Whitespace at a wrap point is dropped; indentation is kept.
      // eslint-disable-next-line @typescript-eslint/no-unnecessary-condition -- set by pushRow, which the flow analysis does not follow
      if (continuation && rowWidth === 0) continue;
      if (rowWidth + atom.width > limit) {
        pushRow(true);
        continue;
      }
      row.push(atom);
      rowWidth += atom.width;
      continue;
    }
    if (atom.width >= 2) {
      // Wide characters (CJK, emoji) are break opportunities on their own.
      flushWord();
      word.push(atom);
      wordWidth = atom.width;
      flushWord();
      continue;
    }
    word.push(atom);
    wordWidth += atom.width;
  }
  flushWord();
  if (row.length > 0 || rows.length === 0) pushRow(false);
  return rows;
}

/**
 * Splits a styled line at exactly `width` cells with no regard for words,
 * keeping all whitespace. Used for code and diffs, where spacing matters.
 */
export function hardWrapLine(ln: Line, width: number): Line[] {
  const limit = Math.max(2, width);
  const rows: Line[] = [];
  let row: Atom[] = [];
  let rowWidth = 0;
  for (const atom of atomsOf(ln)) {
    if (atom === "\n") {
      rows.push(atomsToLine(row));
      row = [];
      rowWidth = 0;
      continue;
    }
    if (rowWidth + atom.width > limit && rowWidth > 0) {
      rows.push(atomsToLine(row));
      row = [];
      rowWidth = 0;
    }
    row.push(atom);
    rowWidth += atom.width;
  }
  if (row.length > 0 || rows.length === 0) rows.push(atomsToLine(row));
  return rows;
}

/** Word-wraps plain text (which may hold newlines) into styled rows. */
export function wrapText(text: string, width: number, style?: Style): Line[] {
  const rows: Line[] = [];
  for (const part of text.split("\n")) {
    rows.push(...wrapLine([{ text: part, style }], width));
  }
  return rows;
}

/** Prefixes the first row with `first` and every other row with `rest`. */
export function prefixLines(rows: Line[], first: Line, rest: Line): Line[] {
  return rows.map((row, index) => [...(index === 0 ? first : rest), ...row]);
}

export function indentLines(rows: Line[], cells: number): Line[] {
  if (cells <= 0) return rows;
  const pad = " ".repeat(cells);
  return rows.map((row) => (row.length === 0 ? row : [{ text: pad }, ...row]));
}

export const BLANK: Line = [];
