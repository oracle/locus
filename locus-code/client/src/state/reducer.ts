// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * The reducer: protocol events in, view model out. All protocol-to-interface
 * logic lives here, with no I/O and no clock (times arrive in the actions), so
 * it is tested without a terminal. Everything received from the engine is read
 * defensively: unknown update kinds and missing fields are tolerated.
 */
import { arr, bool, isRecord, locusMeta, num, parseStatus, parseTokens, str, type Json, type StatusObject } from "../acp/types";
import { EMPTY_STREAM, feedStream, finishStream } from "../render/stream";
import type {
  AppState,
  AssistantItem,
  CommandInfo,
  ConfigOption,
  Item,
  ModeInfo,
  PermissionRequest,
  PlanEntry,
  PromptImage,
  QuestionRequest,
  Severity,
  ThinkingItem,
  ToolContent,
  ToolItem,
  ToolStatus,
  Usage,
} from "./types";

export type Action =
  | { type: "agent_info"; name: string; version: string; engine: string; sdk: string; image?: boolean }
  | { type: "session_reset" }
  | { type: "client_closing"; now: number }
  | { type: "replay_started" }
  | { type: "session_opened"; sessionId: string; modes: unknown; configOptions: unknown; meta: unknown; resumed: boolean; now: number }
  | { type: "session_update"; update: unknown; now: number }
  | { type: "prompt_started"; text: string; now: number; echo?: boolean }
  | { type: "prompt_finished"; stopReason: string; error: string | null; now: number }
  | { type: "prompt_failed"; message: string; now: number }
  | { type: "cancel_requested" }
  | { type: "permission_requested"; request: PermissionRequest }
  | { type: "permission_resolved"; id: string; feedback?: string; now?: number }
  | { type: "question_requested"; request: QuestionRequest }
  | { type: "question_resolved"; id: string }
  | { type: "queue_push"; text: string; shell: boolean; images?: PromptImage[] }
  | { type: "queue_shift" }
  | { type: "queue_pop" }
  | { type: "mode_changed"; modeId: string }
  | { type: "config_options"; configOptions: unknown }
  | { type: "status"; status: unknown }
  | { type: "toggle_detail" }
  | { type: "add_notice"; severity: Severity; title: string; description?: string }
  | { type: "add_error"; message: string; detail?: string }
  | { type: "add_info"; title: string; rows?: Array<[string, string]>; text?: string }
  | { type: "shell_started"; key: string; command: string }
  | { type: "shell_finished"; key: string; output: string; exitCode: number | null; error: string | null }
  | { type: "engine_exited"; code: number | null; signal: string | null; stderr: string; now: number };

const EMPTY_USAGE: Usage = { used: null, size: null, cost: null, tokens: null };

export function initialState(init: { cwd: string; clientVersion: string }): AppState {
  return {
    phase: "starting",
    cwd: init.cwd,
    clientVersion: init.clientVersion,
    agent: { name: "", version: "", engine: "", sdk: "", image: null },
    session: { id: null, title: "", modes: [], modeId: "default", configOptions: [], status: {} },
    items: [],
    nextId: 1,
    turn: { running: false, startedAt: null, cancelling: false, tokensAtStart: null },
    plan: { entries: [], changed: false },
    usage: EMPTY_USAGE,
    commands: [],
    permissions: [],
    questions: [],
    queue: [],
    detail: false,
    detailHintShown: false,
    replaying: false,
    epoch: 0,
  };
}

// Parsing of protocol payloads ------------------------------------------------

const TOOL_STATUSES = new Set<string>(["pending", "in_progress", "completed", "failed"]);

function toolStatus(value: unknown): ToolStatus | undefined {
  return typeof value === "string" && TOOL_STATUSES.has(value) ? (value as ToolStatus) : undefined;
}

/** Text of a content block; non-text blocks become a short placeholder. */
export function contentText(block: unknown): string {
  if (!isRecord(block)) return "";
  const type = str(block["type"]);
  if (type === "text" || type === undefined) return str(block["text"]) ?? "";
  if (type === "resource_link") return `@${str(block["name"]) ?? str(block["uri"]) ?? "file"}`;
  if (type === "resource") {
    const resource = block["resource"];
    return isRecord(resource) ? (str(resource["text"]) ?? `[${str(resource["uri"]) ?? "resource"}]`) : "[resource]";
  }
  return `[${type}]`;
}

