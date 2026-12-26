// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * The live area as data: everything below the printed transcript (items still
 * changing, the task list, the working line, the composer or a dialog, the
 * status row, the subagents at work) rendered to styled lines, with the cursor position. Pure, so
 * the layout is tested without a terminal. No line exceeds the width and the
 * whole frame is kept shorter than the screen.
 */

import { BLANK, type Line, lineWidth, sanitize, truncate, truncateLine } from "../render/text";
import { S } from "../render/theme";
import { type Block, pinnedPlan } from "../state/selectors";
import type { AppState } from "../state/types";
import {
  AGENT_VIEW_ROWS,
  type AgentScroll,
  type AgentView,
  agentRows,
  agentTranscript,
  agentsHint,
  selectedAgent,
} from "./agentsView";
import { renderOpening } from "./banner";
import { MENU_ROWS, composerView, menuView } from "./composerView";
import { planLines, renderBlock } from "./items";
import { permissionView } from "./permissionView";
import { pickerView } from "./pickerView";
import { questionView } from "./questionView";
import { type MenuState, type UiState, focusOf, permissionUiFor, questionUiFor } from "./state";
import { statusRow, workingLine } from "./statusView";
import type { BodyScroll, Cursor, FrameContext, Widget } from "./widgets";

export interface LiveFrame {
  lines: Line[];
  cursor: Cursor | null;
  /** How far the body of the open dialog scrolls, when it is taller than the dialog. */
  scroll?: BodyScroll | undefined;
  /** How far the calls of the opened subagent scroll, while one is open. */
  agents?: AgentScroll | undefined;
}

/** Below this many rows for a dialog, the task list and the queue make way. */
const DIALOG_ROWS = 16;

interface Middle {
  plan: Line[];
  working: Line[];
  queue: Line[];
}

/** Between the transcript and the widget: the pinned task list, the working line, the queue. */
function middleRows(app: AppState, ctx: FrameContext): Middle {
  const width = ctx.width;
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
      queueRows.push([
        { text: truncate(`  queued: ${queued.shell ? "! " : ""}${text}`, width), style: S.dim },
      ]);
    }
    if (app.queue.length > 3)
      queueRows.push([{ text: `  … +${app.queue.length - 3} more queued`, style: S.dim }]);
  }
  return { plan: planRows, working: workingRows, queue: queueRows };
}

/**
 * On a short screen what has the keyboard matters more than what is above
 * it: a dialog takes all of it, the composer gives up the task list first.
 */
function fitMiddle(middle: Middle, dialog: boolean, limit: number, want: number): Line[] {
  const groups = [middle.plan, middle.queue, middle.working];
  const between = (): number => groups.reduce((sum, rows) => sum + rows.length, 0);
  if (dialog) {
    if (limit - between() - 1 < want) for (const rows of groups) rows.length = 0;
  } else {
    for (const rows of groups) {
      if (limit - between() - 1 >= want) break;
      rows.length = 0;
    }
  }
  return [...middle.plan, ...middle.working, ...middle.queue];
}

/** The widget that has the keyboard, and the rows that go under it. */
function focusedWidget(
  app: AppState,
  ui: UiState,
  ctx: FrameContext,
  menu: MenuState | null,
  menuRows: number,
  room: number,
): { widget: Widget; trailer: Line[] } {
  const focus = focusOf(app, ui);
  if (focus === "picker" && ui.picker)
    return { widget: pickerView(ui.picker, ctx, room), trailer: [] };
  if (focus === "question") {
    const request = app.questions[0]!;
    return { widget: questionView(request, questionUiFor(ui, request), ctx, room), trailer: [] };
  }
  if (focus === "permission") {
    const request = app.permissions[0]!;
    const widget = permissionView(
      request,
      permissionUiFor(ui, request),
      { index: 1, total: app.permissions.length },
      app,
      ctx,
      room,
    );
    return { widget, trailer: [] };
  }
  // The input keeps its three rows; the menu or the status row gets the rest.
  const reserve = Math.max(0, Math.min(menuRows, room - 3));
  const widget = composerView(app, ui, ctx, room - reserve);
  const left = room - widget.lines.length;
  const trailer: Line[] = [];
  if (menu) trailer.push(...menuView(menu, ctx.width, left));
  else if (left >= 1) {
    // While the subagents have the keyboard, the row says what the keys do.
    const pointing = selectedAgent(app, ui.agents) ? ui.agents : null;
    trailer.push(
      pointing
        ? [
            {
              text: `  ${truncate(agentsHint(pointing), Math.max(8, ctx.width - 2))}`,
              style: S.dim,
            },
          ]
        : statusRow(app, ui, ctx.width, ctx.now),
    );
    // The calls of an opened subagent are shown above the input. On a short
    // screen the list gives its rows up to them, down to the row of that one.
    const most = pointing?.open ? Math.max(1, left - 1 - AGENT_VIEW_ROWS) : left - 1;
    trailer.push(...agentRows(app, ctx, Math.min(most, left - 1), pointing));
  }
  return { widget, trailer };
}

