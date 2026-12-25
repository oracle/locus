// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/** The view model: everything the interface shows, as plain data. */
import type { AskQuestion, StatusObject, TokenTotals } from "../acp/types";
import type { StreamState } from "../render/stream";

export type ToolStatus = "pending" | "in_progress" | "completed" | "failed";

export type ToolContent =
  | { type: "text"; text: string }
  | { type: "diff"; path: string; oldText: string | null; newText: string };

interface ItemBase {
  id: string;
  /** True once the item cannot change any more and may be printed for good. */
  settled: boolean;
}

export interface BannerItem extends ItemBase {
  type: "banner";
}

export interface UserItem extends ItemBase {
  type: "user";
  text: string;
  messageId: string | null;
}

export interface AssistantItem extends ItemBase {
  type: "assistant";
  messageId: string | null;
  /** The Markdown source received so far. */
  source: string;
  stream: StreamState;
}

export interface ThinkingItem extends ItemBase {
  type: "thinking";
  messageId: string | null;
  text: string;
  startedAt: number;
  endedAt: number | null;
}

export interface ToolItem extends ItemBase {
  type: "tool";
  toolCallId: string;
  title: string;
  kind: string;
  status: ToolStatus;
  content: ToolContent[];
  rawInput: unknown;
  /** `_meta.locus` fields. */
  tool: string | null;
  summary: string | null;
  agent: string | null;
  durationMs: number | null;
  isError: boolean;
  parentToolCallId: string | null;
  children: ToolItem[];
  startedAt: number;
  endedAt: number | null;
  /** The turn ended while the call was still pending or running. */
  interrupted: boolean;
  /** `content` is what a command that is still running has printed so far. */
  live: boolean;
}

export interface PlanEntry {
  content: string;
  status: "pending" | "in_progress" | "completed";
  priority: string;
}

export interface PlanItem extends ItemBase {
  type: "plan";
  entries: PlanEntry[];
}

export type Severity = "info" | "warning" | "error";

export interface NoticeItem extends ItemBase {
  type: "notice";
  severity: Severity;
  title: string;
  description: string;
}

export interface ErrorItem extends ItemBase {
  type: "error";
  message: string;
  /** Extra lines under the message, e.g. the engine's stderr tail. */
  detail: string;
}

export interface ShellItem extends ItemBase {
  type: "shell";
  command: string;
  output: string;
  exitCode: number | null;
  running: boolean;
  error: string | null;
}

/** Output of a client command: a title, label/value rows and free text. */
export interface InfoItem extends ItemBase {
  type: "info";
  title: string;
  rows: [string, string][];
  text: string;
}

export interface RuleItem extends ItemBase {
  type: "rule";
  label: string;
}

export type Item =
  | BannerItem
  | UserItem
  | AssistantItem
  | ThinkingItem
  | ToolItem
  | PlanItem
  | NoticeItem
  | ErrorItem
  | ShellItem
  | InfoItem
  | RuleItem;

export interface ModeInfo {
  id: string;
  name: string;
  description: string;
}

export interface ConfigChoice {
  value: string;
  name: string;
  description: string;
}

export interface ConfigOption {
  id: string;
  name: string;
  /** What the option is, or what choosing it means; "" when the engine says nothing. */
  description: string;
  category: string;
  currentValue: string;
  choices: ConfigChoice[];
}

export interface CommandInfo {
  name: string;
  description: string;
  hint: string;
}

export interface Usage {
  used: number | null;
  size: number | null;
  cost: { amount: number; currency: string } | null;
  tokens: TokenTotals | null;
}

export interface PermissionOption {
  optionId: string;
  name: string;
  kind: string;
}

export interface PermissionRequest {
  id: string;
  toolCallId: string;
  title: string;
  kind: string;
  tool: string | null;
  rawInput: unknown;
  content: ToolContent[];
  reason: string | null;
  options: PermissionOption[];
}

export interface QuestionRequest {
  id: string;
  toolCallId: string;
  questions: AskQuestion[];
}

/** A picture sent with a message: picture k is the one `[Image #k]` in its text stands for. */
export interface PromptImage {
  mimeType: string;
  /** The picture, base64-encoded. */
  data: string;
  bytes: number;
}

export interface QueuedPrompt {
  id: string;
  text: string;
  shell: boolean;
  images: PromptImage[];
}

export interface TurnState {
  running: boolean;
  startedAt: number | null;
  cancelling: boolean;
  /** Session token total when the turn began, to show tokens used so far. */
  tokensAtStart: number | null;
}

export type Phase = "starting" | "ready" | "crashed";

/** A saved session of this folder, as the banner lists it. */
export interface RecentSession {
  id: string;
  title: string;
  /** How long ago it was last used, in words. */
  when: string;
}

/** Saved sessions kept for the banner: one more than it shows, for the one that is open. */
export const RECENT_KEPT = 4;

export interface AppState {
  phase: Phase;
  cwd: string;
  clientVersion: string;
  /** `image`: whether the engine takes pictures in a prompt; null until it has said. */
  agent: { name: string; version: string; engine: string; sdk: string; image: boolean | null };
  session: {
    id: string | null;
    title: string;
    modes: ModeInfo[];
    modeId: string;
    configOptions: ConfigOption[];
    status: StatusObject;
  };
  items: Item[];
  nextId: number;
  turn: TurnState;
  plan: { entries: PlanEntry[]; changed: boolean };
  usage: Usage;
  commands: CommandInfo[];
  permissions: PermissionRequest[];
  questions: QuestionRequest[];
  queue: QueuedPrompt[];
  /** The sessions this folder had when this one opened, newest first. */
  recent: RecentSession[];
  /** Show tool output, diffs and thinking in full. */
  detail: boolean;
  detailHintShown: boolean;
  replaying: boolean;
  /**
   * The engine's guess at the next message, sent after a turn (`_locus/suggestion`):
   * the empty prompt shows it until the next turn starts.
   */
  suggestion: string | null;
  /** Bumped when the transcript restarts, so the screen is cleared and reprinted. */
  epoch: number;
}

export const MODE_ORDER = ["default", "accept-edits", "plan", "auto", "bypass"] as const;
