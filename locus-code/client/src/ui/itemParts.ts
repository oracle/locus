// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * What the renderers of transcript items share: the context a frame is drawn
 * in, the box, and the indent of a result under its call.
 */

import { type Line, type Segment, lineWidth, padLine, truncateLine } from "../render/text";
import { type Background, S, type Style, glyphs } from "../render/theme";

export interface RenderContext {
  width: number;
  /** Show tool output, diffs and thinking in full. */
  detail: boolean;
  /** False when the terminal shows no colour: glyphs carry the meaning alone. */
  color: boolean;
  /** Background tints are available (256 colours or more). */
  tint: boolean;
  background: Background;
  home: string;
  /** Animation frame counter; -1 for output that is printed once. */
  frame: number;
  now: number;
  /** Tool calls with an open permission dialog: their body is in the dialog. */
  awaiting: ReadonlySet<string>;
  /** The start-up banner shows the Locus mark: the terminal is large enough and can draw it. */
  mark?: boolean;
}

export const EXPAND_HINT = "(ctrl+o to expand)";

/** Read when a row is drawn: the mark is chosen at start-up, after this module is loaded. */
export function resultPrefix(): Line {
  return [{ text: `  ${glyphs.result}  `, style: S.dim }];
}

export const RESULT_INDENT: Line = [{ text: "     " }];

export const RESULT_WIDTH = 5;

/** Draws a rounded box around lines. The result is exactly `width` cells wide. */
export function boxLines(content: Line[], width: number, style: Style, title?: Segment[]): Line[] {
  const inner = Math.max(1, width - 4);
  const top: Line = [{ text: "╭─", style }];
  let used = 2;
  if (title && title.length > 0) {
    const label = truncateLine([{ text: " " }, ...title, { text: " " }], Math.max(0, width - 4));
    top.push(...label);
    used += lineWidth(label);
  }
  top.push({ text: "─".repeat(Math.max(0, width - used - 1)) + "╮", style });
  const out: Line[] = [top];
  for (const row of content) {
    const fitted = padLine(truncateLine(row, inner), inner);
    out.push([{ text: "│ ", style }, ...fitted, { text: " │", style }]);
  }
  out.push([{ text: "╰" + "─".repeat(Math.max(0, width - 2)) + "╯", style }]);
  return out;
}