/** A passing hint ("Press Ctrl+C again to exit") takes the place of a dialog's key hints. */
function showHint(widget: Widget, ui: UiState, ctx: FrameContext): void {
  if (widget.hintRow === undefined || !ui.hint || ui.hint.until <= ctx.now) return;
  if (!widget.lines[widget.hintRow]) return;
  widget.lines[widget.hintRow] = [
    { text: `  ${truncate(ui.hint.text, Math.max(8, ctx.width - 2))}`, style: S.warning },
  ];
}

/** The items still changing, kept within the `available` rows the bottom leaves free. */
function liveRows(
  live: readonly Block[],
  app: AppState,
  ctx: FrameContext,
  available: number,
  dialog: boolean,
): Line[] {
  const top: Line[] = [];
  for (const block of live) top.push(...renderBlock(block, app, ctx));
  if (top.length <= available) return top;
  // No room for a count: under the composer the newest rows still show.
  if (available < 3) return dialog || available <= 0 ? [] : top.slice(-available);
  const hidden = top.length - (available - 2);
  return [
    BLANK,
    [{ text: `… ${hidden} lines above, still running`, style: S.dim }],
    ...top.slice(-(available - 2)),
  ];
}

/**
 * The banner with its mark turning, while the engine starts and there is no
 * session to print the banner of. Left out where it would not fit whole.
 */
function openingRows(app: AppState, ctx: FrameContext, available: number): Line[] {
  if (app.phase !== "starting" || app.items.some((item) => item.type === "banner")) return [];
  const opening = renderOpening(app, ctx);
  return opening.length <= available ? opening : [];
}

/**
 * Renders everything below the printed transcript, in fewer rows than the
 * window has: a frame as tall as the window makes the terminal scroll on
 * every redraw. Whatever has the keyboard is fitted first; the task list, the
 * queue, the working line and the items still running take what is left.
 */
export function renderLive(
  app: AppState,
  ui: UiState,
  live: readonly Block[],
  ctx: FrameContext,
): LiveFrame {
  const width = ctx.width;
  const limit = Math.max(1, ctx.rows - 1);
  const dialog = focusOf(app, ui) !== "composer";
  const menu = !dialog && ui.menu && ui.menu.items.length > 0 ? ui.menu : null;
  const menuRows = menu
    ? Math.min(MENU_ROWS, menu.items.length) + (menu.items.length > MENU_ROWS ? 1 : 0)
    : 1;
  const want = dialog ? DIALOG_ROWS : 3 + menuRows;
  const middle = fitMiddle(middleRows(app, ctx), dialog, limit, want);
  let room = limit - middle.length;
  // A blank row above the widget, when the widget has all the rows it wants.
  const gap = room > want ? 1 : 0;
  room -= gap;

  const { widget, trailer } = focusedWidget(app, ui, ctx, menu, menuRows, room);
  if (dialog) showHint(widget, ui, ctx);
  const under: Line[] = [...widget.lines, ...trailer];
  let between: Line[] = [...middle, ...(gap ? [BLANK] : [])];
  // An opened subagent takes the rows of the items still running: its calls, newest last.
  const place = !dialog && ui.agents?.open ? ui.agents : null;
  const opened = place ? selectedAgent(app, place) : null;
  const callsIn = (rows: number): AgentView | null =>
    opened && place ? agentTranscript(opened, ctx, rows, place, app.cwd) : null;
  let view = callsIn(limit - between.length - under.length);
  if (view?.tight) {
    // Calls that do not fit on a short screen take the blank rows over the input too.
    between = between.filter((row) => row !== BLANK);
    view = callsIn(limit - between.length - under.length);
  }
  const free = limit - between.length - under.length;
  const top = view
    ? view.lines
    : [...openingRows(app, ctx, free), ...liveRows(live, app, ctx, free, dialog)];

  let lines = [...top, ...between, ...under].map((ln) =>
    lineWidth(ln) > width ? truncateLine(ln, width) : ln,
  );
  const widgetStart = top.length + between.length;
  let cursor = widget.cursor
    ? { x: Math.min(widget.cursor.x, width - 1), y: widgetStart + widget.cursor.y }
    : null;
  // Last resort: keep the end of the frame, where the keys act.
  if (lines.length > limit) {
    const cut = lines.length - limit;
    lines = lines.slice(cut);
    if (cursor) cursor = { x: cursor.x, y: Math.max(0, cursor.y - cut) };
  }
  return { lines, cursor, scroll: widget.scroll, agents: view?.scroll };
}
