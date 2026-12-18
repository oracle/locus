// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * Transcript items as styled lines. Pure: the same block and context always
 * give the same lines, and no line is wider than `ctx.width`.
 */

import { plural, tildify } from "../render/format";
import { MARK_WIDTH, markLines } from "../render/mark";
import { renderPart, renderTail } from "../render/stream";
import {
  BLANK,
  type Line,
  type Segment,
  hardWrapLine,
  indentLines,
  lineWidth,
  prefixLines,
  sanitize,
  textWidth,
  truncate,
  truncateLine,
  truncateStart,
  wrapLine,
  wrapText,
} from "../render/text";
import { S, type Style, colors, glyphs } from "../render/theme";
import { type Block, currentEffort, currentModel, modeName } from "../state/selectors";
import type {
  AppState,
  ErrorItem,
  InfoItem,
  NoticeItem,
  PlanEntry,
  ThinkingItem,
  UserItem,
} from "../state/types";
import {
  EXPAND_HINT,
  RESULT_INDENT,
  RESULT_PREFIX,
  RESULT_WIDTH,
  type RenderContext,
  boxLines,
} from "./itemParts";
import { renderShell } from "./shellItems";
import { renderToolLines } from "./toolItems";

/** Cells between the mark and the text beside it. */
const MARK_GAP = 2;

/** The model, and how hard it thinks where that is set and there is room to say it. */
function modelFact(state: AppState, room: number): string {
  const model = currentModel(state);
  const effort = currentEffort(state);
  if (!model || !effort) return model;
  const both = `${model} · ${effort} effort`;
  return textWidth(both) <= room ? both : model;
}

export function renderBanner(state: AppState, ctx: RenderContext): Line[] {
  const boxWidth = Math.max(30, Math.min(ctx.width, 68));
  const inner = boxWidth - 4;
  const name: Line = [
    { text: "Locus Code", style: S.accentBold },
    { text: `  v${state.clientVersion}`, style: S.dim },
  ];
  // Beside the mark the facts have less room than under the name.
  const factRoom = Math.max(4, ctx.mark === true ? inner - MARK_WIDTH - MARK_GAP - 6 : inner - 8);
  const facts: [string, string][] = [
    ["model", modelFact(state, factRoom)],
    ["mode", modeName(state)],
    ["cwd", tildify(state.cwd, ctx.home)],
  ];
  const hint = "/help for commands · @ to mention a file · ! to run a command";
  const footer = indentLines(wrapText(hint, Math.max(10, ctx.width - 2), S.dim), 2);

  if (ctx.mark === true) {
    // The mark at the left, the text beside it, centred against its rows.
    const room = inner - MARK_WIDTH - MARK_GAP;
    const label = ([key, value]: [string, string]): Line => [
      { text: key.padEnd(6), style: S.dim },
      { text: truncateStart(value || "…", Math.max(4, room - 6)), style: S.dim },
    ];
    const text: Line[] = [name, BLANK, ...facts.map(label)];
    const mark = markLines();
    const first = Math.floor((mark.length - text.length) / 2);
    const content = mark.map((row, index): Line => [
      ...row,
      { text: " ".repeat(MARK_GAP) },
      ...(text[index - first] ?? []),
    ]);
    return [...boxLines(content, boxWidth, S.accent), ...footer];
  }

  const label = ([key, value]: [string, string]): Line => [
    { text: `  ${key.padEnd(6)}`, style: S.dim },
    { text: truncateStart(value || "…", Math.max(4, inner - 8)), style: S.dim },
  ];
  const content: Line[] = [
    [{ text: `${glyphs.bullet} `, style: S.accent }, ...name],
    BLANK,
    ...facts.map(label),
  ];
  return [...boxLines(content, boxWidth, S.accent), ...footer];
}

function renderUser(item: UserItem, ctx: RenderContext): Line[] {
  const body = wrapText(sanitize(item.text), Math.max(10, ctx.width - 2));
  return prefixLines(body, [{ text: `${glyphs.prompt} `, style: S.accentBold }], [{ text: "  " }]);
}

/** Prefixes message lines: a bullet on the first line of the message, an indent elsewhere. */
function messageLines(lines: Line[], first: boolean): Line[] {
  if (lines.length === 0) return lines;
  const indent: Line = [{ text: "  " }];
  return prefixLines(lines, first ? [{ text: `${glyphs.bullet} ` }] : indent, indent).map((ln) =>
    ln.length === 1 && ln[0]!.text.trim() === "" ? BLANK : ln,
  );
}