export function parseToolContent(value: unknown): ToolContent[] {
  const out: ToolContent[] = [];
  for (const entry of arr(value)) {
    if (!isRecord(entry)) continue;
    const type = str(entry["type"]);
    if (type === "diff") {
      const path = str(entry["path"]) ?? "";
      const newText = str(entry["newText"]) ?? "";
      const oldText = typeof entry["oldText"] === "string" ? entry["oldText"] : null;
      out.push({ type: "diff", path, oldText, newText });
    } else if (type === "content") {
      const text = contentText(entry["content"]);
      if (text !== "") out.push({ type: "text", text });
    }
    // Other entry kinds (terminal, session) are not part of the contract.
  }
  return out;
}

export function parseModes(value: unknown): { modes: ModeInfo[]; current: string | null } {
  if (!isRecord(value)) return { modes: [], current: null };
  const modes: ModeInfo[] = [];
  for (const entry of arr(value["availableModes"])) {
    if (!isRecord(entry)) continue;
    const id = str(entry["id"]);
    if (!id) continue;
    modes.push({ id, name: str(entry["name"]) ?? id, description: str(entry["description"]) ?? "" });
  }
  return { modes, current: str(value["currentModeId"]) ?? null };
}

export function parseConfigOptions(value: unknown): ConfigOption[] {
  const out: ConfigOption[] = [];
  for (const entry of arr(value)) {
    if (!isRecord(entry)) continue;
    const id = str(entry["id"]);
    if (!id || !Array.isArray(entry["options"])) continue;
    const choices: ConfigOption["choices"] = [];
    const visit = (list: unknown[]): void => {
      for (const option of list) {
        if (!isRecord(option)) continue;
        if (Array.isArray(option["options"])) {
          visit(option["options"]);
          continue;
        }
        const optionValue = str(option["value"]);
        if (optionValue === undefined) continue;
        choices.push({ value: optionValue, name: str(option["name"]) ?? optionValue, description: str(option["description"]) ?? "" });
      }
    };
    visit(entry["options"]);
    out.push({
      id,
      name: str(entry["name"]) ?? id,
      category: str(entry["category"]) ?? "",
      currentValue: str(entry["currentValue"]) ?? "",
      choices,
    });
  }
  return out;
}

function parsePlan(value: unknown): PlanEntry[] {
  const out: PlanEntry[] = [];
  for (const entry of arr(value)) {
    if (!isRecord(entry)) continue;
    const content = str(entry["content"]);
    if (content === undefined) continue;
    const status = str(entry["status"]);
    out.push({
      content,
      status: status === "in_progress" || status === "completed" ? status : "pending",
      priority: str(entry["priority"]) ?? "medium",
    });
  }
  return out;
}

function parseCommands(value: unknown): CommandInfo[] {
  const out: CommandInfo[] = [];
  for (const entry of arr(value)) {
    if (!isRecord(entry)) continue;
    const name = str(entry["name"]);
    if (!name) continue;
    const input = entry["input"];
    out.push({
      name: name.replace(/^\//, ""),
      description: str(entry["description"]) ?? "",
      hint: isRecord(input) ? (str(input["hint"]) ?? "") : "",
    });
  }
  return out;
}

function usageFromStatus(usage: Usage, status: StatusObject): Usage {
  return {
    used: status.contextUsed ?? usage.used,
    size: status.contextSize ?? usage.size,
    cost: status.costUsd !== undefined ? { amount: status.costUsd, currency: "USD" } : usage.cost,
    tokens: parseTokens(status.tokens) ?? usage.tokens,
  };
}

// Item helpers ----------------------------------------------------------------

function nextId(state: AppState): [string, AppState] {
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
function settleLast(items: Item[], now: number): Item[] {
  const last = items[items.length - 1];
  if (!last || last.settled || (last.type !== "assistant" && last.type !== "thinking")) return items;
  const settled = settleStreamItem(last, now);
  return settled ? [...items.slice(0, -1), settled] : items.slice(0, -1);
}

function settleTool(tool: ToolItem, now: number): ToolItem {
  const running = tool.status === "pending" || tool.status === "in_progress";
  const children = tool.children.map((child) => settleTool(child, now));
  if (tool.settled && !running && children.every((child, index) => child === tool.children[index])) return tool;
  return {
    ...tool,
    children,
    settled: true,
    interrupted: tool.interrupted || running,
    endedAt: tool.endedAt ?? (now > 0 ? now : tool.startedAt),
  };
}

/** Ends everything still open: the turn is over (or the session was replayed). */
function settleAll(items: Item[], now: number): Item[] {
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

function append(state: AppState, build: (id: string) => Item, now: number): AppState {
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

function mapTool<T extends Item>(items: readonly T[], toolCallId: string, change: (tool: ToolItem) => ToolItem): T[] | null {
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
      copy[index] = { ...item, children } as T;
      return copy;
    }
  }
  return null;
}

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
    rawInput: update["rawInput"] !== undefined && update["rawInput"] !== null ? update["rawInput"] : tool.rawInput,
    tool: str(meta["tool"]) ?? tool.tool,
    summary: str(meta["summary"]) ?? tool.summary,
    agent: str(meta["agent"]) ?? tool.agent,
    durationMs: num(meta["durationMs"]) ?? tool.durationMs,
    isError: bool(meta["isError"]) ?? tool.isError,
    parentToolCallId: str(meta["parentToolCallId"]) ?? tool.parentToolCallId,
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
    const withChild = mapTool(next.items, tool.parentToolCallId, (parent) => ({ ...parent, children: [...parent.children, tool] }));
    if (withChild) return { ...next, items: withChild };
  }
  return { ...next, items: [...settleLast(next.items, now), tool] };
}

