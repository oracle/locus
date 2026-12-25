// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * The subagents at work, under the status row: one row each, with what it is
 * doing now. The transcript keeps one row per subagent until it reports, so
 * several at once do not push the conversation off the screen.
 */

import { formatElapsed, plural } from "../render/format";
import { BLANK, type Line, type Segment, sanitize, truncateLine } from "../render/text";
import { S, glyphs } from "../render/theme";
import { agentStep, countTools, runningAgents } from "../state/selectors";
import type { AppState, ToolItem } from "../state/types";
import type { RenderContext } from "./itemParts";
import type { AgentsUi } from "./state";
import { statusBullet } from "./toolItems";
import { windowRows } from "./widgets";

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

/**
 * The calls of one subagent, newest last, in at most `room` rows: what Enter
 * on its row opens, in place of the transcript's last rows. With one row it
 * is the head alone, with two the head and the newest call. Wherever it is
 * scrolled to, a call is among the rows: the counts of what is out of sight
 * never take them all.
 */
export function agentTranscript(
  agent: ToolItem,
  ctx: RenderContext,
  room: number,
  scroll: number,
): Line[] {
  if (room < 1) return [];
  const head: Line = truncateLine(
    [
      statusBullet(agent, ctx),
      { text: ` ${agentLabel(agent)}`, style: S.bold },
      { text: ` · ${agentFacts(agent, ctx).join(" · ")}`, style: S.dim },
    ],
    ctx.width,
  );
  const calls: Line[] = agent.children.map((child) =>
    truncateLine(
      [{ text: "  " }, statusBullet(child, ctx), { text: ` ${oneLine(child.title)}` }],
      ctx.width,
    ),
  );
  if (calls.length === 0) calls.push([{ text: "  No call yet", style: S.dim }]);
  // A short screen keeps the head and the newest calls, and gives up the blank row first.
  const gap = room >= 3 ? 1 : 0;
  const space = room - 1 - gap;
  if (space < 1) return [head];
  const top = [...(gap ? [BLANK] : []), head];
  // Two rows that cannot hold every call are one call and one row of counts.
  // A count above and a count below would leave no call between them.
  if (space === 2 && calls.length > space) {
    const at = calls.length - 1 - Math.max(0, Math.min(scroll, calls.length - 1));
    const counts = [
      ...(at > 0 ? [`↑ ${at} earlier`] : []),
      ...(at < calls.length - 1 ? [`↓ ${calls.length - 1 - at} later`] : []),
    ];
    const count: Line = [{ text: `  ${counts.join(" · ")}`, style: S.dim }];
    const call = calls[at] ?? [];
    return [...top, ...(at > 0 ? [count, call] : [call, count])];
  }
  const last = calls.length - Math.max(0, Math.min(scroll, Math.max(0, calls.length - space)));
  const first = Math.max(0, last - space);
  const shown = calls.slice(first, last);
  if (first > 0 && shown.length > 1)
    shown[0] = [{ text: `  ↑ ${first + 1} earlier`, style: S.dim }];
  if (last < calls.length && shown.length > 1)
    shown[shown.length - 1] = [{ text: `  ↓ ${calls.length - last + 1} later`, style: S.dim }];
  return [...top, ...shown];
}