/** Rows of a finished thought that stay on screen; the rest is a keystroke away. */
const THOUGHT_ROWS = 3;

function renderThinking(item: ThinkingItem, ctx: RenderContext): Line[] {
  const room = Math.max(10, ctx.width - 2);
  const text = sanitize(item.text).trim();
  const body = (): Line[] => wrapText(text, room, S.dimItalic).map((ln) => [{ text: "  " }, ...ln]);
  if (item.settled) {
    const seconds = Math.max(
      0,
      Math.round(((item.endedAt ?? item.startedAt) - item.startedAt) / 1000),
    );
    // A thought shown again from a saved conversation has no duration to give.
    const head: Line = [
      {
        text:
          seconds > 0 ? `${glyphs.thinking} Thought for ${seconds}s` : `${glyphs.thinking} Thought`,
        style: S.dim,
      },
    ];
    if (text === "") return [head];
    const lines = body();
    if (ctx.detail || lines.length <= THOUGHT_ROWS) return [head, ...lines];
    // The start of the reasoning stays on screen: it says where the model was going.
    const more = lines.length - THOUGHT_ROWS;
    return [
      head,
      ...lines.slice(0, THOUGHT_ROWS),
      [{ text: `  … +${plural(more, "line")} ${EXPAND_HINT}`, style: S.dim }],
    ];
  }
  const head: Line = [{ text: `${glyphs.thinking} Thinking…`, style: S.dimItalic }];
  const lines = body();
  if (ctx.detail || lines.length <= 4) return [head, ...lines];
  return [head, ...lines.slice(-4)];
}

export function planLines(entries: readonly PlanEntry[], width: number): Line[] {
  const out: Line[] = [];
  for (const entry of entries) {
    const text = sanitize(entry.content).replace(/\s*\n\s*/g, " ");
    let marker: Segment;
    let style: Style | undefined;
    if (entry.status === "completed") {
      marker = { text: glyphs.planDone, style: S.dim };
      style = { dim: true, strike: true };
    } else if (entry.status === "in_progress") {
      marker = { text: glyphs.planActive, style: S.accent };
      style = S.bold;
    } else {
      marker = { text: glyphs.planPending };
      style = undefined;
    }
    const rows = wrapLine([{ text, style }], Math.max(10, width - 2));
    out.push(...prefixLines(rows, [marker, { text: " " }], [{ text: "  " }]));
  }
  return out;
}

const NOTICE_MARK: Record<NoticeItem["severity"], Segment> = {
  info: { text: glyphs.noticeInfo, style: S.info },
  warning: { text: glyphs.noticeWarning, style: S.warning },
  error: { text: glyphs.noticeError, style: S.error },
};

function renderNotice(item: NoticeItem, ctx: RenderContext): Line[] {
  const room = Math.max(10, ctx.width - 2);
  const title = sanitize(item.title).replace(/\s*\n\s*/g, " ");
  const titleStyle = item.severity === "error" ? S.error : undefined;
  const detail = sanitize(item.description).replace(/^\n+|\s+$/g, "");
  let rows: Line[];
  if (detail.includes("\n")) {
    // A listing (what a session produced, what runs in the background): the
    // title, then its lines as they were written.
    rows = title ? wrapLine([{ text: title, style: titleStyle }], room) : [];
    for (const ln of detail.split("\n"))
      rows.push(...(ln.trim() === "" ? [[]] : hardWrapLine([{ text: ln, style: S.dim }], room)));
  } else {
    const segments: Segment[] = [];
    if (title) segments.push({ text: title, style: titleStyle });
    if (detail) segments.push({ text: (title ? "  " : "") + detail, style: S.dim });
    rows = wrapLine(segments, room);
  }
  return prefixLines(rows, [NOTICE_MARK[item.severity], { text: " " }], [{ text: "  " }]);
}

function renderError(item: ErrorItem, ctx: RenderContext): Line[] {
  const rows = wrapText(sanitize(item.message), Math.max(10, ctx.width - 2), S.error);
  const out = prefixLines(
    rows,
    [{ text: `${glyphs.noticeError} `, style: { fg: colors.error, bold: true } }],
    [{ text: "  " }],
  );
  const detail = sanitize(item.detail).replace(/\n+$/, "");
  if (detail) {
    const lines = detail.split("\n");
    const shown = ctx.detail ? lines : lines.slice(-20);
    for (const ln of shown)
      out.push(
        ...hardWrapLine([{ text: ln, style: S.dim }], Math.max(10, ctx.width - 4)).map((row) => [
          { text: "    " },
          ...row,
        ]),
      );
  }
  return out;
}

