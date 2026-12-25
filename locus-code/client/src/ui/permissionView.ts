// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * The permission dialog: what is about to run, why it is asked, and the
 * answers.
 */

import { renderMarkdown, revealMarkdown } from "../render/markdown";
import {
  BLANK,
  type Line,
  type Segment,
  hardWrapLine,
  lineText,
  reveal,
  truncate,
  truncateLine,
  wrapText,
} from "../render/text";
import { S, type Style, colors } from "../render/theme";
import type { AppState, PermissionRequest } from "../state/types";
import { boxLines } from "./itemParts";
import { type PermissionUi, takesFeedback } from "./state";
import { renderToolContent } from "./toolItems";
import {
  type BodyScroll,
  type Cursor,
  type FrameContext,
  type Widget,
  compactDialog,
  hintLine,
  optionRows,
  textField,
  windowRows,
} from "./widgets";

const WARNING: Style = { fg: colors.warning };

function dialogTitle(request: PermissionRequest): string {
  if (request.kind === "switch_mode" || request.tool === "exit_plan_mode")
    return reveal(request.title) || "Ready to code?";
  if (request.kind === "execute") return "Bash command";
  if (request.kind === "edit") {
    const diffs = request.content.filter((entry) => entry.type === "diff");
    return diffs.length > 0 && diffs.every((entry) => entry.oldText === null)
      ? "Create file"
      : "Edit file";
  }
  if (request.kind === "fetch") return "Fetch";
  if (request.kind === "delete") return "Delete file";
  if (request.kind === "move") return "Move file";
  return "Tool use";
}

/**
 * Text of a request that has no view of its own, every character and every
 * line of it: a line wider than the dialog wraps, as a command does, so that
 * nothing a person approves is out of sight behind a cut.
 */
function wholeText(text: string, room: number, lineEnds: "lf" | "crlf" = "lf"): Line[] {
  return reveal(text, lineEnds)
    .split("\n")
    .flatMap((ln) => hardWrapLine([{ text: ln, style: S.dim }], room));
}

/** The arguments of a call: as they are when they are one text, as indented JSON otherwise. */
function prettyInput(value: unknown, room: number): Line[] {
  if (value === undefined || value === null) return [];
  let text: string;
  try {
    text = typeof value === "string" ? value : JSON.stringify(value, null, 2);
  } catch {
    // eslint-disable-next-line @typescript-eslint/no-base-to-string -- a value JSON cannot hold: any text will do
    text = String(value);
  }
  return wholeText(text, room);
}

function permissionBody(
  request: PermissionRequest,
  room: number,
  ctx: FrameContext,
  cwd: string,
): Line[] {
  const texts = request.content.filter((entry) => entry.type === "text").map((entry) => entry.text);
  const diffs = request.content.filter((entry) => entry.type === "diff");
  const body: Line[] = [];
  const input = (
    typeof request.rawInput === "object" && request.rawInput !== null ? request.rawInput : {}
  ) as Record<string, unknown>;

  if (request.kind === "switch_mode" || request.tool === "exit_plan_mode") {
    body.push(...renderMarkdown(revealMarkdown(texts.join("\n\n")), room));
  } else if (request.kind === "execute") {
    const command =
      typeof input["command"] === "string" ? input["command"] : texts.join("\n") || request.title;
    for (const ln of reveal(command).split("\n"))
      body.push(
        ...hardWrapLine([{ text: ln, style: S.code }], Math.max(8, room - 2)).map((row) => [
          { text: "  " },
          ...row,
        ]),
      );
    // What the agent says the command does. It is the agent's word, not a
    // check of the command: the command above is what would run.
    const said =
      typeof input["description"] === "string" && typeof input["command"] === "string"
        ? input["description"].replace(/\s+/g, " ").trim()
        : "";
    if (said)
      body.push(
        ...wrapText(reveal(said), Math.max(8, room - 2), S.dim).map((row) => [
          { text: "  " },
          ...row,
        ]),
      );
  } else if (diffs.length > 0) {
    body.push(...renderToolContent(diffs, request.kind, room, ctx, cwd, true));
  } else if (request.kind === "fetch") {
    const url = typeof input["url"] === "string" ? input["url"] : texts.join("\n") || request.title;
    body.push(
      ...hardWrapLine([{ text: reveal(url), style: S.code }], Math.max(8, room - 2)).map((row) => [
        { text: "  " },
        ...row,
      ]),
    );
  } else {
    if (request.title) body.push(...wrapText(reveal(request.title), room, S.bold));
    // What the engine sent to show for the call; without it, the arguments.
    const sent = texts.map((text) => text.replace(/\n+$/, "")).filter((text) => text !== "");
    for (const text of sent) body.push(...wholeText(text, room, "crlf"));
    if (sent.length === 0) body.push(...prettyInput(request.rawInput, room));
  }
  return body;
}

