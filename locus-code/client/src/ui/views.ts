// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * The live area as data: everything below the printed transcript (items still
 * changing, the task list, the working line, the composer or a dialog, the
 * status row) rendered to styled lines, with the cursor position. Pure, so
 * the layout is tested without a terminal. No line exceeds the width and the
 * whole frame is kept shorter than the screen.
 */
import { chipSpans, layoutEditor, type ChipSpan, type EditorState } from "../input/buffer";
import { diffStats } from "../render/diff";
import { formatCost, formatElapsed, formatTokens, modelShortName } from "../render/format";
import { boxLines, planLines, renderBlock, renderToolContent, type RenderContext } from "../render/items";
import { renderMarkdown } from "../render/markdown";
import {
  BLANK,
  hardWrapLine,
  lineText,
  lineWidth,
  padLine,
  prefixLines,
  sanitize,
  textWidth,
  truncate,
  truncateLine,
  wrapLine,
  wrapText,
  type Line,
  type Segment,
} from "../render/text";
import { activity, contextPercent, currentModel, pinnedPlan, turnTokens, type Block } from "../state/selectors";
import type { AppState, PermissionRequest, QuestionRequest } from "../state/types";
import { colors, glyphs, S, SPINNER_FRAMES, type Style } from "../theme";
import {
  focusOf,
  newPermissionUi,
  newQuestionUi,
  withOpenField,
  pickerMatches,
  PLACEHOLDERS,
  takesFeedback,
  type MenuState,
  type PermissionUi,
  type PickerState,
  type QuestionUi,
  type UiState,
} from "./interaction";

export interface FrameContext extends RenderContext {
  rows: number;
}

export interface Cursor {
  x: number;
  y: number;
}

/** How far a dialog body scrolls, and how many rows one page moves it. */
export interface BodyScroll {
  max: number;
  page: number;
}

export interface Widget {
  lines: Line[];
  /** Cursor position relative to the widget's first line, or null. */
  cursor: Cursor | null;
  /** The line that names the keys; a passing hint is shown in its place. */
  hintRow?: number;
  /** Set when the body is taller than the dialog. */
  scroll?: BodyScroll;
}

const MENU_ROWS = 8;
const PICKER_ROWS = 10;
const IDLE_VERBS = ["Working", "Reasoning", "Checking", "Planning"];
const WARNING: Style = { fg: colors.warning };

export function permissionUiFor(ui: UiState, request: PermissionRequest): PermissionUi {
  return ui.permission && ui.permission.id === request.id ? ui.permission : newPermissionUi(request.id);
}

export function questionUiFor(ui: UiState, request: QuestionRequest): QuestionUi {
  return withOpenField(ui.question && ui.question.id === request.id ? ui.question : newQuestionUi(request.id), request);
}

// Status row ---------------------------------------------------------------------

const MODE_INDICATORS: Record<string, string> = {
  "accept-edits": "⏵⏵ accept edits on",
  plan: "⏸ plan mode on",
  auto: "⏵⏵⏵ auto mode on",
};

export function statusRow(app: AppState, ui: UiState, width: number, now: number): Line {
  const left: Segment[] = [{ text: "  " }];
  if (ui.hint && ui.hint.until > now) {
    left.push({ text: ui.hint.text, style: S.warning });
  } else if (app.session.modeId !== "default" && app.session.id !== null) {
    const label = MODE_INDICATORS[app.session.modeId] ?? `${app.session.modeId} mode on`;
    left.push({ text: label, style: app.session.modeId === "plan" ? S.info : S.accent }, { text: " (shift+tab to cycle)", style: S.dim });
  } else if (ui.shellMode) {
    left.push({ text: "! shell mode", style: S.shell }, { text: " (esc to leave)", style: S.dim });
  }
  const parts: string[] = [];
  const model = modelShortName(currentModel(app));
  if (model) parts.push(model);
  const percent = contextPercent(app);
  if (percent !== null) parts.push(`${percent}% context`);
  if (app.usage.cost && app.usage.cost.amount > 0) parts.push(formatCost(app.usage.cost.amount, app.usage.cost.currency));

  const leftWidth = lineWidth(left);
  // Drop right-hand parts, last first, until both sides fit.
  while (parts.length > 0 && leftWidth + 2 + textWidth(parts.join(" · ")) + 1 > width) parts.pop();
  const right = parts.join(" · ");
  if (right === "") return truncateLine(left, width);
  const gap = Math.max(2, width - leftWidth - textWidth(right) - 1);
  return truncateLine([...left, { text: " ".repeat(gap) }, { text: right, style: S.dim }], width);
}

// Working line --------------------------------------------------------------------

