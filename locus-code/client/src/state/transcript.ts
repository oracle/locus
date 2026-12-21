// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * The transcript as a list of items: adding one, settling the one that was
 * streaming, and finding a tool call and its children.
 */

import { finishStream } from "../render/stream";
import type { AppState, Item, ToolItem } from "./types";

export function nextId(state: AppState): [string, AppState] {
  return [`i${state.nextId}`, { ...state, nextId: state.nextId + 1 }];
}

function settleStreamItem(item: Item, now: number): Item | null {
  if (item.settled) return item;
  if (item.type === "assistant") {
    const stream = finishStream(item.stream);
    if (stream.parts.length === 0) return null;
    return { ...item, stream, settled: true };
  }
  if (item.type === "thinking") {
    if (item.text.trim() === "") return null;
    return { ...item, endedAt: item.endedAt ?? (now > 0 ? now : item.startedAt), settled: true };
  }
  return item;
}

/** Closes the message or thought that is still streaming at the end of the list. */
export function settleLast(items: Item[], now: number): Item[] {
  const last = items[items.length - 1];
  if (!last || last.settled || (last.type !== "assistant" && last.type !== "thinking"))
    return items;
  const settled = settleStreamItem(last, now);
  return settled ? [...items.slice(0, -1), settled] : items.slice(0, -1);
}

export function settleTool(tool: ToolItem, now: number): ToolItem {
  const running = tool.status === "pending" || tool.status === "in_progress";
  const children = tool.children.map((child) => settleTool(child, now));
  if (tool.settled && !running && children.every((child, index) => child === tool.children[index]))
    return tool;
  return {
    ...tool,
    children,
    settled: true,
    interrupted: tool.interrupted || running,
    endedAt: tool.endedAt ?? (now > 0 ? now : tool.startedAt),
  };
}

/** Ends everything still open: the turn is over (or the session was replayed). */
export function settleAll(items: Item[], now: number): Item[] {
  const out: Item[] = [];
  for (const item of items) {
    if (item.type === "tool") {
      out.push(settleTool(item, now));
    } else if (item.type === "assistant" || item.type === "thinking") {
      const settled = settleStreamItem(item, now);
      if (settled) out.push(settled);
    } else {
      out.push(item);
    }
  }
  return out;
}

export function append(state: AppState, build: (id: string) => Item, now: number): AppState {
  const [id, next] = nextId(state);
  return { ...next, items: [...settleLast(next.items, now), build(id)] };
}

export function findTool(items: readonly Item[], toolCallId: string): ToolItem | null {
  for (const item of items) {
    if (item.type !== "tool") continue;
    if (item.toolCallId === toolCallId) return item;
    const nested = findTool(item.children, toolCallId);
    if (nested) return nested;
  }
  return null;
}

export function mapTool<T extends Item>(
  items: readonly T[],
  toolCallId: string,
  change: (tool: ToolItem) => ToolItem,
): T[] | null {
  for (let index = 0; index < items.length; index += 1) {
    const item = items[index]!;
    if (item.type !== "tool") continue;
    if (item.toolCallId === toolCallId) {
      const copy = items.slice();
      copy[index] = change(item) as T;
      return copy;
    }
    const children = mapTool(item.children, toolCallId, change);
    if (children) {
      const copy = items.slice();
      copy[index] = { ...item, children };
      return copy;
    }
  }
  return null;
}