/**
 * The whole body of a request, every row of it: the dialog shows a window of
 * these rows and counts the rest, so the count is the true one. Kept for the
 * request on screen, since a long diff is not rendered again on every frame.
 */
let bodyMemo: { request: PermissionRequest; key: string; lines: Line[] } | null = null;

function fullBody(
  request: PermissionRequest,
  room: number,
  ctx: FrameContext,
  cwd: string,
): Line[] {
  const key = [room, ctx.color, ctx.tint, ctx.background, ctx.home, cwd].join("\u0000");
  if (bodyMemo?.request === request && bodyMemo.key === key) return bodyMemo.lines;
  const lines = permissionBody(request, room, { ...ctx, detail: true }, cwd);
  bodyMemo = { request, key, lines };
  return lines;
}

/** The most rows of a body a dialog shows at once; the rest scrolls. */
const BODY_ROWS = 44;

/**
 * A window of `room` rows on a body. When the body is taller, the last row
 * says how many rows are out of sight and which keys move the window.
 */
function windowBody(
  full: Line[],
  wanted: number,
  room: number,
): { rows: Line[]; scroll?: BodyScroll } {
  if (room <= 0) return { rows: [] };
  if (full.length <= room) return { rows: full };
  if (room === 1) {
    const at = Math.max(0, Math.min(wanted, full.length - 1));
    return { rows: [full[at]!], scroll: { max: full.length - 1, page: 1 } };
  }
  const view = room - 1;
  const max = full.length - view;
  const at = Math.max(0, Math.min(wanted, max));
  const below = full.length - at - view;
  const note =
    below > 0 && at > 0
      ? `… +${below} lines, ${at} above (pgdn / pgup to scroll)`
      : below > 0
        ? `… +${below} lines (pgdn to scroll)`
        : `… ${at} lines above (pgup to scroll)`;
  return {
    rows: [...full.slice(at, at + view), [{ text: note, style: S.dim }]],
    scroll: { max, page: Math.max(1, view - 1) },
  };
}

/** The engine's reason, when it says more than the title; two rows at most. */
function reasonLines(request: PermissionRequest, room: number): Line[] {
  const reason = request.reason ? reveal(request.reason).replace(/\s+/g, " ").trim() : "";
  if (reason === "" || restatesTitle(reason)) return [];
  const rows = wrapText(reason, room, S.dim);
  if (rows.length <= 2) return rows;
  return [rows[0]!, truncateLine([...rows[1]!, { text: " …", style: S.dim }], room)];
}

/**
 * Reasons that only repeat what the dialog's title already says ("Bash
 * command" / "runs a command"). They are left out; a reason that carries
 * information (a rule, a hook's message) is shown dimmed under the body.
 */
const TITLE_RESTATEMENTS = new Set([
  "runs a command",
  "changes a file",
  "creates a file",
  "fetches from the network",
  "the plan is ready",
]);

function restatesTitle(reason: string): boolean {
  return TITLE_RESTATEMENTS.has(reason.toLowerCase().replace(/[.!]+$/, ""));
}

const TITLE: Style = { fg: colors.warning, bold: true };

/** The dialog in one row: there is no room for its box. */
function compactPermission(
  request: PermissionRequest,
  ui: PermissionUi,
  full: Line[],
  width: number,
  maxRows: number,
): Widget {
  const headline = lineText(full[0] ?? []).trim();
  const what: Line = [{ text: dialogTitle(request), style: TITLE }];
  if (headline) what.push({ text: `  ${headline}`, style: S.dim });
  const selected = request.options[ui.selected];
  const entry = selected
    ? { label: reveal(selected.name), index: ui.selected, total: request.options.length }
    : null;
  return compactDialog(
    what,
    entry,
    ui.feedback ? textField(ui.feedback, width - 2, "› ") : null,
    width,
    maxRows,
  );
}