/** What the working line says while a tool of each kind runs. */
const TOOL_VERBS: Record<string, string> = {
  read: "Reading",
  edit: "Editing",
  delete: "Deleting",
  move: "Moving",
  search: "Searching",
  execute: "Running",
  think: "Thinking",
  fetch: "Fetching",
  switch_mode: "Planning",
};

export function workingLine(app: AppState, ctx: FrameContext): Line | null {
  const spinner: Segment = { text: SPINNER_FRAMES[Math.max(0, ctx.frame) % SPINNER_FRAMES.length]!, style: S.accent };
  if (app.phase === "starting") return [spinner, { text: " Starting the engine…", style: S.dim }];
  if (!app.turn.running) return null;
  const elapsed = app.turn.startedAt === null ? 0 : ctx.now - app.turn.startedAt;
  const current = activity(app);
  // A dialog is open: it says what is awaited, the clock does not run on the person.
  if (current.kind === "permission") return null;
  let verb: string;
  switch (current.kind) {
    case "thinking":
      verb = "Thinking";
      break;
    case "writing":
      verb = "Writing";
      break;
    case "tool":
      verb = TOOL_VERBS[current.toolKind] ?? "Working";
      break;
    case "cancelling":
      verb = "Stopping";
      break;
    default:
      verb = IDLE_VERBS[Math.floor(elapsed / 4000) % IDLE_VERBS.length]!;
  }
  const details = [formatElapsed(elapsed)];
  const tokens = turnTokens(app);
  if (tokens !== null) details.push(`${formatTokens(tokens)} tokens`);
  if (current.kind !== "cancelling") details.push("esc to interrupt");
  return [spinner, { text: ` ${verb}…` }, { text: ` (${details.join(" · ")})`, style: S.dim }];
}

// Composer -------------------------------------------------------------------------

/** One row of the editor: its text, with the chips (a paste, a picture) set apart from the words. */
function rowSegments(text: string, start: number, end: number, chips: readonly ChipSpan[]): Segment[] {
  const out: Segment[] = [];
  let at = start;
  for (const chip of chips) {
    const from = Math.max(chip.start, start);
    const to = Math.min(chip.end, end);
    if (from >= to) continue;
    if (from > at) out.push({ text: text.slice(at, from) });
    out.push({ text: text.slice(from, to), style: S.info });
    at = to;
  }
  if (at < end || out.length === 0) out.push({ text: text.slice(at, end) });
  return out;
}

function editorRows(editor: EditorState, width: number, maxRows: number): { rows: Segment[][]; cursor: Cursor } {
  const layout = layoutEditor(editor, width);
  let first = 0;
  if (layout.rows.length > maxRows) {
    first = Math.min(Math.max(0, layout.cursorRow - Math.floor(maxRows / 2)), layout.rows.length - maxRows);
  }
  const chips = chipSpans(editor);
  const rows = layout.rows.slice(first, first + maxRows).map((row) => rowSegments(editor.text, row.start, row.end, chips));
  return { rows, cursor: { x: layout.cursorColumn, y: layout.cursorRow - first } };
}

/**
 * The input box, in at most `maxRows` rows. Under three rows there is no room
 * for a box: the input shows alone, on one line.
 */
export function composerView(app: AppState, ui: UiState, ctx: FrameContext, maxRows = Number.POSITIVE_INFINITY): Widget {
  const width = ctx.width;
  const textRoom = Math.max(10, width - 6);
  const shell = ui.shellMode;
  const borderStyle: Style = shell ? S.shell : S.dim;
  const marker: Segment = shell ? { text: `${glyphs.shellPrompt} `, style: { fg: colors.shell, bold: true } } : { text: `${glyphs.prompt} `, style: S.accentBold };
  const placeholder = app.phase === "crashed" ? "The engine has stopped: /exit to quit" : shell ? "Run a command in the workspace" : `${PLACEHOLDERS[ui.placeholder % PLACEHOLDERS.length]!} …`;
  const empty: Line = [marker, { text: truncate(placeholder, textRoom), style: S.dim }];

  if (maxRows < 3) {
    const { rows, cursor } = editorRows(ui.editor, textRoom, 1);
    const line: Line = ui.editor.text === "" ? empty : [marker, ...(rows[0] ?? [])];
    return { lines: [truncateLine(line, width)], cursor: { x: 2 + cursor.x, y: 0 } };
  }
  const editorMax = Math.max(1, Math.min(12, Math.max(3, Math.floor(ctx.rows / 3)), maxRows - 2));
  const { rows, cursor } = editorRows(ui.editor, textRoom, editorMax);

  const content: Line[] = [];
  if (ui.editor.text === "") content.push(empty);
  else rows.forEach((row, index) => content.push([index === 0 ? marker : { text: "  " }, ...row]));
  const lines = boxLines(content, width, borderStyle);
  return { lines, cursor: { x: 2 + 2 + cursor.x, y: 1 + cursor.y } };
}

