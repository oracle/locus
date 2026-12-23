// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * Session updates: what one `session/update` notification does to the state.
 * Message chunks extend the item that is streaming, tool calls are created and
 * updated in place, and the rest (plan, modes, commands, usage) replaces what
 * the session held.
 */

import { type Json, bool, isRecord, locusMeta, num, parseTokens, str } from "../acp/types";
import { EMPTY_STREAM, feedStream } from "../render/stream";
import {
  contentText,
  parseCommands,
  parseConfigOptions,
  parsePlan,
  parseToolContent,
  severityOf,
  toolStatus,
} from "./parse";
import { append, mapTool, nextId, settleLast, settleTool } from "./transcript";
import type { AppState, AssistantItem, ThinkingItem, ToolItem } from "./types";

function applyToolFields(tool: ToolItem, update: Json, now: number): ToolItem {
  const meta = locusMeta(update);
  const status = toolStatus(update["status"]) ?? tool.status;
  const final = status === "completed" || status === "failed";
  const next: ToolItem = {
    ...tool,
    title: str(update["title"]) ?? tool.title,
    kind: str(update["kind"]) ?? tool.kind,
    status,
    content: Array.isArray(update["content"]) ? parseToolContent(update["content"]) : tool.content,
    rawInput: update["rawInput"] ?? tool.rawInput,
    tool: str(meta["tool"]) ?? tool.tool,
    summary: str(meta["summary"]) ?? tool.summary,
    agent: str(meta["agent"]) ?? tool.agent,
    durationMs: num(meta["durationMs"]) ?? tool.durationMs,
    isError: bool(meta["isError"]) ?? tool.isError,
    parentToolCallId: str(meta["parentToolCallId"]) ?? tool.parentToolCallId,
    live: final ? false : (bool(meta["live"]) ?? tool.live),
  };
  if (final) {
    next.settled = true;
    next.endedAt = tool.endedAt ?? now;
    // A finished parent closes the children it still shows as running.
    next.children = next.children.map((child) => settleTool(child, now));
  }
  return next;
}

function newTool(id: string, update: Json, now: number): ToolItem {
  const toolCallId = str(update["toolCallId"]) ?? id;
  const blank: ToolItem = {
    type: "tool",
    id,
    settled: false,
    toolCallId,
    title: toolCallId,
    kind: "other",
    status: "pending",
    content: [],
    rawInput: null,
    tool: null,
    summary: null,
    agent: null,
    durationMs: null,
    isError: false,
    parentToolCallId: null,
    children: [],
    startedAt: now,
    endedAt: null,
    interrupted: false,
    live: false,
  };
  return applyToolFields(blank, update, now);
}

function upsertTool(state: AppState, update: Json, now: number): AppState {
  const toolCallId = str(update["toolCallId"]);
  if (!toolCallId) return state;
  const changed = mapTool(state.items, toolCallId, (tool) => applyToolFields(tool, update, now));
  if (changed) return { ...state, items: changed };

  const [id, next] = nextId(state);
  const tool = newTool(id, update, now);
  if (tool.parentToolCallId) {
    const withChild = mapTool(next.items, tool.parentToolCallId, (parent) => ({
      ...parent,
      children: [...parent.children, tool],
    }));
    if (withChild) return { ...next, items: withChild };
  }
  return { ...next, items: [...settleLast(next.items, now), tool] };
}

function sameMessage(a: string | null, b: string | null): boolean {
  return a === null || b === null || a === b;
}

function applyChunk(
  state: AppState,
  update: Json,
  kind: "assistant" | "thinking" | "user",
  now: number,
): AppState {
  const text = contentText(update["content"]);
  if (text === "") return state;
  const messageId = str(update["messageId"]) ?? null;
  const last = state.items[state.items.length - 1];

  if (kind === "user") {
    if (last?.type === "user" && last.messageId !== null && last.messageId === messageId) {
      return {
        ...state,
        items: [...state.items.slice(0, -1), { ...last, text: last.text + text }],
      };
    }
    return append(state, (id) => ({ type: "user", id, settled: true, text, messageId }), now);
  }
  if (kind === "assistant") {
    if (last?.type === "assistant" && !last.settled && sameMessage(last.messageId, messageId)) {
      const item: AssistantItem = {
        ...last,
        source: last.source + text,
        stream: feedStream(last.stream, text),
      };
      return { ...state, items: [...state.items.slice(0, -1), item] };
    }
    return append(
      state,
      (id) => ({
        type: "assistant",
        id,
        settled: false,
        messageId,
        source: text,
        stream: feedStream(EMPTY_STREAM, text),
      }),
      now,
    );
  }
  if (last?.type === "thinking" && !last.settled && sameMessage(last.messageId, messageId)) {
    const item: ThinkingItem = { ...last, text: last.text + text };
    return { ...state, items: [...state.items.slice(0, -1), item] };
  }
  return append(
    state,
    (id) => ({
      type: "thinking",
      id,
      settled: false,
      messageId,
      text,
      startedAt: now,
      endedAt: null,
    }),
    now,
  );
}

export function applyUpdate(state: AppState, update: unknown, now: number): AppState {
  if (!isRecord(update)) return state;
  switch (str(update["sessionUpdate"])) {
    case "agent_message_chunk":
      return applyChunk(state, update, "assistant", now);
    case "agent_thought_chunk":
      return applyChunk(state, update, "thinking", now);
    case "user_message_chunk":
      return applyChunk(state, update, "user", now);
    case "tool_call":
    case "tool_call_update":
      return upsertTool(state, update, now);
    case "plan":
      return { ...state, plan: { entries: parsePlan(update["entries"]), changed: true } };
    case "usage_update": {
      const cost = update["cost"];
      const tokens = parseTokens(locusMeta(update)["tokens"]);
      const amount = isRecord(cost) ? num(cost["amount"]) : undefined;
      return {
        ...state,
        usage: {
          used: num(update["used"]) ?? state.usage.used,
          size: num(update["size"]) ?? state.usage.size,
          cost:
            isRecord(cost) && amount !== undefined
              ? { amount, currency: str(cost["currency"]) ?? "USD" }
              : state.usage.cost,
          tokens: tokens ?? state.usage.tokens,
        },
      };
    }
    case "current_mode_update": {
      const modeId = str(update["currentModeId"]);
      return modeId ? { ...state, session: { ...state.session, modeId } } : state;
    }
    case "config_option_update":
      return Array.isArray(update["configOptions"])
        ? {
            ...state,
            session: {
              ...state.session,
              configOptions: parseConfigOptions(update["configOptions"]),
            },
          }
        : state;
    case "available_commands_update":
      return { ...state, commands: parseCommands(update["availableCommands"]) };
    case "session_info_update": {
      const title = str(update["title"]);
      return title !== undefined ? { ...state, session: { ...state.session, title } } : state;
    }
    case "notice": {
      const title = str(update["title"]) ?? "";
      const description = str(update["description"]) ?? "";
      if (title === "" && description === "") return state;
      return append(
        state,
        (id) => ({
          type: "notice",
          id,
          settled: true,
          severity: severityOf(update["severity"]),
          title,
          description,
        }),
        now,
      );
    }
    default:
      // Unknown update kinds are skipped: the contract says so.
      return state;
  }
}
