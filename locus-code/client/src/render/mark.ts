// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * The Locus mark for the start-up banner, drawn with braille characters: six
 * rows of twelve cells. The rows are generated from docs/img/mark.svg and are
 * data: they are not edited by hand.
 *
 * Every cell has a colour class. `o` is the outline, written in the
 * terminal's own foreground so it shows on light and dark themes alike; `r`
 * is Oracle red, through the same colour layer as everything else (256-colour
 * terminals and NO_COLOR degrade it the usual way); a space is an empty cell.
 */
import { graphemes, type Line } from "./text";
import { colors, type Style } from "./theme";

export const MARK_ROWS: readonly { text: string; colour: string }[] = [
  { text: "    ⣠⠞⠳⣄    ", colour: "    oooo    " },
  { text: "  ⣠⠞⡖⠲⠤⣀⠳⣄  ", colour: "  oorrrroo  " },
  { text: "⣠⠞⠁⡜⢰⡶⢶⡆⢉⡇⠳⣄", colour: "ooorrrrrrroo" },
  { text: "⠙⢦⢸⣁⠸⠷⠾⠇⡜⢀⡴⠋", colour: "oorrrrrrrooo" },
  { text: "  ⠙⢦⠉⠒⠦⠼⡴⠋  ", colour: "  oorrrroo  " },
  { text: "    ⠙⢦⡴⠋    ", colour: "    oooo    " },
];

/** Width of every row of the mark, in terminal cells. */
export const MARK_WIDTH = 12;
/** The banner shows the mark from this many columns and rows; under them it stays compact. */
export const MARK_MIN_COLUMNS = 60;
export const MARK_MIN_ROWS = 16;

const RED: Style = { fg: colors.accent };

/** The mark as styled lines: one per row, each `MARK_WIDTH` cells wide. */
export function markLines(): Line[] {
  return MARK_ROWS.map(({ text, colour }) => {
    const line: Line = [];
    const cells = graphemes(text);
    let start = 0;
    for (let index = 1; index <= cells.length; index += 1) {
      if (index < cells.length && colour[index] === colour[start]) continue;
      const run = cells.slice(start, index).join("");
      line.push(colour[start] === "r" ? { text: run, style: RED } : { text: run });
      start = index;
    }
    return line;
  });
}

/**
 * True when the terminal can draw the mark: its locale is UTF-8 (the one in
 * effect: LC_ALL, else LC_CTYPE, else LANG) and it is not a dumb terminal.
 */
export function markSupported(env: Record<string, string | undefined> = process.env): boolean {
  if (env["TERM"] === "dumb") return false;
  const locale = env["LC_ALL"] || env["LC_CTYPE"] || env["LANG"] || "";
  return /utf-?8/i.test(locale);
}

/** True when the banner of a terminal this size, in this environment, shows the mark. */
export function showsMark(
  env: Record<string, string | undefined>,
  columns: number,
  rows: number,
): boolean {
  return columns >= MARK_MIN_COLUMNS && rows >= MARK_MIN_ROWS && markSupported(env);
}