function renderInfo(item: InfoItem, ctx: RenderContext): Line[] {
  const out: Line[] = [
    [{ text: `${glyphs.bullet} ` }, { text: sanitize(item.title), style: S.bold }],
  ];
  const room = Math.max(10, ctx.width - RESULT_WIDTH);
  const body: Line[] = [];
  const labelWidth = Math.min(
    26,
    item.rows.reduce(
      (max, [label, value]) => (value === "" ? max : Math.max(max, textWidth(label))),
      0,
    ),
  );
  for (const [label, value] of item.rows) {
    if (value === "") {
      // A row with no value is a section heading.
      if (body.length > 0) body.push(BLANK);
      body.push([{ text: sanitize(label), style: S.bold }]);
      continue;
    }
    const name = truncate(sanitize(label), labelWidth).padEnd(labelWidth);
    const valueRoom = Math.max(8, room - labelWidth - 2);
    // A path under the home directory is shown with `~`.
    const shown = value.startsWith("/") ? tildify(value, ctx.home) : value;
    const rows = wrapText(sanitize(shown), valueRoom);
    body.push(
      ...prefixLines(
        rows,
        [{ text: `${name}  `, style: S.dim }],
        [{ text: " ".repeat(labelWidth + 2) }],
      ),
    );
  }
  if (item.text) {
    if (body.length > 0) body.push(BLANK);
    body.push(...wrapText(sanitize(item.text), room));
  }
  return [...out, ...prefixLines(body, RESULT_PREFIX, RESULT_INDENT)];
}

function renderRule(label: string, ctx: RenderContext): Line[] {
  const text = ` ${sanitize(label)} `;
  const total = Math.max(textWidth(text) + 4, ctx.width);
  const left = 2;
  const right = Math.max(2, total - left - textWidth(text));
  return [
    truncateLine(
      [{ text: glyphs.rule.repeat(left) + text + glyphs.rule.repeat(right), style: S.dim }],
      ctx.width,
    ),
  ];
}

/** Lines of one block, without the blank line that separates blocks. */
export function renderBlockBody(block: Block, state: AppState, ctx: RenderContext): Line[] {
  if (block.kind === "part") {
    const part = block.item.stream.parts[block.index];
    if (!part) return [];
    return messageLines(renderPart(part, Math.max(10, ctx.width - 2)), block.index === 0);
  }
  if (block.kind === "tail") {
    return messageLines(
      renderTail(block.item.stream, Math.max(10, ctx.width - 2)),
      block.item.stream.parts.length === 0,
    );
  }
  const item = block.item;
  switch (item.type) {
    case "banner":
      return renderBanner(state, ctx);
    case "user":
      return renderUser(item, ctx);
    case "thinking":
      return renderThinking(item, ctx);
    case "tool":
      return renderToolLines(item, ctx.width, ctx, state.cwd);
    case "plan":
      return [
        [{ text: `${glyphs.bullet} ` }, { text: "Plan", style: S.bold }],
        ...prefixLines(
          planLines(item.entries, Math.max(10, ctx.width - RESULT_WIDTH)),
          RESULT_PREFIX,
          RESULT_INDENT,
        ),
      ];
    case "notice":
      return renderNotice(item, ctx);
    case "error":
      return renderError(item, ctx);
    case "shell":
      return renderShell(item, ctx);
    case "info":
      return renderInfo(item, ctx);
    case "rule":
      return renderRule(item.label, ctx);
  }
}

/** Lines of one block with its leading blank line; every line fits the width. */
export function renderBlock(block: Block, state: AppState, ctx: RenderContext): Line[] {
  let body: Line[];
  try {
    body = renderBlockBody(block, state, ctx);
  } catch {
    // Rendering must never throw: show a marker instead of taking the app down.
    body = [[{ text: "(this item could not be displayed)", style: S.dim }]];
  }
  if (body.length === 0) return [];
  const fitted = body.map((ln) => (lineWidth(ln) > ctx.width ? truncateLine(ln, ctx.width) : ln));
  return block.gap ? [BLANK, ...fitted] : fitted;
}