function sameMessage(a: string | null, b: string | null): boolean {
  return a === null || b === null || a === b;
}

function applyChunk(state: AppState, update: Json, kind: "assistant" | "thinking" | "user", now: number): AppState {
  const text = contentText(update["content"]);
  if (text === "") return state;
  const messageId = str(update["messageId"]) ?? null;
  const last = state.items[state.items.length - 1];

  if (kind === "user") {
    if (last && last.type === "user" && last.messageId !== null && last.messageId === messageId) {
      return { ...state, items: [...state.items.slice(0, -1), { ...last, text: last.text + text }] };
    }
    return append(state, (id) => ({ type: "user", id, settled: true, text, messageId }), now);
  }
  if (kind === "assistant") {
    if (last && last.type === "assistant" && !last.settled && sameMessage(last.messageId, messageId)) {
      const item: AssistantItem = { ...last, source: last.source + text, stream: feedStream(last.stream, text) };
      return { ...state, items: [...state.items.slice(0, -1), item] };
    }
    return append(
      state,
      (id) => ({ type: "assistant", id, settled: false, messageId, source: text, stream: feedStream(EMPTY_STREAM, text) }),
      now,
    );
  }
  if (last && last.type === "thinking" && !last.settled && sameMessage(last.messageId, messageId)) {
    const item: ThinkingItem = { ...last, text: last.text + text };
    return { ...state, items: [...state.items.slice(0, -1), item] };
  }
  return append(state, (id) => ({ type: "thinking", id, settled: false, messageId, text, startedAt: now, endedAt: null }), now);
}

function severityOf(value: unknown): Severity {
  return value === "warning" || value === "error" ? value : "info";
}

function applyUpdate(state: AppState, update: unknown, now: number): AppState {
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
          cost: isRecord(cost) && amount !== undefined ? { amount, currency: str(cost["currency"]) ?? "USD" } : state.usage.cost,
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
        ? { ...state, session: { ...state.session, configOptions: parseConfigOptions(update["configOptions"]) } }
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
        (id) => ({ type: "notice", id, settled: true, severity: severityOf(update["severity"]), title, description }),
        now,
      );
    }
    default:
      // Unknown update kinds are skipped: the contract says so.
      return state;
  }
}

/** Why a turn stopped short, as title and description of a warning line. */
const STOP_NOTICES: Record<string, [string, string]> = {
  max_tokens: ["The context window is full", "/compact frees space, /clear starts a new session"],
  max_turn_requests: ["The turn ran out of budget", "its limit of iterations, time or cost was reached"],
  refusal: ["The model declined to continue", ""],
};

/** True when a tool call of the running turn was refused or left unfinished. */
function turnShowsStop(state: AppState): boolean {
  for (let index = state.items.length - 1; index >= 0; index -= 1) {
    const item = state.items[index]!;
    if (item.type === "user") return false;
    if (item.type === "tool" && (!item.settled || item.interrupted || item.status === "failed")) return true;
  }
  return false;
}

/**
 * True when an error notice of the running turn already carries `message`.
 * The engine reports a failed turn twice, as a notice and in the result of
 * the prompt; the screen says it once.
 */
