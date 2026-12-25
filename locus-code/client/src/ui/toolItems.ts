// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * A tool call in the transcript: its title row, then what it did (a diff, a
 * command and its output, the calls of a subagent), cut to a preview unless
 * the detail view is on.
 */

import { renderDiff } from "../render/diff";
import { displayPath, formatDuration, plural } from "../render/format";
import { renderMarkdown } from "../render/markdown";
import {
  BLANK,
  type Line,
  type Segment,
  hardWrapLine,
  prefixLines,
  reveal,
  sanitize,
  truncate,
  truncateLine,
  wrapLine,
  wrapText,
} from "../render/text";
import { S, glyphs } from "../render/theme";
import { countTools } from "../state/selectors";
import type { ToolContent, ToolItem } from "../state/types";
import {
  EXPAND_HINT,
  RESULT_INDENT,
  RESULT_PREFIX,
  RESULT_WIDTH,
  type RenderContext,
} from "./itemParts";

function statusBullet(tool: ToolItem, ctx: RenderContext): Segment {
  if (tool.status === "completed") return { text: glyphs.bullet, style: S.success };
  if (tool.status === "failed")
    return { text: ctx.color ? glyphs.bullet : glyphs.noticeError, style: S.error };
  if (tool.interrupted || tool.settled)
    return { text: ctx.color ? glyphs.bullet : glyphs.bulletHollow, style: S.dim };
  if (tool.status === "in_progress") {
    // Blink while running; printed output shows the solid bullet.
    const on = ctx.frame < 0 || Math.floor(ctx.frame / 5) % 2 === 0;
    return { text: on ? glyphs.bullet : glyphs.bulletHollow, style: S.warning };
  }
  return { text: ctx.color ? glyphs.bullet : glyphs.bulletHollow, style: S.dim };
}

/** The title of a call, which can be its command: every character of it shows. */
function titleSegments(title: string): Segment[] {
  const text = reveal(title).replace(/\s*\n\s*/g, " ");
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
  const lines = dedent(
    sanitize(text, kind === "execute" ? "overwrite" : "mark")
      .replace(/\n+$/, "")
      .split("\n"),
  );
  if (lines.length === 1 && lines[0] === "") return [];
  if (ctx.detail)
    return lines.flatMap((ln) =>
      ln === "" ? [BLANK] : hardWrapLine([{ text: ln, style: S.dim }], room),
    );
  const fromEnd = kind === "execute";
  const limit = fromEnd ? 6 : 4;
  const row = (ln: string): Line =>
    ln === "" ? BLANK : [{ text: truncate(ln, room), style: S.dim }];
  if (lines.length <= limit) return lines.map(row);
  const hidden: Line = [{ text: `… +${lines.length - limit} lines ${EXPAND_HINT}`, style: S.dim }];
  return fromEnd
    ? [hidden, ...lines.slice(-limit).map(row)]
    : [...lines.slice(0, limit).map(row), hidden];
}

/** A subagent's report: prose in Markdown, cut to a few lines until expanded. */
function prosePreview(text: string, room: number, ctx: RenderContext): Line[] {
  const lines = renderMarkdown(sanitize(text).trim(), room);
  const limit = 6;
  if (ctx.detail || lines.length <= limit) return lines;
  return [
    ...lines.slice(0, limit),
    [{ text: `… +${lines.length - limit} lines ${EXPAND_HINT}`, style: S.dim }],
  ];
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
  return truncateLine(
    [statusBullet(child, ctx), { text: " " }, ...titleSegments(child.title)],
    room,
  );
}

/**
 * The command of a call that is titled with a description of what it does.
 * A call without a description has the command as its title already.
 */
export function describedCommand(tool: ToolItem): string | null {
  if (tool.tool !== "bash") return null;
  const input = (
    typeof tool.rawInput === "object" && tool.rawInput !== null ? tool.rawInput : {}
  ) as Record<string, unknown>;
  const said = input["description"];
  const command = input["command"];
  if (typeof said !== "string" || said.trim() === "") return null;
  if (typeof command !== "string" || command.trim() === "") return null;
  return command;
}

