// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * The subagents at work, under the status row: one row each, with what it is
 * doing now. The transcript keeps one row per subagent until it reports, so
 * several at once do not push the conversation off the screen.
 */

import { formatElapsed, plural } from "../render/format";
import {
  BLANK,
  type Line,
  type Segment,
  prefixLines,
  sanitize,
  truncateLine,
} from "../render/text";
import { S, glyphs } from "../render/theme";
import { agentStep, countTools, runningAgents } from "../state/selectors";
import type { AppState, ToolItem } from "../state/types";
import { RESULT_INDENT, RESULT_WIDTH, type RenderContext, resultPrefix } from "./itemParts";
import type { AgentsUi } from "./state";
import { renderToolContent, statusBullet } from "./toolItems";
import { type BodyScroll, windowRows } from "./widgets";

/** Rows the subagents take at most; past it the last row counts the rest. */
export const AGENT_ROWS = 6;
/**
 * Rows the calls of an opened subagent are owed before the list under the
 * input keeps more than the row of that subagent: a blank row, its head and
 * two calls.
 */
export const AGENT_VIEW_ROWS = 4;

const oneLine = (text: string): string => sanitize(text).replace(/\s*\n\s*/g, " ");

/** What the subagent was asked for, in the few words its call gave; the call's title otherwise. */
function agentLabel(agent: ToolItem): string {
  const input = (
    typeof agent.rawInput === "object" && agent.rawInput !== null ? agent.rawInput : {}
  ) as Record<string, unknown>;
  const said = input["description"];
  return oneLine(typeof said === "string" && said.trim() !== "" ? said.trim() : agent.title);
}

/** What is known of a subagent beside its name: its type, how long, how many calls. */
function agentFacts(agent: ToolItem, ctx: RenderContext): string[] {
  const facts: string[] = [];
  // The type is on the call, or on the calls the subagent makes.
  const type = agent.agent ?? agent.children.find((child) => child.agent)?.agent;
  if (type) facts.push(oneLine(type));
  facts.push(formatElapsed(ctx.now - agent.startedAt));
  const calls = countTools(agent);
  if (calls > 0) facts.push(plural(calls, "tool use"));
  return facts;
}

function agentRow(agent: ToolItem, ctx: RenderContext, pointed: boolean): Line {
  const row: Segment[] = [
    pointed ? { text: `${glyphs.pointer} `, style: S.accent } : { text: "  " },
    statusBullet(agent, ctx),
    { text: ` ${agentLabel(agent)}`, style: pointed ? S.accentBold : undefined },
  ];
  // What is cut first on a narrow screen comes last.
  const facts = agentFacts(agent, ctx);
  const step = agentStep(agent);
  if (step) facts.push(oneLine(step.title));
  row.push({ text: ` · ${facts.join(" · ")}`, style: S.dim });
  return truncateLine(row, ctx.width);
}

/** The subagent the pointer is on, while it is still at work. */
export function selectedAgent(app: AppState, ui: AgentsUi | null | undefined): ToolItem | null {
  if (!ui) return null;
  return runningAgents(app).find((agent) => agent.toolCallId === ui.selected) ?? null;
}

/** What the keys do while the subagents have the keyboard, for the status row. */
export function agentsHint(ui: AgentsUi): string {
  return ui.open
    ? "↑↓ to scroll · esc to go back"
    : "↑↓ to select · enter to view · esc to go back";
}

/** The rows of the subagents at work, in at most `room` rows. */
export function agentRows(
  app: AppState,
  ctx: RenderContext,
  room: number,
  ui?: AgentsUi | null,
): Line[] {
  const agents = runningAgents(app);
  const rows = Math.min(room, AGENT_ROWS);
  if (agents.length === 0 || rows <= 0) return [];
  const at = ui ? agents.findIndex((agent) => agent.toolCallId === ui.selected) : -1;
  return windowRows(
    agents.map((agent, index) => agentRow(agent, ctx, index === at)),
    Math.max(0, at),
    rows,
  ).map((row) => truncateLine(row, ctx.width));
}

/** Where the calls of an opened subagent are scrolled to. */
export interface AgentPlace {
  /** Rows back from the newest; 0 follows the newest. */
  scroll: number;
  /** The rows the calls took when it was scrolled; rows added since are under that place. */
  total?: number;
}

/** How far the calls of an opened subagent scroll: the keys read it from the frame. */
export interface AgentScroll extends BodyScroll {
  /** The rows the calls take, in sight or not. */
  total: number;
}

export interface AgentView {
  lines: Line[];
  scroll: AgentScroll;
}