/** The completion menu under the composer, in at most `maxRows` rows. */
export function menuView(menu: MenuState, width: number, maxRows = MENU_ROWS + 1): Line[] {
  const total = menu.items.length;
  if (maxRows <= 0 || total === 0) return [];
  // The position counter takes a row when the list does not show in full.
  let visible = Math.min(MENU_ROWS, total, maxRows);
  if (visible < total && maxRows > 1) visible = Math.min(visible, maxRows - 1);
  const first = Math.min(Math.max(0, menu.selected - visible + 1), Math.max(0, total - visible));
  const shown = menu.items.slice(first, first + visible);
  const labelWidth = Math.min(28, Math.max(...shown.map((item) => textWidth(item.label))));
  const out: Line[] = shown.map((item, offset) => {
    const selected = first + offset === menu.selected;
    const label = truncate(item.label, Math.max(8, width - 6));
    const row: Line = [
      { text: selected ? `  ${glyphs.pointer} ` : "    ", style: S.accent },
      { text: menu.kind === "slash" ? label.padEnd(labelWidth) : label, style: selected ? S.accentBold : undefined },
    ];
    if (item.detail) row.push({ text: `  ${item.detail}`, style: S.dim });
    return truncateLine(row, width);
  });
  if (total > visible && maxRows > visible) out.push([{ text: `    ${menu.selected + 1} of ${total}`, style: S.dim }]);
  return out;
}

// Dialogs --------------------------------------------------------------------------

function dialogTitle(request: PermissionRequest): string {
  if (request.kind === "switch_mode" || request.tool === "exit_plan_mode") return sanitize(request.title) || "Ready to code?";
  if (request.kind === "execute") return "Bash command";
  if (request.kind === "edit") {
    const diffs = request.content.filter((entry) => entry.type === "diff");
    return diffs.length > 0 && diffs.every((entry) => entry.type === "diff" && entry.oldText === null) ? "Create file" : "Edit file";
  }
  if (request.kind === "fetch") return "Fetch";
  if (request.kind === "delete") return "Delete file";
  if (request.kind === "move") return "Move file";
  return "Tool use";
}

function prettyInput(value: unknown, room: number, maxLines: number): Line[] {
  if (value === undefined || value === null) return [];
  let text: string;
  try {
    text = typeof value === "string" ? value : JSON.stringify(value, null, 2);
  } catch {
    text = String(value);
  }
  const lines = sanitize(text).split("\n");
  const shown = lines.slice(0, maxLines).map((ln) => [{ text: truncate(ln, room), style: S.dim }] as Line);
  if (lines.length > maxLines) shown.push([{ text: `… +${lines.length - maxLines} lines`, style: S.dim }]);
  return shown;
}

function permissionBody(request: PermissionRequest, room: number, ctx: FrameContext, cwd: string): Line[] {
  const texts = request.content.filter((entry) => entry.type === "text").map((entry) => (entry.type === "text" ? entry.text : ""));
  const diffs = request.content.filter((entry) => entry.type === "diff");
  const body: Line[] = [];
  const input = (typeof request.rawInput === "object" && request.rawInput !== null ? request.rawInput : {}) as Record<string, unknown>;

  if (request.kind === "switch_mode" || request.tool === "exit_plan_mode") {
    body.push(...renderMarkdown(texts.join("\n\n"), room));
  } else if (request.kind === "execute") {
    const command = typeof input["command"] === "string" ? input["command"] : texts.join("\n") || request.title;
    for (const ln of sanitize(command).split("\n")) body.push(...hardWrapLine([{ text: ln, style: S.code }], Math.max(8, room - 2)).map((row) => [{ text: "  " }, ...row]));
  } else if (diffs.length > 0) {
    body.push(...renderToolContent(diffs, request.kind, room, ctx, cwd, true));
  } else if (request.kind === "fetch") {
    const url = typeof input["url"] === "string" ? input["url"] : texts.join("\n") || request.title;
    body.push(...hardWrapLine([{ text: sanitize(url), style: S.code }], Math.max(8, room - 2)).map((row) => [{ text: "  " }, ...row]));
  } else {
    if (request.title) body.push(...wrapText(sanitize(request.title), room, S.bold));
    if (texts.length > 0) body.push(...renderToolContent(request.content, request.kind, room, ctx, cwd, true));
    else body.push(...prettyInput(request.rawInput, room, ctx.detail ? Number.MAX_SAFE_INTEGER : 12));
  }
  return body;
}

/**
 * The whole body of a request, every row of it: the dialog shows a window of
 * these rows and counts the rest, so the count is the true one. Kept for the
 * request on screen, since a long diff is not rendered again on every frame.
 */