function turnSaidError(state: AppState, message: string): boolean {
  const wanted = message.trim().toLowerCase();
  if (wanted === "") return false;
  for (let index = state.items.length - 1; index >= 0; index -= 1) {
    const item = state.items[index]!;
    if (item.type === "user") return false;
    if (item.type === "notice" && item.severity === "error" && `${item.title}\n${item.description}`.toLowerCase().includes(wanted)) return true;
  }
  return false;
}

function endTurn(state: AppState, now: number, extra: (id: string) => Item | null): AppState {
  let next: AppState = { ...state, items: settleAll(state.items, now) };
  if (next.plan.changed && next.plan.entries.length > 0) {
    const entries = next.plan.entries;
    const [id, withId] = nextId(next);
    next = { ...withId, items: [...withId.items, { type: "plan", id, settled: true, entries }] };
  }
  const [id, withId] = nextId(next);
  const item = extra(id);
  next = item ? { ...withId, items: [...withId.items, item] } : next;
  return {
    ...next,
    plan: { ...next.plan, changed: false },
    turn: { running: false, startedAt: null, cancelling: false, tokensAtStart: null },
    permissions: [],
    questions: [],
  };
}

export function reduce(state: AppState, action: Action): AppState {
  switch (action.type) {
    case "agent_info":
      return { ...state, agent: { name: action.name, version: action.version, engine: action.engine, sdk: action.sdk, image: action.image ?? null } };

    case "session_reset":
      return {
        ...state,
        session: { ...state.session, id: null, title: "", status: {} },
        items: [],
        turn: { running: false, startedAt: null, cancelling: false, tokensAtStart: null },
        plan: { entries: [], changed: false },
        usage: EMPTY_USAGE,
        permissions: [],
        questions: [],
        // What was queued was meant for the session that is gone.
        queue: [],
        replaying: false,
        epoch: state.epoch + 1,
      };

    case "client_closing": {
      // The client is leaving: what is still open is closed where it stands,
      // so the last screen keeps the rows of the turn that was cut, marked
      // as interrupted.
      const closed = state.turn.running ? endTurn(state, action.now, () => null) : { ...state, items: settleAll(state.items, action.now) };
      const items = closed.items.map((item): Item => (item.type === "shell" && item.running ? { ...item, running: false, settled: true, error: "Interrupted" } : item));
      return { ...closed, items, queue: [], permissions: [], questions: [] };
    }

    case "replay_started":
      return { ...state, replaying: true };

    case "session_opened": {
      const { modes, current } = parseModes(action.modes);
      const status = parseStatus(action.meta);
      const configOptions = parseConfigOptions(action.configOptions);
      let next: AppState = {
        ...state,
        phase: state.phase === "crashed" ? "crashed" : "ready",
        session: {
          id: action.sessionId,
          title: status.title ?? state.session.title,
          modes,
          modeId: current ?? status.mode ?? "default",
          configOptions,
          status,
        },
        usage: usageFromStatus(state.usage, status),
        replaying: false,
      };
      const banner: Item = { type: "banner", id: `banner${next.epoch}`, settled: true };
      if (action.resumed) {
        const replayed = settleAll(next.items, action.now);
        const [id, withId] = nextId(next);
        next = {
          ...withId,
          items: [banner, ...replayed, { type: "rule", id, settled: true, label: "resumed session" }],
          plan: { ...next.plan, changed: false },
        };
      } else {
        // What was said while the session opened follows the banner; nothing
        // of it has been printed yet (see `partition`).
        next = { ...next, items: [banner, ...next.items.filter((item) => item.type !== "banner")] };
      }
      return next;
    }

    case "session_update":
      return applyUpdate(state, action.update, action.now);

    case "prompt_started": {
      const started: AppState = {
        ...state,
        turn: { running: true, startedAt: action.now, cancelling: false, tokensAtStart: state.usage.tokens?.total ?? null },
        plan: { ...state.plan, changed: false },
      };
      if (action.echo === false) return started;
      return append(started, (id) => ({ type: "user", id, settled: true, text: action.text, messageId: null }), action.now);
    }

    case "prompt_finished":
      return endTurn(state, action.now, (id) => {
        if (action.error) return turnSaidError(state, action.error) ? null : { type: "error", id, settled: true, message: action.error, detail: "" };
        if (action.stopReason === "cancelled") {
          // A tool row that already reads "Interrupted" or "Declined" says it.
          if (turnShowsStop(state)) return null;
          return { type: "notice", id, settled: true, severity: "info", title: "Interrupted", description: "" };
        }
        const notice = STOP_NOTICES[action.stopReason];
        return notice ? { type: "notice", id, settled: true, severity: "warning", title: notice[0], description: notice[1] } : null;
      });

    case "prompt_failed":
      return endTurn(state, action.now, (id) => ({ type: "error", id, settled: true, message: action.message, detail: "" }));

    case "cancel_requested":
      return state.turn.running ? { ...state, turn: { ...state.turn, cancelling: true } } : state;

    case "permission_requested":
      return { ...state, permissions: [...state.permissions, action.request] };
    case "permission_resolved": {
      const rest: AppState = { ...state, permissions: state.permissions.filter((request) => request.id !== action.id) };
      const feedback = action.feedback?.trim();
      // What the person told the agent instead stays on the record, as their words.
      if (!feedback || rest.permissions.length === state.permissions.length) return rest;
      return append(rest, (id) => ({ type: "user", id, settled: true, text: feedback, messageId: null }), action.now ?? 0);
    }
    case "question_requested":
      return { ...state, questions: [...state.questions, action.request] };
    case "question_resolved":
      return { ...state, questions: state.questions.filter((request) => request.id !== action.id) };

    case "queue_push": {
      const [id, next] = nextId(state);
      return { ...next, queue: [...next.queue, { id, text: action.text, shell: action.shell, images: action.images ?? [] }] };
    }
    case "queue_shift":
      return { ...state, queue: state.queue.slice(1) };
    case "queue_pop":
      return { ...state, queue: state.queue.slice(0, -1) };

    case "mode_changed":
      return { ...state, session: { ...state.session, modeId: action.modeId } };

    case "config_options":
      return Array.isArray(action.configOptions)
        ? { ...state, session: { ...state.session, configOptions: parseConfigOptions(action.configOptions) } }
        : state;

    case "status": {
      const status = parseStatus(action.status);
      return { ...state, session: { ...state.session, status: { ...state.session.status, ...status } }, usage: usageFromStatus(state.usage, status) };
    }

    case "toggle_detail": {
      const detail = !state.detail;
      const next: AppState = { ...state, detail };
      if (!detail || state.detailHintShown) return next;
      // Printed output cannot change; say so once.
      return append(
        { ...next, detailHintShown: true },
        (id) => ({
          type: "notice",
          id,
          settled: true,
          severity: "info",
          title: "Detail mode on",
          description: "applies to new output; ctrl+l redraws everything, ctrl+o turns it off",
        }),
        0,
      );
    }

    case "add_notice":
      return append(
        state,
        (id) => ({ type: "notice", id, settled: true, severity: action.severity, title: action.title, description: action.description ?? "" }),
        0,
      );
    case "add_error":
      return append(state, (id) => ({ type: "error", id, settled: true, message: action.message, detail: action.detail ?? "" }), 0);
    case "add_info":
      return append(
        state,
        (id) => ({ type: "info", id, settled: true, title: action.title, rows: action.rows ?? [], text: action.text ?? "" }),
        0,
      );

    case "shell_started":
      return append(
        state,
        () => ({ type: "shell", id: action.key, settled: false, command: action.command, output: "", exitCode: null, running: true, error: null }),
        0,
      );
    case "shell_finished":
      return {
        ...state,
        items: state.items.map((item) =>
          item.type === "shell" && item.id === action.key
            ? { ...item, settled: true, running: false, output: action.output, exitCode: action.exitCode, error: action.error }
            : item,
        ),
      };

    case "engine_exited": {
      const ended = state.turn.running ? endTurn(state, action.now, () => null) : { ...state, items: settleAll(state.items, action.now) };
      const how = action.signal ? `signal ${action.signal}` : action.code !== null ? `exit code ${action.code}` : "the connection closed";
      const withError = append(
        ended,
        (id) => ({
          type: "error",
          id,
          settled: true,
          message: `The engine stopped unexpectedly (${how}). Type /exit to quit.`,
          detail: action.stderr,
        }),
        action.now,
      );
      return {
        ...withError,
        phase: "crashed",
        replaying: false,
        permissions: [],
        questions: [],
        queue: [],
        items: withError.items.map((item) => (item.type === "shell" && item.running ? { ...item, running: false, settled: true, error: "engine stopped" } : item)),
      };
    }
  }
}