/** Columns a call is set in from the head of its subagent. */
const CALL_INDENT = 2;

/** The changes of a call as they were last drawn: the view is drawn again on every frame. */
const drawn = new WeakMap<ToolItem, { look: string; rows: Line[] }>();

/** What a call wrote or changed, under its row as the transcript has it under the call. */
function changeRows(call: ToolItem, ctx: RenderContext, cwd: string): Line[] {
  const changes = call.content.filter((entry) => entry.type === "diff");
  if (changes.length === 0) return [];
  const look = JSON.stringify([ctx.width, ctx.detail, ctx.tint, ctx.background, ctx.home, cwd]);
  const kept = drawn.get(call);
  if (kept?.look === look) return kept.rows;
  const room = Math.max(10, ctx.width - CALL_INDENT - RESULT_WIDTH);
  const indent: Line = [{ text: " ".repeat(CALL_INDENT) }];
  const rows = prefixLines(
    renderToolContent(changes, call.kind, room, ctx, cwd, call.status !== "completed"),
    [...indent, ...resultPrefix()],
    [...indent, ...RESULT_INDENT],
  ).map((row) => truncateLine(row, ctx.width));
  drawn.set(call, { look, rows });
  return rows;
}

function callRows(call: ToolItem, ctx: RenderContext, cwd: string): Line[] {
  const row = truncateLine(
    [
      { text: " ".repeat(CALL_INDENT) },
      statusBullet(call, ctx),
      { text: ` ${oneLine(call.title)}` },
    ],
    ctx.width,
  );
  return [row, ...changeRows(call, ctx, cwd)];
}

const count = (text: string): Line => [{ text: `  ${text}`, style: S.dim }];
const above = (rows: number): string => `↑ ${plural(rows, "line")} above`;
const below = (rows: number): string => `↓ ${plural(rows, "line")} below`;

/**
 * The calls of one subagent, newest last, each with what it wrote or changed,
 * in at most `room` rows: what Enter on its row opens, in place of the
 * transcript's last rows. With one row it is the head alone, with two the
 * head and the newest row. Wherever it is scrolled to, a row of the calls is
 * among the rows: the counts of what is out of sight never take them all.
 */
export function agentTranscript(
  agent: ToolItem,
  ctx: RenderContext,
  room: number,
  place: AgentPlace,
  cwd: string,
): AgentView {
  if (room < 1) return { lines: [], scroll: { max: 0, page: 1, total: 0 } };
  const head: Line = truncateLine(
    [
      statusBullet(agent, ctx),
      { text: ` ${agentLabel(agent)}`, style: S.bold },
      { text: ` · ${agentFacts(agent, ctx).join(" · ")}`, style: S.dim },
    ],
    ctx.width,
  );
  const rows: Line[] = agent.children.flatMap((child) => callRows(child, ctx, cwd));
  if (rows.length === 0) rows.push(count("No call yet"));
  const total = rows.length;
  // A short screen keeps the head and the newest rows, and gives up the blank row first.
  const gap = room >= 3 ? 1 : 0;
  const space = room - 1 - gap;
  if (space < 1) return { lines: [head], scroll: { max: 0, page: 1, total } };
  const top = [...(gap ? [BLANK] : []), head];
  if (total <= space) return { lines: [...top, ...rows], scroll: { max: 0, page: 1, total } };
  // Two rows that cannot hold every row are one row and one row of counts.
  // A count above and a count below would leave no row between them.
  const single = space <= 2;
  const max = single ? total - 1 : total - space;
  // Rows added since it was scrolled do not move what is being read.
  const grown = place.scroll > 0 ? Math.max(0, total - (place.total ?? total)) : 0;
  const back = Math.max(0, Math.min(place.scroll + grown, max));
  const scroll: AgentScroll = { max, page: Math.max(1, space - 1), total };
  if (single) {
    const at = total - 1 - back;
    const row = rows[at] ?? [];
    if (space === 1) return { lines: [...top, row], scroll };
    const counts = count(
      [...(at > 0 ? [above(at)] : []), ...(at < total - 1 ? [below(total - 1 - at)] : [])].join(
        " · ",
      ),
    );
    return { lines: [...top, ...(at > 0 ? [counts, row] : [row, counts])], scroll };
  }
  const last = total - back;
  const first = last - space;
  const shown = rows.slice(first, last);
  if (first > 0) shown[0] = count(above(first + 1));
  if (last < total) shown[shown.length - 1] = count(below(total - last + 1));
  return { lines: [...top, ...shown], scroll };
}