let bodyMemo: { request: PermissionRequest; key: string; lines: Line[] } | null = null;

function fullBody(request: PermissionRequest, room: number, ctx: FrameContext, cwd: string): Line[] {
  const key = [room, ctx.color, ctx.tint, ctx.background, ctx.home, cwd].join("\u0000");
  if (bodyMemo && bodyMemo.request === request && bodyMemo.key === key) return bodyMemo.lines;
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
function windowBody(full: Line[], wanted: number, room: number): { rows: Line[]; scroll?: BodyScroll } {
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
  return { rows: [...full.slice(at, at + view), [{ text: note, style: S.dim }]], scroll: { max, page: Math.max(1, view - 1) } };
}

/** The engine's reason, when it says more than the title; two rows at most. */
function reasonLines(request: PermissionRequest, room: number): Line[] {
  const reason = request.reason ? sanitize(request.reason).replace(/\s+/g, " ").trim() : "";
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

/** Rows one option may take before its label is cut. */
const OPTION_ROWS = 3;

function optionRows(labels: Segment[][], selected: number, room: number, maxRows = OPTION_ROWS): Line[] {
  const out: Line[] = [];
  labels.forEach((label, index) => {
    const active = index === selected;
    const head: Line = [
      { text: active ? `${glyphs.pointer} ` : "  ", style: S.accent },
      { text: `${index + 1}. `, style: active ? S.accentBold : S.dim },
    ];
    const styled = active ? label.map((s) => ({ text: s.text, style: s.style ?? S.accentBold })) : label;
    const span = Math.max(8, room - 5);
    let rows = wrapLine(styled, span);
    if (rows.length > maxRows) {
      const last = rows[maxRows - 1]!;
      rows = [...rows.slice(0, maxRows - 1), [...truncateLine(last, span - 1), { text: "…", style: S.dim }]];
    }
    out.push(...prefixLines(rows, head, [{ text: "     " }]));
  });
  return out;
}

/**
 * A window of `room` rows on a list of one-row entries, around the selected
 * one. A row at either end says how many entries are out of sight there.
 */
export function windowRows(rows: Line[], selected: number, room: number): Line[] {
  const total = rows.length;
  if (total <= room) return rows;
  const at = Math.max(0, Math.min(selected, total - 1));
  const more = (count: number, arrow: string): Line => [{ text: `  ${arrow} ${count} more`, style: S.dim }];
  if (room <= 1) return [rows[at]!];
  if (room === 2) return [rows[at]!, more(total - 1, "↕")];
  const inner = room - 2;
  let start = Math.max(0, Math.min(at - Math.floor(inner / 2), total - inner));
  let end = start + inner;
  // An end with one entry out of sight shows that entry instead of a count.
  if (start <= 1) {
    start = 0;
    end = room - 1;
  } else if (end >= total - 1) {
    end = total;
    start = total - (room - 1);
  }
  const out: Line[] = [];
  if (start > 0) out.push(more(start, "↑"));
  out.push(...rows.slice(start, end));
  if (end < total) out.push(more(total - end, "↓"));
  return out;
}

/** The first `keep` rows of a text; the last one ends with an ellipsis when rows were dropped. */
function cutRows(rows: Line[], keep: number, room: number): Line[] {
  if (rows.length <= keep) return rows;
  const last = rows[keep - 1]!;
  return [...rows.slice(0, keep - 1), [...truncateLine(last, Math.max(1, room - 2)), { text: " …", style: S.dim }]];
}

function textField(editor: EditorState, room: number, prompt: string): { line: Line; x: number } {
  const layout = layoutEditor(editor, 10_000);
  const promptWidth = textWidth(prompt);
  const visible = Math.max(4, room - promptWidth - 1);
  const text = editor.text.replace(/\n/g, " ");
  // Keep the cursor in view by showing the end of a long value.
  const column = layout.cursorColumn;
  let shown = text;
  let x = column;
  if (textWidth(text) > visible) {
    const start = Math.max(0, column - visible + 1);
    shown = [...text].slice(start, start + visible).join("");
    x = column - start;
  }
  return { line: [{ text: prompt, style: S.dim }, { text: shown }], x: promptWidth + x };
}

/** A text field for a secret: how much was typed, and nothing of what. */
function secretField(editor: EditorState, room: number, prompt: string): { line: Line; x: number } {
  const promptWidth = textWidth(prompt);
  const count = [...editor.text].length;
  const note = count > 0 ? `  ${count} character${count === 1 ? "" : "s"}, not shown` : "";
  const dots = Math.min(count, Math.max(1, room - promptWidth - textWidth(note) - 1));
  return { line: [{ text: prompt, style: S.dim }, { text: "•".repeat(dots) }, { text: note, style: S.dim }], x: promptWidth + dots };
}

function hintLine(text: string, width: number): Line {
  return [{ text: `  ${truncate(text, Math.max(8, width - 2))}`, style: S.dim }];
}

/**
 * A dialog in a window too short for its box: what is asked on one line (when
 * there are two), then the entry under the pointer with its position and the
 * keys, or the text field. Every key works as in the full dialog.
 */
function compactDialog(what: Line, entry: { label: string; index: number; total: number } | null, field: { line: Line; x: number } | null, width: number, maxRows: number): Widget {
  const lines: Line[] = [];
  if (maxRows >= 2) lines.push(truncateLine(what, width));
  let cursor: Cursor | null = null;
  if (field) {
    lines.push(truncateLine([{ text: "  " }, ...field.line], width));
    cursor = { x: 2 + field.x, y: lines.length - 1 };
  } else if (entry) {
    const keys = `  ${entry.index + 1} of ${entry.total} · ↑↓ enter esc`;
    const number = `${entry.index + 1}. `;
    const nameRoom = width - 2 - textWidth(number) - textWidth(keys);
    const row: Line = [
      { text: `${glyphs.pointer} `, style: S.accent },
      { text: number, style: S.accentBold },
      { text: nameRoom >= 6 ? truncate(entry.label, nameRoom) : entry.label, style: S.accentBold },
    ];
    if (nameRoom >= 6) row.push({ text: keys, style: S.dim });
    lines.push(truncateLine(row, width));
  }
  return { lines, cursor, hintRow: 0 };
}

/**
 * The approval dialog, fitted into `maxRows` rows. The options always show
 * and the pointer stays in view; a body taller than its share (a long diff, a
 * plan) shows a window that PageUp and PageDown move, with the number of rows
 * out of sight. The reason, the blank row and then the body give way first.
 */
export function permissionView(request: PermissionRequest, ui: PermissionUi, position: { index: number; total: number }, app: AppState, ctx: FrameContext, maxRows: number): Widget {
  const width = ctx.width;
  const room = Math.max(10, width - 4);
  const labels = request.options.map((option) => [{ text: sanitize(option.name) }] as Segment[]);
  const full = fullBody(request, room, ctx, app.cwd);
  const field = ui.feedback ? textField(ui.feedback, room - 5, "› ") : null;
  const titleStyle: Style = { fg: colors.warning, bold: true };

  // Two borders and the key hints; under one more row there is no box.
  const inner = maxRows - 3 - (field ? 1 : 0);
  if (inner < 1) {
    const headline = lineText(full[0] ?? []).trim();
    const what: Line = [{ text: dialogTitle(request), style: titleStyle }];
    if (headline) what.push({ text: `  ${headline}`, style: S.dim });
    const selected = request.options[ui.selected];
    const entry = selected ? { label: sanitize(selected.name), index: ui.selected, total: request.options.length } : null;
    return compactDialog(what, entry, field ? textField(ui.feedback!, width - 2, "› ") : null, width, maxRows);
  }

  let options = optionRows(labels, ui.selected, room);
  let reason = reasonLines(request, room);
  let blank = 1;
  let ask = 1;
  let bodyWant = Math.min(full.length, 4);
  const need = (): number => options.length + reason.length + blank + ask + bodyWant;
  if (need() > inner) options = optionRows(labels, ui.selected, room, 1);
  if (need() > inner) blank = 0;
  if (need() > inner) reason = [];
  if (need() > inner) bodyWant = Math.min(full.length, 1);
  if (need() > inner) ask = 0;
  if (need() > inner) bodyWant = 0;
  if (need() > inner) options = windowRows(options, ui.selected, inner);
  const bodyRoom = bodyWant === 0 ? 0 : Math.min(BODY_ROWS, inner - (need() - bodyWant));
  const body = windowBody(full, ui.scroll, bodyRoom);

  const content: Line[] = [...body.rows, ...reason];
  if (blank) content.push(BLANK);
  if (ask) content.push([{ text: "Do you want to proceed?", style: S.bold }]);
  content.push(...options);

  let cursor: Cursor | null = null;
  if (ui.feedback && field) {
    const row: Line = [{ text: "     " }, ...field.line];
    if (ui.feedback.text === "") row.push({ text: truncate("say what to do instead", Math.max(4, room - 8)), style: S.dim });
    content.push(row);
    cursor = { x: 2 + 5 + field.x, y: content.length };
  }
  const title: Segment[] = [{ text: dialogTitle(request), style: titleStyle }];
  if (position.total > 1) title.push({ text: `  ${position.index} of ${position.total}`, style: S.dim });
  const lines = boxLines(content, width, WARNING, title);

  const selected = request.options[ui.selected];
  const hints = ui.feedback
    ? ui.feedback.text.trim() === ""
      ? "type what to do instead, then enter · enter alone declines · esc to go back"
      : "enter to send · esc to go back"
    : selected && takesFeedback(selected.kind)
      ? "enter to say what to do instead · esc to cancel"
      : selected && selected.kind.startsWith("reject")
        ? "enter to confirm · tab to add a reason · esc to cancel"
        : "enter to confirm · esc to cancel";
  lines.push(hintLine(hints, width));
  return { lines, cursor, hintRow: lines.length - 1, scroll: body.scroll };
}

/**
 * The question dialog, fitted into `maxRows` rows. The question and the row
 * under the pointer always show: long option texts are cut first, then the
 * blank rows go, then the options scroll around the pointer.
 */
export function questionView(request: QuestionRequest, ui: QuestionUi, ctx: FrameContext, maxRows = Number.POSITIVE_INFINITY): Widget {
  const width = ctx.width;
  const room = Math.max(10, width - 4);
  const question = request.questions[ui.index] ?? request.questions[0]!;
  const total = request.questions.length;

  const head: Segment[] = [];
  if (question.header && total === 1) head.push({ text: `[${sanitize(question.header)}] `, style: S.accentBold });
  head.push({ text: sanitize(question.question), style: S.bold });
  const asked = wrapLine(head, room);

  const otherIndex = question.options.length;
  const labelWidth = Math.min(24, Math.max(6, ...question.options.map((option) => textWidth(option.label))));
  const labels: Segment[][] = question.options.map((option, index) => {
    const tick = question.multiSelect ? [{ text: ui.checked.includes(index) ? "[x] " : "[ ] " }] : [];
    const label = sanitize(option.label);
    const row: Segment[] = [...tick, { text: option.description ? label.padEnd(labelWidth) : label }];
    if (option.description) row.push({ text: `  ${sanitize(option.description)}`, style: S.dim });
    return row;
  });
  const otherTick = question.multiSelect ? [{ text: ui.checked.includes(otherIndex) ? "[x] " : "[ ] " }] : [];
  const fieldOnly = question.options.length === 0;
  const otherLabel = question.secret
    ? "Paste or type it. It is not shown."
    : fieldOnly
      ? "Type the answer"
      : ui.otherText && !ui.other
        ? `Other: ${ui.otherText}`
        : "Other…";
  labels.push([...otherTick, { text: otherLabel }]);

  const fieldFor = question.secret ? secretField : textField;
  const field = ui.other ? fieldFor(ui.other, room - 5, "› ") : null;
  const inner = maxRows - 3 - (field ? 1 : 0);
  if (inner < 2) {
    const entry = { label: lineText(labels[ui.selected] ?? labels[0]!), index: Math.min(ui.selected, otherIndex), total: otherIndex + 1 };
    return compactDialog(asked[0] ?? [], entry, ui.other ? fieldFor(ui.other, width - 2, "› ") : null, width, maxRows);
  }

  const tabs: Line[] = [];
  if (total > 1) {
    const names: Segment[] = [];
    request.questions.forEach((entry, index) => {
      const name = sanitize(entry.header) || `Question ${index + 1}`;
      const done = ui.answers[index] !== undefined && index !== ui.index;
      if (index > 0) names.push({ text: "  " });
      names.push({ text: `${done ? "✓ " : ""}${name}`, style: index === ui.index ? { fg: colors.accent, bold: true, underline: true } : S.dim });
    });
    tabs.push(truncateLine(names, room));
  }

  let content: Line[] | null = null;
  for (const perOption of [OPTION_ROWS, 2, 1]) {
    const options = optionRows(labels, ui.selected, room, perOption);
    if (tabs.length * 2 + asked.length + 1 + options.length > inner) continue;
    content = [...tabs, ...(tabs.length > 0 ? [BLANK] : []), ...asked, BLANK, ...options];
    break;
  }
  if (!content) {
    // No blank rows and one row per option. The tabs go before any row of the
    // question does; the options keep three rows, then scroll.
    const options = optionRows(labels, ui.selected, room, 1);
    const least = Math.min(options.length, 3);
    const tabRows = tabs.length + asked.length + least > inner ? 0 : tabs.length;
    const askedRows = Math.max(1, Math.min(asked.length, inner - tabRows - least));
    const optionRoom = Math.max(1, inner - tabRows - askedRows);
    content = [...tabs.slice(0, tabRows), ...cutRows(asked, askedRows, room), ...windowRows(options, ui.selected, optionRoom)];
  }

  let cursor: Cursor | null = null;
  if (field) {
    content.push([{ text: "     " }, ...field.line]);
    cursor = { x: 2 + 5 + field.x, y: content.length };
  }
  const title: Segment[] = [{ text: total > 1 ? `Question ${ui.index + 1} of ${total}` : "Question", style: S.accentBold }];
  const lines = boxLines(content, width, S.accent, title);
  const back = ui.index > 0 ? " · ← previous question" : "";
  const hints = ui.other
    ? `enter to confirm · esc to ${fieldOnly ? "cancel" : "go back"}`
    : question.multiSelect
      ? `space to toggle · enter to confirm · esc to cancel${back}`
      : `enter to choose · esc to cancel${back}`;
  lines.push(hintLine(hints, width));
  return { lines, cursor, hintRow: lines.length - 1 };
}

/** A picker (sessions, models, modes), fitted into `maxRows` rows. */
export function pickerView(picker: PickerState, ctx: FrameContext, maxRows = Number.POSITIVE_INFINITY): Widget {
  const width = ctx.width;
  const room = Math.max(10, width - 4);
  const matches = pickerMatches(picker);
  const nothing = picker.request.items.length === 0 ? picker.request.empty : "No match";

  // Two borders, the filter and the key hints, then at least one entry.
  const listRoom = maxRows - 4;
  if (listRoom < 1) {
    const chosen = matches[picker.selected];
    const what: Line = [{ text: picker.request.title, style: S.accentBold }];
    if (picker.filter.text !== "") what.push({ text: `  filter: ${picker.filter.text.replace(/\n/g, " ")}`, style: S.dim });
    const entry = chosen ? { label: sanitize(chosen.label), index: picker.selected, total: matches.length } : { label: nothing, index: 0, total: 1 };
    return compactDialog(what, entry, null, width, maxRows);
  }

  const content: Line[] = [];
  const field = textField(picker.filter, room, "filter: ");
  content.push(field.line);
  const cursor: Cursor = { x: 2 + field.x, y: 1 };

  if (matches.length === 0) {
    content.push([{ text: nothing, style: S.dim }]);
  } else {
    // The position counter takes a row when the list does not show in full.
    let visible = Math.min(PICKER_ROWS, matches.length, listRoom);
    if (visible < matches.length && listRoom > 1) visible = Math.min(visible, listRoom - 1);
    const first = Math.min(Math.max(0, picker.selected - visible + 1), Math.max(0, matches.length - visible));
    const shown = matches.slice(first, first + visible);
    const detailWidth = Math.min(Math.floor(room / 2), Math.max(0, ...shown.map((item) => textWidth(item.detail))));
    for (let offset = 0; offset < shown.length; offset += 1) {
      const item = shown[offset]!;
      const active = first + offset === picker.selected;
      const current = item.id === picker.request.current;
      const labelRoom = Math.max(8, room - 2 - (detailWidth > 0 ? detailWidth + 2 : 0));
      const label = truncate(sanitize(item.label) + (current ? "  (current)" : ""), labelRoom);
      const row: Line = [
        { text: active ? `${glyphs.pointer} ` : "  ", style: S.accent },
        { text: label, style: active ? S.accentBold : undefined },
      ];
      if (detailWidth > 0) {
        const detail = truncate(sanitize(item.detail), detailWidth);
        const gap = room - 2 - textWidth(label) - textWidth(detail);
        row.push({ text: " ".repeat(Math.max(2, gap)) }, { text: detail, style: S.dim });
      }
      content.push(truncateLine(row, room));
    }
    if (matches.length > visible && listRoom > visible) content.push([{ text: `  ${picker.selected + 1} of ${matches.length}`, style: S.dim }]);
  }
  const lines = boxLines(content, width, S.accent, [{ text: picker.request.title, style: S.accentBold }]);
  lines.push(hintLine("enter to select · esc to close · type to filter", width));
  return { lines, cursor, hintRow: lines.length - 1 };
}

// The frame ------------------------------------------------------------------------

export interface LiveFrame {
  lines: Line[];
  cursor: Cursor | null;
  /** How far the body of the open dialog scrolls, when it is taller than the dialog. */
  scroll?: BodyScroll;
}

/** Below this many rows for a dialog, the task list and the queue make way. */
const DIALOG_ROWS = 16;

/**
 * Renders everything below the printed transcript, in fewer rows than the
 * window has: a frame as tall as the window makes the terminal scroll on
 * every redraw. Whatever has the keyboard is fitted first; the task list, the
 * queue, the working line and the items still running take what is left.
 */
export function renderLive(app: AppState, ui: UiState, live: readonly Block[], ctx: FrameContext): LiveFrame {
  const width = ctx.width;
  const focus = focusOf(app, ui);
  const limit = Math.max(1, ctx.rows - 1);
  const dialog = focus !== "composer";
  const menu = !dialog && ui.menu && ui.menu.items.length > 0 ? ui.menu : null;

  // Between the transcript and the widget: the pinned task list, the working line, the queue.
  const planRows: Line[] = [];
  const plan = pinnedPlan(app);
  if (plan) {
    planRows.push(BLANK);
    planRows.push(...planLines(plan, Math.max(10, width - 2)).map((ln) => [{ text: "  " }, ...ln]));
  }
  const workingRows: Line[] = [];
  const working = workingLine(app, ctx);
  if (working) workingRows.push(BLANK, truncateLine(working, width));
  const queueRows: Line[] = [];
  if (app.queue.length > 0) {
    queueRows.push(BLANK);
    for (const queued of app.queue.slice(-3)) {
      const text = sanitize(queued.text).replace(/\s*\n\s*/g, " ⏎ ");
      queueRows.push([{ text: truncate(`  queued: ${queued.shell ? "! " : ""}${text}`, width), style: S.dim }]);
    }
    if (app.queue.length > 3) queueRows.push([{ text: `  … +${app.queue.length - 3} more queued`, style: S.dim }]);
  }

  // On a short screen what has the keyboard matters more than what is above
  // it: a dialog takes all of it, the composer gives up the task list first.
  const menuRows = menu ? Math.min(MENU_ROWS, menu.items.length) + (menu.items.length > MENU_ROWS ? 1 : 0) : 1;
  const want = dialog ? DIALOG_ROWS : 3 + menuRows;
  const between = (): number => planRows.length + workingRows.length + queueRows.length;
  if (dialog) {
    if (limit - between() - 1 < want) for (const rows of [planRows, queueRows, workingRows]) rows.length = 0;
  } else {
    for (const rows of [planRows, queueRows, workingRows]) {
      if (limit - between() - 1 >= want) break;
      rows.length = 0;
    }
  }
  const middle: Line[] = [...planRows, ...workingRows, ...queueRows];
  let room = limit - middle.length;
  // A blank row above the widget, when the widget has all the rows it wants.
  const gap = room > want ? 1 : 0;
  room -= gap;

  // The widget that has the keyboard.
  let widget: Widget;
  const trailer: Line[] = [];
  if (focus === "picker" && ui.picker) {
    widget = pickerView(ui.picker, ctx, room);
  } else if (focus === "question") {
    const request = app.questions[0]!;
    widget = questionView(request, questionUiFor(ui, request), ctx, room);
  } else if (focus === "permission") {
    const request = app.permissions[0]!;
    widget = permissionView(request, permissionUiFor(ui, request), { index: 1, total: app.permissions.length }, app, ctx, room);
  } else {
    // The input keeps its three rows; the menu or the status row gets the rest.
    const reserve = Math.max(0, Math.min(menuRows, room - 3));
    widget = composerView(app, ui, ctx, room - reserve);
    const left = room - widget.lines.length;
    if (menu) trailer.push(...menuView(menu, width, left));
    else if (left >= 1) trailer.push(statusRow(app, ui, width, ctx.now));
  }
  // A passing hint ("Press Ctrl+C again to exit") takes the place of a dialog's key hints.
  if (dialog && widget.hintRow !== undefined && ui.hint && ui.hint.until > ctx.now && widget.lines[widget.hintRow]) {
    widget.lines[widget.hintRow] = [{ text: `  ${truncate(ui.hint.text, Math.max(8, width - 2))}`, style: S.warning }];
  }
  const bottom: Line[] = [...middle, ...(gap ? [BLANK] : []), ...widget.lines, ...trailer];

  // Items still changing, kept within the rows the bottom leaves free.
  let top: Line[] = [];
  for (const block of live) top.push(...renderBlock(block, app, ctx));
  const available = limit - bottom.length;
  if (top.length > available) {
    if (available < 3) {
      // No room for a count: under the composer the newest rows still show.
      top = dialog || available <= 0 ? [] : top.slice(-available);
    } else {
      const hidden = top.length - (available - 2);
      top = [BLANK, [{ text: `… ${hidden} lines above, still running`, style: S.dim }], ...top.slice(-(available - 2))];
    }
  }

  let lines = [...top, ...bottom].map((ln) => (lineWidth(ln) > width ? truncateLine(ln, width) : ln));
  const widgetStart = top.length + middle.length + gap;
  let cursor = widget.cursor ? { x: Math.min(widget.cursor.x, width - 1), y: widgetStart + widget.cursor.y } : null;
  // Last resort: keep the end of the frame, where the keys act.
  if (lines.length > limit) {
    const cut = lines.length - limit;
    lines = lines.slice(cut);
    if (cursor) cursor = { x: cursor.x, y: Math.max(0, cursor.y - cut) };
  }
  return { lines, cursor, scroll: widget.scroll };
}

/** Pads every line to the width; used by tests that assert the layout. */
export function padFrame(lines: Line[], width: number): Line[] {
  return lines.map((ln) => padLine(ln, width));
}

export { diffStats };
