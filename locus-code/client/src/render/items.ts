// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * Transcript items as styled lines. Pure: the same block and context always
 * give the same lines, and no line is wider than `ctx.width`.
 */
import { modeName, currentModel, countTools, type Block } from "../state/selectors";
import type {
  AppState,
  ErrorItem,
  InfoItem,
  NoticeItem,
  PlanEntry,
  ShellItem,
  ThinkingItem,
  ToolContent,
  ToolItem,
  UserItem,
} from "../state/types";
import { colors, glyphs, S, type Background, type Style } from "../theme";
import { renderDiff } from "./diff";
import { displayPath, formatDuration, plural, tildify } from "./format";
import { markLines, MARK_WIDTH } from "./mark";
import { renderMarkdown } from "./markdown";
import { renderPart, renderTail } from "./stream";
import {
  BLANK,
  hardWrapLine,
  indentLines,
  lineWidth,
  padLine,
  prefixLines,
  sanitize,
  textWidth,
  truncate,
  truncateLine,
  truncateStart,
  wrapLine,
  wrapText,
  type Line,
  type Segment,
} from "./text";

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

const EXPAND_HINT = "(ctrl+o to expand)";
const RESULT_PREFIX: Line = [{ text: `  ${glyphs.result}  `, style: S.dim }];
const RESULT_INDENT: Line = [{ text: "     " }];
const RESULT_WIDTH = 5;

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

/** Cells between the mark and the text beside it. */
const MARK_GAP = 2;

