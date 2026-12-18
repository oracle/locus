// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * Turns styled lines into a string with ANSI escapes. Chalk decides what the
 * terminal supports; under NO_COLOR every style is dropped and the text alone
 * is written.
 */
import chalk, { type ChalkInstance } from "chalk";
import type { Line } from "./text";
import type { Style } from "./theme";

/**
 * True when the environment asks for no colour: `NO_COLOR` set to anything
 * but the empty string (https://no-color.org). Chalk does not read it. An
 * explicit `FORCE_COLOR` still wins, as it does in Node itself.
 */
export function noColorRequested(env: Record<string, string | undefined> = process.env): boolean {
  const value = env["NO_COLOR"];
  return value !== undefined && value !== "" && env["FORCE_COLOR"] === undefined;
}

/** Applies `NO_COLOR` to the painter. Called once when the module loads. */
export function applyColorEnvironment(env: Record<string, string | undefined> = process.env): void {
  if (noColorRequested(env)) chalk.level = 0;
}

applyColorEnvironment();

/** 0 no colour, 1 sixteen colours, 2 256 colours, 3 true colour. */
export function colorLevel(): number {
  return chalk.level;
}

function painter(style: Style): ChalkInstance {
  let paint: ChalkInstance = chalk;
  if (style.fg)
    paint = style.fg.startsWith("#")
      ? paint.hex(style.fg)
      : ((paint as unknown as Record<string, ChalkInstance>)[style.fg] ?? paint);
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
