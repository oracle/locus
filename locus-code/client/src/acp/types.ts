// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * Types of the Locus extensions to ACP (docs/code/protocol.md): the `_meta.locus`
 * payloads and the `_locus/*` methods. Standard ACP types come from the SDK.
 * Everything received is treated as untrusted: these types describe the
 * contract, the accessors below read it defensively.
 */

export type Json = Record<string, unknown>;

export interface TokenTotals {
  input: number;
  output: number;
  cached: number;
  total: number;
}

/** The status object: `_meta.locus` of session responses and `_locus/status`. */
export interface StatusObject {
  model?: string;
  mode?: string;
  cwd?: string;
  branch?: string;
  /** Set when the session works in a git worktree: its name and the repository it belongs to. */
  worktree?: string;
  /** Set while the session has a goal: the goal and where it stands. */
  goal?: string;
  workspace?: string;
  /** The sandbox the agent's commands run in, as a line for a person. Absent when off. */
  sandbox?: string;
  /** The administrator's settings file and what it sets. Absent without one. */
  administrator?: string;
  /** How hard the model thinks: a level, or `default`. Absent on a model without the setting. */
  effort?: string;
  /** The second look at what automatic mode runs unasked: who looks, and how often. */
  autoCheck?: string;
  /** The check of an answer against what the tools returned: who checks, and how often. */
  answerCheck?: string;
  /** The guess at the next message: who guesses, and how often one was shown. */
  promptSuggestions?: string;
  /** The most the session may spend, what is left of it, and who set it. Empty without one. */
  budget?: string;
  /** The models asked when the session's own does not answer. Empty without any. */
  fallback?: string;
  /** The observation pack: on, and what it archived. Empty while it is off. */
  observationPack?: string;
  /** Where traces of the session go. Empty when none are sent. */
  telemetry?: string;
  /** A turn is at work: one this client did not start, when it has just taken the session up. */
  turnRunning?: boolean;
  contextUsed?: number;
  contextSize?: number;
  costUsd?: number;
  tokens?: Partial<TokenTotals>;
  tools?: string[];
  instructions?: string[];
  skills?: string[];
  /** Messages for the empty prompt before the first turn, from the project's git. */
  examples?: string[];
  title?: string;
  sessionId?: string;
  engine?: string;
  /** Whether the current model can see pictures. */
  vision?: boolean;
  /** What the engine could not load from the settings. It also sends each as a notice. */
  problems?: string[];
  /** The model providers this machine can reach, and how. */
  signedIn?: SignedIn[];
}

export interface SignedIn {
  name: string;
  label: string;
  /** `stored`, `environment`, `settings` or `oci config`. */
  source: string;
  detail: string;
}

export interface ShellResult {
  exitCode: number | null;
  output: string;
  timedOut: boolean;
}

export interface CompactResult {
  before: number | null;
  after: number | null;
  /** False when the conversation was too short to gain from a summary. */
  compacted: boolean;
  /** Why nothing was compacted. */
  reason?: string;
}

export interface AuditResult {
  records: number | null;
  verified: boolean | null;
  path: string | null;
  /** The id of the key the log is signed with, and how many records carry it. */
  signedBy?: string;
  signed?: number;
}

export interface AskOption {
  label: string;
  description: string;
}

export interface AskQuestion {
  question: string;
  header: string;
  multiSelect: boolean;
  options: AskOption[];
  /**
   * What is typed in answer is a secret (an API key): it is shown as dots, and
   * it is kept out of the debug log. The engine asks one only of a client that
   * declared `secretInput`.
   */
  secret?: boolean;
}

/**
 * The answer to `_locus/ask_user`: one string per question, in the order the
 * questions were asked (several choices of a multi-select joined with ", ").
 */
export type AskUserResult = { answers: string[] } | { cancelled: true };

export interface SessionSummary {
  sessionId: string;
  cwd: string;
  title: string;
  updatedAt: string | null;
  model: string | null;
  turns: number | null;
}

export const METHOD_NOT_FOUND = -32601;

// Defensive accessors -------------------------------------------------------

export function isRecord(value: unknown): value is Json {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function str(value: unknown): string | undefined {
  return typeof value === "string" ? value : undefined;
}

export function num(value: unknown): number | undefined {
  return typeof value === "number" && Number.isFinite(value) ? value : undefined;
}

export function bool(value: unknown): boolean | undefined {
  return typeof value === "boolean" ? value : undefined;
}

export function arr(value: unknown): unknown[] {
  return Array.isArray(value) ? value : [];
}

/** The `_meta.locus` record of an object, or an empty record. */
export function locusMeta(value: unknown): Json {
  if (!isRecord(value)) return {};
  const meta = value["_meta"];
  if (!isRecord(meta)) return {};
  const locus = meta["locus"];
  return isRecord(locus) ? locus : {};
}

export function parseTokens(value: unknown): TokenTotals | null {
  if (!isRecord(value)) return null;
  const input = num(value["input"]) ?? 0;
  const output = num(value["output"]) ?? 0;
  const cached = num(value["cached"]) ?? 0;
  const total = num(value["total"]) ?? input + output;
  return { input, output, cached, total };
}

export function parseStatus(value: unknown): StatusObject {
  if (!isRecord(value)) return {};
  const status: StatusObject = {};
  const text = (key: keyof StatusObject): void => {
    const v = str(value[key]);
    if (v !== undefined) (status[key] as string) = v;
  };
  text("model");
  text("mode");
  text("cwd");
  text("branch");
  text("worktree");
  text("goal");
  text("workspace");
  text("sandbox");
  text("administrator");
  text("effort");
  text("autoCheck");
  text("answerCheck");
  text("promptSuggestions");
  text("budget");
  text("fallback");
  text("observationPack");
  text("telemetry");
  text("title");
  text("sessionId");
  text("engine");
  if (typeof value["vision"] === "boolean") status.vision = value["vision"];
  if (typeof value["turnRunning"] === "boolean") status.turnRunning = value["turnRunning"];
  if (Array.isArray(value["problems"]))
    status.problems = value["problems"].filter((t): t is string => typeof t === "string");
  if (Array.isArray(value["skills"]))
    status.skills = value["skills"].filter((t): t is string => typeof t === "string");
  if (Array.isArray(value["examples"]))
    status.examples = value["examples"].filter(
      (t): t is string => typeof t === "string" && t.trim() !== "",
    );
  if (Array.isArray(value["signedIn"])) {
    status.signedIn = value["signedIn"].flatMap((row): SignedIn[] => {
      if (!isRecord(row)) return [];
      const name = str(row["name"]);
      return name
        ? [
            {
              name,
              label: str(row["label"]) ?? name,
              source: str(row["source"]) ?? "",
              detail: str(row["detail"]) ?? "",
            },
          ]
        : [];
    });
  }
  const number = (key: "contextUsed" | "contextSize" | "costUsd"): void => {
    const v = num(value[key]);
    if (v !== undefined) status[key] = v;
  };
  number("contextUsed");
  number("contextSize");
  number("costUsd");
  const tokens = parseTokens(value["tokens"]);
  if (tokens) status.tokens = tokens;
  if (Array.isArray(value["tools"]))
    status.tools = value["tools"].filter((t): t is string => typeof t === "string");
  if (Array.isArray(value["instructions"])) {
    status.instructions = value["instructions"].filter((t): t is string => typeof t === "string");
  }
  return status;
}
