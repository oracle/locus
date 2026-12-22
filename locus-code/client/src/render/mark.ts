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

/** Frames of one turn of the mark about its upright axis; frame 0 is the mark at rest. */
export const MARK_TURN_FRAMES = 12;

/** A braille cell is two dots wide and four high. */
const CELL_DOTS_X = 2;
const CELL_DOTS_Y = 4;
const BRAILLE = 0x2800;
/** The bit of each dot of a cell, by row and then by column. */
const DOT_BITS: readonly (readonly number[])[] = [
  [0x01, 0x08],
  [0x02, 0x10],
  [0x04, 0x20],
  [0x40, 0x80],
];
/** Seen edge-on the mark is still this much of its width: a line, not nothing. */
const EDGE_ON = 1 / 12;

type Dot = "" | "o" | "r";

/** The mark as dots: every dot that is drawn, with the colour class of its cell. */
function markDots(): Dot[][] {
  const grid: Dot[][] = [];
  for (const { text, colour } of MARK_ROWS) {
    const cells = graphemes(text);
    for (let dy = 0; dy < CELL_DOTS_Y; dy += 1) {
      const row: Dot[] = [];
      cells.forEach((cell, index) => {
        const bits = (cell.codePointAt(0) ?? BRAILLE) - BRAILLE;
        for (let dx = 0; dx < CELL_DOTS_X; dx += 1) {
          const drawn = bits > 0 && bits <= 0xff && (bits & DOT_BITS[dy]![dx]!) !== 0;
          row.push(drawn ? (colour[index] === "r" ? "r" : "o") : "");
        }
      });
      grid.push(row);
    }
  }
  return grid;
}

/**
 * The dots of the mark turned about its upright axis: `across` is how wide it
 * shows, from 1 (at rest) through 0 (edge-on) to -1 (its back, mirrored). A
 * dot shows where any dot of the mark lands on it, so the outline stays whole
 * as it narrows.
 */
function turned(grid: readonly (readonly Dot[])[], across: number): Dot[][] {
  const width = grid[0]?.length ?? 0;
  const centre = (width - 1) / 2;
  const scale = Math.max(Math.abs(across), EDGE_ON);
  const side = across < 0 ? -1 : 1;
  return grid.map((row) => {
    const out: Dot[] = Array.from({ length: width }, (): Dot => "");
    row.forEach((dot, x) => {
      if (dot === "") return;
      const at = Math.round(centre + side * (x - centre) * scale);
      // Red in front: the inner figure is what the outline closes around.
      if (out[at] !== "r") out[at] = dot;
    });
    return out;
  });
}

/** One cell from its dots: the braille character, and the colour class most of its dots have. */
function cellAt(grid: readonly (readonly Dot[])[], top: number, left: number): [string, string] {
  let bits = 0;
  let red = 0;
  let drawn = 0;
  for (let dy = 0; dy < CELL_DOTS_Y; dy += 1) {
    for (let dx = 0; dx < CELL_DOTS_X; dx += 1) {
      const dot = grid[top + dy]?.[left + dx] ?? "";
      if (dot === "") continue;
      bits |= DOT_BITS[dy]![dx]!;
      drawn += 1;
      if (dot === "r") red += 1;
    }
  }
  if (bits === 0) return [" ", " "];
  return [String.fromCodePoint(BRAILLE + bits), red * 2 >= drawn ? "r" : "o"];
}

/** Dots back into rows of braille cells. */
function cellRows(grid: readonly (readonly Dot[])[]): { text: string; colour: string }[] {
  const rows: { text: string; colour: string }[] = [];
  for (let top = 0; top < grid.length; top += CELL_DOTS_Y) {
    let text = "";
    let colour = "";
    for (let left = 0; left < (grid[top]?.length ?? 0); left += CELL_DOTS_X) {
      const [cell, kind] = cellAt(grid, top, left);
      text += cell;
      colour += kind;
    }
    rows.push({ text, colour });
  }
  return rows;
}

function styled(rows: readonly { text: string; colour: string }[]): Line[] {
  return rows.map(({ text, colour }) => {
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

let turnFrames: Line[][] | null = null;

/** Every frame of one turn, worked out once: the mark at rest, then narrower, its back, and round. */
function framesOfTurn(): Line[][] {
  if (turnFrames !== null) return turnFrames;
  const dots = markDots();
  turnFrames = Array.from({ length: MARK_TURN_FRAMES }, (_, frame) => {
    if (frame === 0) return styled(MARK_ROWS);
    const across = Math.cos((2 * Math.PI * frame) / MARK_TURN_FRAMES);
    return styled(cellRows(turned(dots, across)));
  });
  return turnFrames;
}

/**
 * The mark as styled lines: one per row, each `MARK_WIDTH` cells wide. `frame`
 * turns it: frame 0, and every `MARK_TURN_FRAMES`th after it, is the mark at rest.
 */
export function markLines(frame = 0): Line[] {
  const frames = framesOfTurn();
  const index = ((Math.trunc(frame) % frames.length) + frames.length) % frames.length;
  return frames[index]!;
}

/** What a terminal on Windows names itself with, when it is one whose font has the braille cells. */
const NAMED_ON_WINDOWS = ["WT_SESSION", "TERM_PROGRAM", "TERMINAL_EMULATOR", "TERM"];

/**
 * True when the terminal can draw the mark: it is not a dumb terminal, and
 * its locale is UTF-8 (the one in effect: LC_ALL, else LC_CTYPE, else LANG).
 *
 * A console of Windows names no locale: Node writes to it in Unicode whatever
 * its code page, and what decides is the font of the window. Windows Terminal
 * and the terminals of editors draw braille; the console window of old
 * (Consolas, Lucida Console) shows a box for every cell. So there the mark is
 * drawn in a terminal that names itself, and the banner stays compact in a
 * console that does not.
 */
export function markSupported(
  env: Record<string, string | undefined> = process.env,
  platform: NodeJS.Platform = process.platform,
): boolean {
  if (env["TERM"] === "dumb") return false;
  if (platform === "win32") return NAMED_ON_WINDOWS.some((name) => Boolean(env[name]));
  const locale = env["LC_ALL"] || env["LC_CTYPE"] || env["LANG"] || "";
  return /utf-?8/i.test(locale);
}

/** True when the banner of a terminal this size, in this environment, shows the mark. */
export function showsMark(
  env: Record<string, string | undefined>,
  columns: number,
  rows: number,
  platform: NodeJS.Platform = process.platform,
): boolean {
  return columns >= MARK_MIN_COLUMNS && rows >= MARK_MIN_ROWS && markSupported(env, platform);
}