/** The command under its description: one row, and all of it in the detailed view. */
function commandRows(command: string, room: number, ctx: RenderContext): Line[] {
  const lines = reveal(command).replace(/\n+$/, "").split("\n");
  const prompt: Segment = { text: "$ ", style: S.dim };
  if (ctx.detail) {
    const rows = lines.flatMap((ln) =>
      hardWrapLine([{ text: ln, style: S.dim }], Math.max(8, room - 2)),
    );
    return prefixLines(rows, [prompt], [{ text: "  " }]);
  }
  const first = lines[0] ?? "";
  const more = lines.length > 1 ? ` … +${plural(lines.length - 1, "line")}` : "";
  return [truncateLine([prompt, { text: first + more, style: S.dim }], room)];
}

/** The calls a subagent made: all of them in the detail view, the last few while it runs. */
function childRows(
  tool: ToolItem,
  room: number,
  ctx: RenderContext,
  cwd: string,
  running: boolean,
): Line[] {
  const rows: Line[] = [];
  if (ctx.detail) {
    for (const child of tool.children) rows.push(...renderToolLines(child, room, ctx, cwd));
  } else if (running) {
    const shown = tool.children.slice(-3);
    const hidden = tool.children.length - shown.length;
    if (hidden > 0)
      rows.push([
        { text: `… +${plural(hidden, "earlier tool use")} ${EXPAND_HINT}`, style: S.dim },
      ]);
    for (const child of shown) rows.push(childLine(child, room, ctx));
  }
  return rows;
}

/** How the call ended, or that it is still running. */
function outcomeRows(tool: ToolItem, room: number, ctx: RenderContext, running: boolean): Line[] {
  const failed = tool.status === "failed";
  const total = countTools(tool);
  if (tool.summary) {
    const style = failed || tool.isError ? S.error : undefined;
    const suffix =
      tool.children.length > 0 && !running && !ctx.detail ? ` (${plural(total, "tool use")})` : "";
    return wrapText(sanitize(tool.summary) + suffix, room, style);
  }
  if (tool.children.length > 0 && !running) {
    const duration =
      tool.durationMs ?? (tool.endedAt !== null ? tool.endedAt - tool.startedAt : null);
    const parts = [plural(total, "tool use")];
    if (duration !== null) parts.push(formatDuration(duration));
    return [
      [
        {
          text: `${failed ? "Failed" : tool.interrupted ? "Interrupted" : "Done"} (${parts.join(" · ")})`,
          style: failed ? S.error : undefined,
        },
      ],
    ];
  }
  if (failed && tool.content.length === 0) return [[{ text: "Failed", style: S.error }]];
  if (tool.interrupted) return [[{ text: "Interrupted", style: S.dim }]];
  // What a running command has printed so far goes under this row, where its
  // result row will be: the output does not move when the command ends.
  const waiting = tool.content.length === 0 || tool.live;
  if (tool.status === "in_progress" && waiting && tool.children.length === 0)
    return [[{ text: "Running…", style: S.dim }]];
  return [];
}

function toolBody(tool: ToolItem, room: number, ctx: RenderContext, cwd: string): Line[] {
  const running = !tool.settled && (tool.status === "pending" || tool.status === "in_progress");
  if (ctx.awaiting.has(tool.toolCallId))
    return [[{ text: "Waiting for your answer…", style: S.dim }]];
  const body: Line[] = [];
  const command = describedCommand(tool);
  if (command !== null) body.push(...commandRows(command, room, ctx));
  body.push(...childRows(tool, room, ctx, cwd, running));
  body.push(...outcomeRows(tool, room, ctx, running));
  body.push(
    ...renderToolContent(
      tool.content,
      tool.kind,
      room,
      ctx,
      cwd,
      tool.status !== "completed",
      tool.tool === "task",
    ),
  );
  return body;
}

export function renderToolLines(
  tool: ToolItem,
  width: number,
  ctx: RenderContext,
  cwd: string,
): Line[] {
  const title: Line = [statusBullet(tool, ctx), { text: " " }, ...titleSegments(tool.title)];
  if (tool.agent && tool.parentToolCallId === null)
    title.push({ text: `  ${sanitize(tool.agent)}`, style: S.dim });
  const head = ctx.detail
    ? prefixLines(wrapLine(title, Math.max(10, width - 2)), [], [{ text: "  " }])
    : [truncateLine(title, width)];
  const body = toolBody(tool, Math.max(10, width - RESULT_WIDTH), ctx, cwd);
  return [...head, ...prefixLines(body, RESULT_PREFIX, RESULT_INDENT)];
}
