// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/** Derived views of the state. Pure. */
import { continuesPrevious } from "../render/stream";
import {
  type AppState,
  type AssistantItem,
  type ConfigOption,
  type Item,
  type PlanEntry,
  type ToolItem,
  MODE_ORDER,
} from "./types";

/**
 * A printable unit of the transcript. A streaming assistant message is cut
 * into its committed parts (printed once) and its tail (redrawn).
 */
export type Block =
  | { key: string; kind: "item"; item: Exclude<Item, AssistantItem>; gap: boolean }
  | { key: string; kind: "part"; item: AssistantItem; index: number; gap: boolean }
  | { key: string; kind: "tail"; item: AssistantItem; gap: boolean };

function blocksOf(item: Item, previous: Item | undefined): Block[] {
  if (item.type !== "assistant") {
    // Status lines that follow one another stay together.
    const tight =
      previous !== undefined &&
      (item.type === "notice" || item.type === "error") &&
      (previous.type === "notice" || previous.type === "error");
    return [{ key: item.id, kind: "item", item, gap: item.type !== "banner" && !tight }];
  }
  const blocks: Block[] = item.stream.parts.map((part, index) => ({
    key: `${item.id}:${index}`,
    kind: "part" as const,
    item,
    index,
    gap: !continuesPrevious(part),
  }));
  if (!item.settled && (item.stream.tail !== "" || item.stream.fence !== null)) {
    const insideCode = item.stream.fence?.started ?? false;
    blocks.push({ key: `${item.id}:tail`, kind: "tail", item, gap: !insideCode });
  }
  return blocks;
}

/**
 * Splits the transcript into blocks that are final (`fixed`: printed once into
 * the scrollback, an append-only list) and blocks still changing (`live`).
 * Order is kept: the first item still open holds back everything after it.
 */
export function partition(state: AppState): { fixed: Block[]; live: Block[] } {
  const fixed: Block[] = [];
  const live: Block[] = [];
  // While a session is replayed nothing prints: the banner needs the session.
  if (state.replaying) return { fixed, live };
  // Before the banner exists everything stays in the live area: what is
  // printed cannot be moved under the banner afterwards.
  let open = !state.items.some((item) => item.type === "banner");
  let previous: Item | undefined;
  for (const item of state.items) {
    const blocks = blocksOf(item, previous);
    previous = item;
    if (open) {
      live.push(...blocks);
    } else if (item.settled) {
      fixed.push(...blocks);
    } else if (item.type === "assistant") {
      for (const block of blocks) (block.kind === "part" ? fixed : live).push(block);
      open = true;
    } else {
      live.push(...blocks);
      open = true;
    }
  }
  return { fixed, live };
}

export function currentModel(state: AppState): string {
  const option =
    state.session.configOptions.find((o) => o.id === "model") ??
    state.session.configOptions.find((o) => o.category === "model");
  return option?.currentValue || state.session.status.model || "";
}

/** The engine's choice of the model that guesses the next message; absent on an older engine. */
export function suggestionsOption(state: AppState): ConfigOption | undefined {
  return state.session.configOptions.find((o) => o.id === "suggestions");
}

/** The engine's choice of how hard the model thinks; absent on a model without one. */
export function effortOption(state: AppState): ConfigOption | undefined {
  return state.session.configOptions.find((o) => o.id === "effort");
}

/** The level the model runs at; `""` where there is none to name. */
export function currentEffort(state: AppState): string {
  const value = effortOption(state)?.currentValue ?? state.session.status.effort ?? "";
  return value === "default" ? "" : value;
}

export function modeName(state: AppState, modeId: string = state.session.modeId): string {
  return state.session.modes.find((mode) => mode.id === modeId)?.name ?? modeId;
}

/** The next mode of the shift+tab cycle, limited to the modes the engine offers. */
export function nextMode(state: AppState): string | null {
  const offered = state.session.modes.map((mode) => mode.id);
  // An engine that names no modes is offered the ordinary ones: the bypass mode is only ever the engine's to offer.
  const cycle: string[] =
    offered.length === 0
      ? MODE_ORDER.filter((id) => id !== "bypass")
      : MODE_ORDER.filter((id) => offered.includes(id));
  for (const id of offered) if (!cycle.includes(id)) cycle.push(id);
  if (cycle.length < 2) return null;
  const index = cycle.indexOf(state.session.modeId);
  return cycle[(index + 1) % cycle.length]!;
}

export function contextPercent(state: AppState): number | null {
  const { used, size } = state.usage;
  if (used === null || size === null || size <= 0) return null;
  return Math.max(0, Math.min(100, Math.round((used / size) * 100)));
}

/** Tokens spent since the running turn began, when the engine reports totals. */
export function turnTokens(state: AppState): number | null {
  const total = state.usage.tokens?.total;
  if (total === undefined || state.turn.tokensAtStart === null) return null;
  const spent = total - state.turn.tokensAtStart;
  return spent > 0 ? spent : null;
}

function runningTool(tools: readonly ToolItem[]): ToolItem | null {
  for (let index = tools.length - 1; index >= 0; index -= 1) {
    const tool = tools[index]!;
    if (tool.settled) continue;
    const child = runningTool(tool.children);
    if (child) return child;
    if (tool.status === "in_progress") return tool;
  }
  return null;
}

export type Activity =
  | { kind: "thinking" }
  | { kind: "writing" }
  | { kind: "tool"; title: string; toolKind: string }
  | { kind: "permission" }
  | { kind: "cancelling" }
  | { kind: "idle" };

/** What the engine is doing right now, for the working line. */
export function activity(state: AppState): Activity {
  if (state.turn.cancelling) return { kind: "cancelling" };
  if (state.permissions.length > 0 || state.questions.length > 0) return { kind: "permission" };
  const last = state.items[state.items.length - 1];
  if (last && !last.settled) {
    if (last.type === "thinking") return { kind: "thinking" };
    if (last.type === "assistant") return { kind: "writing" };
  }
  const tools = state.items.filter((item): item is ToolItem => item.type === "tool");
  const tool = runningTool(tools);
  if (tool) return { kind: "tool", title: tool.title, toolKind: tool.kind };
  return { kind: "idle" };
}

/** The task list to pin above the working line, or null. */
export function pinnedPlan(state: AppState): PlanEntry[] | null {
  if (!state.turn.running || state.plan.entries.length === 0) return null;
  const unfinished = state.plan.entries.some((entry) => entry.status !== "completed");
  return state.plan.changed || unfinished ? state.plan.entries : null;
}

export function lastAssistantText(state: AppState): string | null {
  for (let index = state.items.length - 1; index >= 0; index -= 1) {
    const item = state.items[index]!;
    if (item.type === "assistant" && item.source.trim() !== "") return item.source;
  }
  return null;
}

/** A subagent's call: a `task`, or any call that makes calls of its own. */
export function isAgent(tool: ToolItem): boolean {
  return tool.tool === "task" || tool.children.length > 0;
}

/** The subagents at work now, in the order they were started. */
export function runningAgents(state: AppState): ToolItem[] {
  return state.items.filter(
    (item): item is ToolItem =>
      item.type === "tool" &&
      !item.settled &&
      (item.status === "pending" || item.status === "in_progress") &&
      isAgent(item),
  );
}

/** What a subagent is doing: the call of its own that runs, else the last one it made. */
export function agentStep(agent: ToolItem): ToolItem | null {
  return runningTool(agent.children) ?? agent.children[agent.children.length - 1] ?? null;
}

export function countTools(tool: ToolItem): number {
  return tool.children.reduce((sum, child) => sum + 1 + countTools(child), 0);
}
