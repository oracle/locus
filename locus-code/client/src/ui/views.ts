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
import { layoutEditor, type EditorState } from "../input/buffer";
import { diffStats } from "../render/diff";
import { formatCost, formatElapsed, formatTokens, modelShortName } from "../render/format";
import { boxLines, planLines, renderBlock, renderToolContent, type RenderContext } from "../render/items";
import { renderMarkdown } from "../render/markdown";
import {
  BLANK,
  hardWrapLine,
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
import { focusOf, pickerMatches, PLACEHOLDERS, takesFeedback, type MenuState, type PermissionUi, type PickerState, type QuestionUi, type UiState } from "./interaction";

export interface FrameContext extends RenderContext {
  rows: number;
}

export interface Cursor {
  x: number;
  y: number;
}

export interface Widget {
  lines: Line[];
  /** Cursor position relative to the widget's first line, or null. */
  cursor: Cursor | null;
}

const MENU_ROWS = 8;
const PICKER_ROWS = 10;
const IDLE_VERBS = ["Working", "Reasoning", "Checking", "Planning"];
const WARNING: Style = { fg: colors.warning };

export function permissionUiFor(ui: UiState, request: PermissionRequest): PermissionUi {
  return ui.permission && ui.permission.id === request.id ? ui.permission : { id: request.id, selected: 0, feedback: null };
}

export function questionUiFor(ui: UiState, request: QuestionRequest): QuestionUi {
  return ui.question && ui.question.id === request.id
    ? ui.question
    : { id: request.id, index: 0, selected: 0, checked: [], other: null, otherText: "", answers: {} };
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

function editorRows(editor: EditorState, width: number, maxRows: number): { rows: string[]; cursor: Cursor } {
  const layout = layoutEditor(editor, width);
  let first = 0;
  if (layout.rows.length > maxRows) {
    first = Math.min(Math.max(0, layout.cursorRow - Math.floor(maxRows / 2)), layout.rows.length - maxRows);
  }
  const rows = layout.rows.slice(first, first + maxRows).map((row) => row.text);
  return { rows, cursor: { x: layout.cursorColumn, y: layout.cursorRow - first } };
}

export function composerView(app: AppState, ui: UiState, ctx: FrameContext): Widget {
  const width = ctx.width;
  const textRoom = Math.max(10, width - 6);
  const shell = ui.shellMode;
  const borderStyle: Style = shell ? S.shell : S.dim;
  const marker: Segment = shell ? { text: `${glyphs.shellPrompt} `, style: { fg: colors.shell, bold: true } } : { text: `${glyphs.prompt} `, style: S.accentBold };
  const maxRows = Math.max(3, Math.min(12, Math.floor(ctx.rows / 3)));
  const { rows, cursor } = editorRows(ui.editor, textRoom, maxRows);

  const content: Line[] = [];
  if (ui.editor.text === "") {
    const placeholder = app.phase === "crashed" ? "The engine has stopped: /exit to quit" : shell ? "Run a command in the workspace" : `${PLACEHOLDERS[ui.placeholder % PLACEHOLDERS.length]!} …`;
    content.push([marker, { text: truncate(placeholder, textRoom), style: S.dim }]);
  } else {
    rows.forEach((row, index) => content.push([index === 0 ? marker : { text: "  " }, { text: row }]));
  }
  const lines = boxLines(content, width, borderStyle);
  return { lines, cursor: { x: 2 + 2 + cursor.x, y: 1 + cursor.y } };
}

export function menuView(menu: MenuState, width: number): Line[] {
  const total = menu.items.length;
  const first = Math.min(Math.max(0, menu.selected - MENU_ROWS + 1), Math.max(0, total - MENU_ROWS));
  const shown = menu.items.slice(first, first + MENU_ROWS);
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
  if (total > MENU_ROWS) out.push([{ text: `    ${menu.selected + 1} of ${total}`, style: S.dim }]);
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
    else body.push(...prettyInput(request.rawInput, room, 12));
  }
  return body;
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

function optionRows(labels: Segment[][], selected: number, room: number): Line[] {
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
    if (rows.length > OPTION_ROWS) {
      const last = rows[OPTION_ROWS - 1]!;
      rows = [...rows.slice(0, OPTION_ROWS - 1), [...truncateLine(last, span - 1), { text: "…", style: S.dim }]];
    }
    out.push(...prefixLines(rows, head, [{ text: "     " }]));
  });
  return out;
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

/**
 * The approval dialog, fitted into `maxRows` rows: the options, the question
 * and the reason always show, the body (command, diff, plan) gives way.
 */
export function permissionView(request: PermissionRequest, ui: PermissionUi, position: { index: number; total: number }, app: AppState, ctx: FrameContext, maxRows: number): Widget {
  const width = ctx.width;
  const room = Math.max(10, width - 4);
  const labels = request.options.map((option) => [{ text: sanitize(option.name) }] as Segment[]);
  const options = optionRows(labels, ui.selected, room);
  const reason = reasonLines(request, room);
  // Borders, blank, question, hint; then what never gives way.
  const fixed = 5 + options.length + reason.length + (ui.feedback ? 1 : 0);
  const maxBody = Math.max(1, Math.min(ctx.detail ? 200 : 44, maxRows - fixed));
  let body = permissionBody(request, room, ctx, app.cwd);
  if (body.length > maxBody) {
    const hidden = body.length - (maxBody - 1);
    body = [...body.slice(0, maxBody - 1), [{ text: `… +${hidden} lines`, style: S.dim }]];
  }
  const content: Line[] = [...body, ...reason, BLANK, [{ text: "Do you want to proceed?", style: S.bold }], ...options];

  let cursor: Cursor | null = null;
  if (ui.feedback) {
    const field = textField(ui.feedback, room - 5, "› ");
    const row: Line = [{ text: "     " }, ...field.line];
    if (ui.feedback.text === "") row.push({ text: truncate("say what to do instead", Math.max(4, room - 8)), style: S.dim });
    content.push(row);
    cursor = { x: 2 + 5 + field.x, y: content.length };
  }
  const title: Segment[] = [{ text: dialogTitle(request), style: { fg: colors.warning, bold: true } }];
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
  lines.push([{ text: `  ${truncate(hints, Math.max(8, width - 2))}`, style: S.dim }]);
  return { lines, cursor };
}

export function questionView(request: QuestionRequest, ui: QuestionUi, ctx: FrameContext): Widget {
  const width = ctx.width;
  const room = Math.max(10, width - 4);
  const question = request.questions[ui.index] ?? request.questions[0]!;
  const total = request.questions.length;
  const content: Line[] = [];

  if (total > 1) {
    const tabs: Segment[] = [];
    request.questions.forEach((entry, index) => {
      const name = sanitize(entry.header) || `Question ${index + 1}`;
      const done = entry.question in ui.answers && index !== ui.index;
      if (index > 0) tabs.push({ text: "  " });
      tabs.push({ text: `${done ? "✓ " : ""}${name}`, style: index === ui.index ? { fg: colors.accent, bold: true, underline: true } : S.dim });
    });
    content.push(truncateLine(tabs, room), BLANK);
  }
  const head: Segment[] = [];
  if (question.header && total === 1) head.push({ text: `[${sanitize(question.header)}] `, style: S.accentBold });
  head.push({ text: sanitize(question.question), style: S.bold });
  content.push(...wrapLine(head, room), BLANK);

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
  labels.push([...otherTick, { text: ui.otherText && !ui.other ? `Other: ${ui.otherText}` : "Other…" }]);
  content.push(...optionRows(labels, ui.selected, room));

  let cursor: Cursor | null = null;
  if (ui.other) {
    const field = textField(ui.other, room - 5, "› ");
    content.push([{ text: "     " }, ...field.line]);
    cursor = { x: 2 + 5 + field.x, y: content.length };
  }
  const title: Segment[] = [{ text: total > 1 ? `Question ${ui.index + 1} of ${total}` : "Question", style: S.accentBold }];
  const lines = boxLines(content, width, S.accent, title);
  const hints = ui.other
    ? "enter to confirm · esc to go back"
    : question.multiSelect
      ? "space to toggle · enter to confirm · esc to cancel"
      : "enter to choose · esc to cancel";
  lines.push([{ text: `  ${truncate(hints, Math.max(8, width - 2))}`, style: S.dim }]);
  return { lines, cursor };
}

export function pickerView(picker: PickerState, ctx: FrameContext): Widget {
  const width = ctx.width;
  const room = Math.max(10, width - 4);
  const matches = pickerMatches(picker);
  const content: Line[] = [];
  const field = textField(picker.filter, room, "filter: ");
  content.push(field.line);
  const cursor: Cursor = { x: 2 + field.x, y: 1 };

  if (matches.length === 0) {
    content.push([{ text: picker.request.items.length === 0 ? picker.request.empty : "No match", style: S.dim }]);
  } else {
    const first = Math.min(Math.max(0, picker.selected - PICKER_ROWS + 1), Math.max(0, matches.length - PICKER_ROWS));
    const shown = matches.slice(first, first + PICKER_ROWS);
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
    if (matches.length > PICKER_ROWS) content.push([{ text: `  ${picker.selected + 1} of ${matches.length}`, style: S.dim }]);
  }
  const lines = boxLines(content, width, S.accent, [{ text: picker.request.title, style: S.accentBold }]);
  lines.push([{ text: "  enter to select · esc to close · type to filter", style: S.dim }]);
  return { lines, cursor };
}

// The frame ------------------------------------------------------------------------

export interface LiveFrame {
  lines: Line[];
  cursor: Cursor | null;
}

/** Below this many rows for a dialog, the task list and the queue make way. */
const DIALOG_ROWS = 16;

/** Renders everything below the printed transcript. */
export function renderLive(app: AppState, ui: UiState, live: readonly Block[], ctx: FrameContext): LiveFrame {
  const width = ctx.width;
  const focus = focusOf(app, ui);
  const limit = Math.max(8, ctx.rows - 1);

  // Bottom section: the pinned task list, the working line, the queue.
  const middle: Line[] = [];
  const plan = pinnedPlan(app);
  if (plan) {
    middle.push(BLANK);
    middle.push(...planLines(plan, Math.max(10, width - 2)).map((ln) => [{ text: "  " }, ...ln]));
  }
  const working = workingLine(app, ctx);
  if (working) middle.push(BLANK, truncateLine(working, width));
  if (app.queue.length > 0) {
    middle.push(BLANK);
    for (const queued of app.queue.slice(-3)) {
      const text = sanitize(queued.text).replace(/\s*\n\s*/g, " ⏎ ");
      middle.push([{ text: truncate(`  queued: ${queued.shell ? "! " : ""}${text}`, width), style: S.dim }]);
    }
    if (app.queue.length > 3) middle.push([{ text: `  … +${app.queue.length - 3} more queued`, style: S.dim }]);
  }

  // The widget that has the keyboard.
  let widget: Widget;
  const trailer: Line[] = [];
  if (focus === "picker" && ui.picker) {
    widget = pickerView(ui.picker, ctx);
  } else if (focus === "question") {
    const request = app.questions[0]!;
    widget = questionView(request, questionUiFor(ui, request), ctx);
  } else if (focus === "permission") {
    const request = app.permissions[0]!;
    const state = permissionUiFor(ui, request);
    // On a short screen the dialog matters more than the task list above it.
    if (limit - middle.length - 1 < DIALOG_ROWS) middle.length = 0;
    widget = permissionView(request, state, { index: 1, total: app.permissions.length }, app, ctx, limit - middle.length - 1);
  } else {
    widget = composerView(app, ui, ctx);
    if (ui.menu && ui.menu.items.length > 0) trailer.push(...menuView(ui.menu, width));
    else trailer.push(statusRow(app, ui, width, ctx.now));
  }
  const bottom: Line[] = [...middle, BLANK, ...widget.lines, ...trailer];

  // Items still changing, kept within the rows the bottom leaves free.
  let top: Line[] = [];
  for (const block of live) top.push(...renderBlock(block, app, ctx));
  const available = limit - bottom.length;
  if (top.length > available) {
    if (available < 3) {
      top = [];
    } else {
      const hidden = top.length - (available - 2);
      top = [BLANK, [{ text: `… ${hidden} lines above, still running`, style: S.dim }], ...top.slice(-(available - 2))];
    }
  }

  let lines = [...top, ...bottom].map((ln) => (lineWidth(ln) > width ? truncateLine(ln, width) : ln));
  const widgetStart = top.length + middle.length + 1;
  let cursor = widget.cursor ? { x: Math.min(widget.cursor.x, width - 1), y: widgetStart + widget.cursor.y } : null;
  // Last resort on a very short screen: keep the end of the frame, where the keys act.
  if (lines.length > limit) {
    const cut = lines.length - limit;
    lines = lines.slice(cut);
    if (cursor) cursor = { x: cursor.x, y: Math.max(0, cursor.y - cut) };
  }
  return { lines, cursor };
}

/** Pads every line to the width; used by tests that assert the layout. */
export function padFrame(lines: Line[], width: number): Line[] {
  return lines.map((ln) => padLine(ln, width));
}

export { diffStats };
