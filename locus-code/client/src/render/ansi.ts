// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * Turns styled lines into a string with ANSI escapes. Chalk decides what the
 * terminal supports: under NO_COLOR every style is dropped and the text alone
 * is written.
 */
import chalk, { type ChalkInstance } from "chalk";
import type { Style } from "../theme";
import type { Line } from "./text";

/** 0 no colour, 1 sixteen colours, 2 256 colours, 3 true colour. */
export function colorLevel(): number {
  return chalk.level;
}

function painter(style: Style): ChalkInstance {
  let paint: ChalkInstance = chalk;
  if (style.fg) paint = style.fg.startsWith("#") ? paint.hex(style.fg) : ((paint as unknown as Record<string, ChalkInstance>)[style.fg] ?? paint);
  if (style.bg) paint = style.bg.startsWith("#") ? paint.bgHex(style.bg) : paint;
  if (style.bold) paint = paint.bold;
  if (style.dim) paint = paint.dim;
  if (style.italic) paint = paint.italic;
  if (style.underline) paint = paint.underline;
  if (style.strike) paint = paint.strikethrough;
  if (style.inverse) paint = paint.inverse;
  return paint;
}

export function lineToAnsi(line: Line): string {
  let out = "";
  for (const segment of line) {
    if (segment.text === "") continue;
    out += segment.style && chalk.level > 0 ? painter(segment.style)(segment.text) : segment.text;
  }
  return out;
}

/** Joins lines with newlines. An empty line is written as one space so it keeps its row. */
export function linesToAnsi(lines: readonly Line[]): string {
  return lines.map((line) => lineToAnsi(line) || " ").join("\n");
}