export function renderBanner(state: AppState, ctx: RenderContext): Line[] {
  const boxWidth = Math.max(30, Math.min(ctx.width, 68));
  const inner = boxWidth - 4;
  const name: Line = [
    { text: "Locus Code", style: S.accentBold },
    { text: `  v${state.clientVersion}`, style: S.dim },
  ];
  const facts: Array<[string, string]> = [
    ["model", currentModel(state)],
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
    const content = mark.map((row, index): Line => [...row, { text: " ".repeat(MARK_GAP) }, ...(text[index - first] ?? [])]);
    return [...boxLines(content, boxWidth, S.accent), ...footer];
  }

  const label = ([key, value]: [string, string]): Line => [
    { text: `  ${key.padEnd(6)}`, style: S.dim },
    { text: truncateStart(value || "…", Math.max(4, inner - 8)), style: S.dim },
  ];
  const content: Line[] = [[{ text: `${glyphs.bullet} `, style: S.accent }, ...name], BLANK, ...facts.map(label)];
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

function renderThinking(item: ThinkingItem, ctx: RenderContext): Line[] {
  const room = Math.max(10, ctx.width - 2);
  const text = sanitize(item.text).trim();
  const body = (): Line[] => wrapText(text, room, S.dimItalic).map((ln) => [{ text: "  " }, ...ln]);
  if (item.settled) {
    const seconds = Math.max(0, Math.round(((item.endedAt ?? item.startedAt) - item.startedAt) / 1000));
    const head: Line = [{ text: `${glyphs.thinking} Thought for ${seconds}s`, style: S.dim }];
    return ctx.detail ? [head, ...body()] : [head];
  }
  const head: Line = [{ text: `${glyphs.thinking} Thinking…`, style: S.dimItalic }];
  const lines = body();
  if (ctx.detail || lines.length <= 4) return [head, ...lines];
  return [head, ...lines.slice(-4)];
}

function statusBullet(tool: ToolItem, ctx: RenderContext): Segment {
  if (tool.status === "completed") return { text: glyphs.bullet, style: S.success };
  if (tool.status === "failed") return { text: ctx.color ? glyphs.bullet : glyphs.noticeError, style: S.error };
  if (tool.interrupted || tool.settled) return { text: ctx.color ? glyphs.bullet : glyphs.bulletHollow, style: S.dim };
  if (tool.status === "in_progress") {
    // Blink while running; printed output shows the solid bullet.
    const on = ctx.frame < 0 || Math.floor(ctx.frame / 5) % 2 === 0;
    return { text: on ? glyphs.bullet : glyphs.bulletHollow, style: S.warning };
  }
  return { text: ctx.color ? glyphs.bullet : glyphs.bulletHollow, style: S.dim };
}

function titleSegments(title: string): Segment[] {
  const text = sanitize(title).replace(/\s*\n\s*/g, " ");
  const paren = text.indexOf("(");
  if (paren <= 0) return [{ text, style: S.bold }];
  return [{ text: text.slice(0, paren), style: S.bold }, { text: text.slice(paren) }];
}

/**
 * Removes the indentation every line shares: numbered file content and
 * listings arrive padded, and under a tool row the padding is only noise.
 */
export function dedent(lines: readonly string[]): string[] {
  let shared = Infinity;
  for (const ln of lines) {
    if (ln.trim() === "") continue;
    shared = Math.min(shared, ln.length - ln.trimStart().length);
    if (shared === 0) return [...lines];
  }
  if (!Number.isFinite(shared)) return [...lines];
  return lines.map((ln) => (ln.trim() === "" ? "" : ln.slice(shared)));
}

function textPreview(text: string, kind: string, room: number, ctx: RenderContext): Line[] {
  // A command's output is read as a terminal shows it; anything else is file
  // content or a listing, where a carriage return must not eat the line.
  const lines = dedent(sanitize(text, kind === "execute" ? "overwrite" : "mark").replace(/\n+$/, "").split("\n"));
  if (lines.length === 1 && lines[0] === "") return [];
  if (ctx.detail) return lines.flatMap((ln) => (ln === "" ? [BLANK] : hardWrapLine([{ text: ln, style: S.dim }], room)));
  const fromEnd = kind === "execute";
  const limit = fromEnd ? 6 : 4;
  const row = (ln: string): Line => (ln === "" ? BLANK : [{ text: truncate(ln, room), style: S.dim }]);
  if (lines.length <= limit) return lines.map(row);
  const hidden: Line = [{ text: `… +${lines.length - limit} lines ${EXPAND_HINT}`, style: S.dim }];
  return fromEnd ? [hidden, ...lines.slice(-limit).map(row)] : [...lines.slice(0, limit).map(row), hidden];
}

/** A subagent's report: prose in Markdown, cut to a few lines until expanded. */
function prosePreview(text: string, room: number, ctx: RenderContext): Line[] {
  const lines = renderMarkdown(sanitize(text).trim(), room);
  const limit = 6;
  if (ctx.detail || lines.length <= limit) return lines;
  return [...lines.slice(0, limit), [{ text: `… +${lines.length - limit} lines ${EXPAND_HINT}`, style: S.dim }]];
}

/**
 * The content of a tool call: output text and file changes. `proposed` is set
 * while a change has not been made (an approval dialog, a call that has not
 * completed), so its header does not claim it happened. `prose` marks text
 * written for a reader (a subagent's report) rather than a tool's raw output.
 */
export function renderToolContent(
  content: readonly ToolContent[],
  kind: string,
  room: number,
  ctx: RenderContext,
  cwd: string,
  proposed = false,
  prose = false,
): Line[] {
  const out: Line[] = [];
  for (const entry of content) {
    if (entry.type === "diff") {
      out.push(
        ...renderDiff(entry, room, {
          maxLines: ctx.detail ? null : entry.oldText === null ? 20 : 40,
          tint: ctx.tint,
          background: ctx.background,
          displayPath: displayPath(entry.path, cwd, ctx.home),
          proposed,
        }),
      );
    } else if (prose) {
      out.push(...prosePreview(entry.text, room, ctx));
    } else {
      out.push(...textPreview(entry.text, kind, room, ctx));
    }
  }
  return out;
}

function childLine(child: ToolItem, room: number, ctx: RenderContext): Line {
  return truncateLine([statusBullet(child, ctx), { text: " " }, ...titleSegments(child.title)], room);
}

function toolBody(tool: ToolItem, room: number, ctx: RenderContext, cwd: string): Line[] {
  const body: Line[] = [];
  const failed = tool.status === "failed";
  const running = !tool.settled && (tool.status === "pending" || tool.status === "in_progress");
  if (ctx.awaiting.has(tool.toolCallId)) return [[{ text: "Waiting for your answer…", style: S.dim }]];

  const total = countTools(tool);
  if (tool.children.length > 0) {
    if (ctx.detail) {
      for (const child of tool.children) body.push(...renderToolLines(child, room, ctx, cwd));
    } else if (running) {
      const shown = tool.children.slice(-3);
      const hidden = tool.children.length - shown.length;
      if (hidden > 0) body.push([{ text: `… +${plural(hidden, "earlier tool use")} ${EXPAND_HINT}`, style: S.dim }]);
      for (const child of shown) body.push(childLine(child, room, ctx));
    }
  }

  if (tool.summary) {
    const style = failed || tool.isError ? S.error : undefined;
    const suffix = tool.children.length > 0 && !running && !ctx.detail ? ` (${plural(total, "tool use")})` : "";
    body.push(...wrapText(sanitize(tool.summary) + suffix, room, style));
  } else if (tool.children.length > 0 && !running) {
    const duration = tool.durationMs ?? (tool.endedAt !== null ? tool.endedAt - tool.startedAt : null);
    const parts = [plural(total, "tool use")];
    if (duration !== null) parts.push(formatDuration(duration));
    body.push([{ text: `${failed ? "Failed" : tool.interrupted ? "Interrupted" : "Done"} (${parts.join(" · ")})`, style: failed ? S.error : undefined }]);
  } else if (failed && tool.content.length === 0) {
    body.push([{ text: "Failed", style: S.error }]);
  } else if (tool.interrupted) {
    body.push([{ text: "Interrupted", style: S.dim }]);
  } else if (tool.status === "in_progress" && tool.content.length === 0 && tool.children.length === 0) {
    body.push([{ text: "Running…", style: S.dim }]);
  }

  body.push(...renderToolContent(tool.content, tool.kind, room, ctx, cwd, tool.status !== "completed", tool.tool === "task"));
  return body;
}

function renderToolLines(tool: ToolItem, width: number, ctx: RenderContext, cwd: string): Line[] {
  const title: Line = [statusBullet(tool, ctx), { text: " " }, ...titleSegments(tool.title)];
  if (tool.agent && tool.parentToolCallId === null) title.push({ text: `  ${sanitize(tool.agent)}`, style: S.dim });
  const head = ctx.detail ? prefixLines(wrapLine(title, Math.max(10, width - 2)), [], [{ text: "  " }]) : [truncateLine(title, width)];
  const body = toolBody(tool, Math.max(10, width - RESULT_WIDTH), ctx, cwd);
  return [...head, ...prefixLines(body, RESULT_PREFIX, RESULT_INDENT)];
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
  const segments: Segment[] = [];
  const title = sanitize(item.title).replace(/\s*\n\s*/g, " ");
  const description = sanitize(item.description).replace(/\s*\n\s*/g, " ");
  if (title) segments.push({ text: title, style: item.severity === "error" ? S.error : undefined });
  if (description) segments.push({ text: (title ? "  " : "") + description, style: S.dim });
  const rows = wrapLine(segments, Math.max(10, ctx.width - 2));
  return prefixLines(rows, [NOTICE_MARK[item.severity], { text: " " }], [{ text: "  " }]);
}

function renderError(item: ErrorItem, ctx: RenderContext): Line[] {
  const rows = wrapText(sanitize(item.message), Math.max(10, ctx.width - 2), S.error);
  const out = prefixLines(rows, [{ text: `${glyphs.noticeError} `, style: { fg: colors.error, bold: true } }], [{ text: "  " }]);
  const detail = sanitize(item.detail).replace(/\n+$/, "");
  if (detail) {
    const lines = detail.split("\n");
    const shown = ctx.detail ? lines : lines.slice(-20);
    for (const ln of shown) out.push(...hardWrapLine([{ text: ln, style: S.dim }], Math.max(10, ctx.width - 4)).map((row) => [{ text: "    " }, ...row]));
  }
  return out;
}

/** Rows of output a `!` command shows before the earlier lines are left out. */
const SHELL_ROWS = 30;
/** Rows one line of that output may take before the rest of the line is left out. */
const SHELL_LINE_ROWS = 3;

/** One line of command output, wrapped; a very long line keeps its first rows and says what is missing. */
function shellLineRows(ln: string, room: number, maxRows: number): Line[] {
  if (ln === "") return [BLANK];
  if (!Number.isFinite(maxRows)) return hardWrapLine([{ text: ln }], room);
  // No need to wrap a hundred thousand characters to keep three rows of them.
  const rows = hardWrapLine([{ text: ln.slice(0, room * (maxRows + 1)) }], room);
  if (rows.length <= maxRows && ln.length <= room * (maxRows + 1)) return rows;
  const kept = rows.slice(0, maxRows);
  const shown = kept.reduce((count, row) => count + row.reduce((n, segment) => n + segment.text.length, 0), 0);
  if (shown >= ln.length) return kept;
  return [...kept, [{ text: `… ${(ln.length - shown).toLocaleString("en-US")} characters not shown ${EXPAND_HINT}`, style: S.dim }]];
}

function renderShell(item: ShellItem, ctx: RenderContext): Line[] {
  const room = Math.max(10, ctx.width - 2);
  const head = prefixLines(wrapText(sanitize(item.command), room), [{ text: `${glyphs.shellPrompt} `, style: { fg: colors.shell, bold: true } }], [{ text: "  " }]);
  const bodyRoom = Math.max(10, ctx.width - RESULT_WIDTH);
  const body: Line[] = [];
  if (item.running) {
    body.push([{ text: "Running…", style: S.dim }]);
  } else if (item.error) {
    body.push(...wrapText(sanitize(item.error), bodyRoom, S.error));
  } else {
    const lines = sanitize(item.output).replace(/\n+$/, "").split("\n");
    const hasOutput = !(lines.length === 1 && lines[0] === "");
    if (hasOutput) {
      // A budget of rows, not of lines: one very long line is not a screenful.
      // The end of the output is kept, where a command says how it went.
      const budget = ctx.detail ? Infinity : SHELL_ROWS;
      const perLine = ctx.detail ? Infinity : SHELL_LINE_ROWS;
      const shown: Line[][] = [];
      let used = 0;
      let first = lines.length;
      while (first > 0) {
        const rows = shellLineRows(lines[first - 1]!, bodyRoom, perLine);
        if (used + rows.length > budget && shown.length > 0) break;
        shown.unshift(rows);
        used += rows.length;
        first -= 1;
      }
      if (first > 0) body.push([{ text: `… +${first} lines ${EXPAND_HINT}`, style: S.dim }]);
      for (const rows of shown) body.push(...rows);
    }
    if (item.exitCode !== null && item.exitCode !== 0) body.push([{ text: `exit ${item.exitCode}`, style: S.error }]);
    else if (!hasOutput) body.push([{ text: "(no output)", style: S.dim }]);
  }
  return [...head, ...prefixLines(body, RESULT_PREFIX, RESULT_INDENT)];
}

function renderInfo(item: InfoItem, ctx: RenderContext): Line[] {
  const out: Line[] = [[{ text: `${glyphs.bullet} ` }, { text: sanitize(item.title), style: S.bold }]];
  const room = Math.max(10, ctx.width - RESULT_WIDTH);
  const body: Line[] = [];
  const labelWidth = Math.min(26, item.rows.reduce((max, [label, value]) => (value === "" ? max : Math.max(max, textWidth(label))), 0));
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
    body.push(...prefixLines(rows, [{ text: `${name}  `, style: S.dim }], [{ text: " ".repeat(labelWidth + 2) }]));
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
  return [truncateLine([{ text: glyphs.rule.repeat(left) + text + glyphs.rule.repeat(right), style: S.dim }], ctx.width)];
}

/** Lines of one block, without the blank line that separates blocks. */
export function renderBlockBody(block: Block, state: AppState, ctx: RenderContext): Line[] {
  if (block.kind === "part") {
    const part = block.item.stream.parts[block.index];
    if (!part) return [];
    return messageLines(renderPart(part, Math.max(10, ctx.width - 2)), block.index === 0);
  }
  if (block.kind === "tail") {
    return messageLines(renderTail(block.item.stream, Math.max(10, ctx.width - 2)), block.item.stream.parts.length === 0);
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
        ...prefixLines(planLines(item.entries, Math.max(10, ctx.width - RESULT_WIDTH)), RESULT_PREFIX, RESULT_INDENT),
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