interface PermissionLayout {
  options: Line[];
  reason: Line[];
  blank: boolean;
  ask: boolean;
  /** Rows for what is about to run; 0 when there is room for none. */
  bodyRoom: number;
}

/**
 * What of the dialog fits in `inner` rows. Given up in this order: the long
 * option texts, the blank row, the reason, all but one row of the body, the
 * question, the body, and last the options, which then scroll.
 */
function fitPermission(
  request: PermissionRequest,
  selected: number,
  labels: Segment[][],
  bodyRows: number,
  room: number,
  inner: number,
): PermissionLayout {
  let options = optionRows(labels, selected, room);
  let reason = reasonLines(request, room);
  let blank = 1;
  let ask = 1;
  let bodyWant = Math.min(bodyRows, 4);
  const need = (): number => options.length + reason.length + blank + ask + bodyWant;
  if (need() > inner) options = optionRows(labels, selected, room, 1);
  if (need() > inner) blank = 0;
  if (need() > inner) reason = [];
  if (need() > inner) bodyWant = Math.min(bodyRows, 1);
  if (need() > inner) ask = 0;
  if (need() > inner) bodyWant = 0;
  if (need() > inner) options = windowRows(options, selected, inner);
  const bodyRoom = bodyWant === 0 ? 0 : Math.min(BODY_ROWS, inner - (need() - bodyWant));
  return { options, reason, blank: blank === 1, ask: ask === 1, bodyRoom };
}

/** The keys that act now, for the row under the box. */
function permissionHints(request: PermissionRequest, ui: PermissionUi): string {
  if (ui.feedback)
    return ui.feedback.text.trim() === ""
      ? "type what to do instead, then enter · enter alone declines · esc to go back"
      : "enter to send · esc to go back";
  const selected = request.options[ui.selected];
  if (selected && takesFeedback(selected.kind))
    return "enter to say what to do instead · esc to cancel";
  if (selected?.kind.startsWith("reject"))
    return "enter to confirm · tab to add a reason · esc to cancel";
  return "enter to confirm · esc to cancel";
}

/**
 * The approval dialog, fitted into `maxRows` rows. The options always show
 * and the pointer stays in view; a body taller than its share (a long diff, a
 * plan) shows a window that PageUp and PageDown move, with the number of rows
 * out of sight. The reason, the blank row and then the body give way first.
 */
export function permissionView(
  request: PermissionRequest,
  ui: PermissionUi,
  position: { index: number; total: number },
  app: AppState,
  ctx: FrameContext,
  maxRows: number,
): Widget {
  const width = ctx.width;
  const room = Math.max(10, width - 4);
  const labels = request.options.map((option) => [{ text: reveal(option.name) }] as Segment[]);
  const full = fullBody(request, room, ctx, app.cwd);
  const field = ui.feedback ? textField(ui.feedback, room - 5, "› ") : null;

  // Two borders and the key hints; under one more row there is no box.
  const inner = maxRows - 3 - (field ? 1 : 0);
  if (inner < 1) return compactPermission(request, ui, full, width, maxRows);

  const fit = fitPermission(request, ui.selected, labels, full.length, room, inner);
  const body = windowBody(full, ui.scroll, fit.bodyRoom);
  const content: Line[] = [...body.rows, ...fit.reason];
  if (fit.blank) content.push(BLANK);
  if (fit.ask) content.push([{ text: "Do you want to proceed?", style: S.bold }]);
  content.push(...fit.options);

  let cursor: Cursor | null = null;
  if (ui.feedback && field) {
    const row: Line = [{ text: "     " }, ...field.line];
    if (ui.feedback.text === "")
      row.push({ text: truncate("say what to do instead", Math.max(4, room - 8)), style: S.dim });
    content.push(row);
    cursor = { x: 2 + 5 + field.x, y: content.length };
  }
  const title: Segment[] = [{ text: dialogTitle(request), style: TITLE }];
  if (position.total > 1)
    title.push({ text: `  ${position.index} of ${position.total}`, style: S.dim });
  const lines = boxLines(content, width, WARNING, title);
  lines.push(hintLine(permissionHints(request, ui), width));
  return { lines, cursor, hintRow: lines.length - 1, scroll: body.scroll };
}
