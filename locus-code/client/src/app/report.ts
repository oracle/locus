// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * The rows of what the client's own commands show: `/status`, `/cost`,
 * `/audit` and `/help`.
 */
import type { AuditResult } from "../acp/types";
import { formatCost, formatTokens } from "../render/format";
import { contextPercent, currentModel, effortOption, modeName } from "../state/selectors";
import type { AppState, CommandInfo, Usage } from "../state/types";
import { CLIENT_COMMANDS, HELP_KEYS } from "./commands";

type Rows = [string, string][];

/** Shown for the cost of a session whose model has no price the engine knows. */
const NO_PRICE = 'no price is known for this model: set "prices" in the settings to see it';

function tokenLine(tokens: {
  input: number;
  output: number;
  cached: number;
  total: number;
}): string {
  return `${formatTokens(tokens.total)} total · ${formatTokens(tokens.input)} in · ${formatTokens(tokens.output)} out · ${formatTokens(tokens.cached)} cached`;
}

/** How hard the model thinks, on a model that has the setting. */
function effortRow(state: AppState): [string, string][] {
  const option = effortOption(state);
  const shown = option?.currentValue ?? state.session.status.effort;
  if (!shown) return [];
  return [["Effort", shown === "default" ? "the provider's default" : shown]];
}

/** Where the session works and what it works with. */
function placeRows(state: AppState): Rows {
  const status = state.session.status;
  const rows: [string, string][] = [
    ["Model", currentModel(state) || "unknown"],
    ...effortRow(state),
    ["Mode", `${modeName(state)} (${state.session.modeId})`],
    ["Directory", status.cwd ?? state.cwd],
  ];
  if (status.branch) rows.push(["Branch", status.branch]);
  if (status.worktree) rows.push(["Worktree", status.worktree]);
  if (status.goal) rows.push(["Goal", status.goal]);
  if (status.workspace) rows.push(["Workspace", status.workspace]);
  if (status.sandbox) rows.push(["Sandbox", status.sandbox]);
  // Only automatic mode has calls for it to look at.
  if (status.autoCheck && state.session.modeId === "auto")
    rows.push(["Auto-mode check", status.autoCheck]);
  if (status.answerCheck) rows.push(["Answer check", status.answerCheck]);
  if (status.promptSuggestions) rows.push(["Suggestions", status.promptSuggestions]);
  if (status.fallback) rows.push(["Fallback", status.fallback]);
  if (status.observationPack) rows.push(["Observation pack", status.observationPack]);
  if (status.telemetry) rows.push(["Telemetry", status.telemetry]);
  if (status.administrator) rows.push(["Administrator", status.administrator]);
  return rows;
}

/** How much of the context is used, and what the session has cost. */
function usageRows(state: AppState): Rows {
  const percent = contextPercent(state);
  const rows: Rows = [];
  if (state.usage.used !== null) {
    const size = state.usage.size ? ` of ${formatTokens(state.usage.size)}` : "";
    rows.push([
      "Context",
      `${formatTokens(state.usage.used)}${size} tokens${percent !== null ? ` (${percent}%)` : ""}`,
    ]);
  }
  rows.push([
    "Cost",
    state.usage.cost ? formatCost(state.usage.cost.amount, state.usage.cost.currency) : NO_PRICE,
  ]);
  if (state.usage.tokens) rows.push(["Tokens", tokenLine(state.usage.tokens)]);
  if (state.session.status.budget) rows.push(["Budget", state.session.status.budget]);
  return rows;
}

/** What the engine loaded, what it could not, and who is talking to whom. */
function setupRows(state: AppState, sessionId: string | null): Rows {
  const status = state.session.status;
  const rows: Rows = [];
  if (status.tools) rows.push(["Tools", `${status.tools.length}: ${status.tools.join(", ")}`]);
  if (status.instructions)
    rows.push([
      "Instructions",
      status.instructions.length > 0 ? status.instructions.join(", ") : "none",
    ]);
  if (status.skills && status.skills.length > 0) rows.push(["Skills", status.skills.join(", ")]);
  if (status.vision !== undefined)
    rows.push(["Pictures", status.vision ? "the model can see them" : "the model cannot see them"]);
  for (const signed of status.signedIn ?? [])
    rows.push([
      "Signed in",
      `${signed.label} (${signed.name})${signed.detail ? `: ${signed.detail}` : ""}`,
    ]);
  for (const problem of status.problems ?? []) rows.push(["Problem", problem]);
  if (sessionId) rows.push(["Session", sessionId]);
  const engine = [
    state.agent.name,
    state.agent.engine || state.agent.version,
    state.agent.sdk ? `locus-sdk ${state.agent.sdk}` : "",
  ]
    .filter(Boolean)
    .join(" ");
  if (engine) rows.push(["Engine", engine]);
  rows.push(["Client", `locus-code-cli ${state.clientVersion}`]);
  return rows;
}

export function statusRows(state: AppState, sessionId: string | null): Rows {
  return [...placeRows(state), ...usageRows(state), ...setupRows(state, sessionId)];
}

/** What the session has cost, and the limit on it when it has one (`/budget`). */
export function costRows(usage: Usage, budget?: string): Rows {
  const rows: [string, string][] = [
    [
      "Cost",
      usage.cost
        ? `${formatCost(usage.cost.amount, usage.cost.currency)} (from the model's list price, or the prices in your settings)`
        : NO_PRICE,
    ],
  ];
  if (usage.tokens) rows.push(["Tokens", tokenLine(usage.tokens)]);
  else rows.push(["Tokens", "not reported"]);
  // A label no wider than the others: a wider one moves every value of the box.
  rows.push(["Budget", budget ? budget : "none (/budget sets one)"]);
  return rows;
}

export function auditRows(audit: AuditResult): Rows {
  const rows: [string, string][] = [
    ["Records", audit.records === null ? "unknown" : String(audit.records)],
    [
      "Chain",
      audit.verified === null
        ? "not checked"
        : audit.verified
          ? "verified"
          : "BROKEN: the log was altered after it was written",
    ],
  ];
  if (audit.signedBy !== undefined) {
    // A session resumed from before the key was named has records without a signature.
    const of = audit.records === null ? "" : ` of ${audit.records}`;
    rows.push(["Signed", `${audit.signed ?? 0}${of} records, with the key ${audit.signedBy}`]);
  }
  rows.push(["File", audit.path ?? "unknown"]);
  return rows;
}

/** The keys that do nothing on this system: Windows cannot suspend a program. */
const NOT_ON_WINDOWS: readonly string[] = ["ctrl+z"];

/** The client's commands, then the engine's that the client has no command of the same name for, then the keys. */
export function helpRows(
  engineCommands: readonly CommandInfo[],
  platform: NodeJS.Platform = process.platform,
): Rows {
  const row = (command: { name: string; hint: string; description: string }): [string, string] => [
    `/${command.name}${command.hint ? ` ${command.hint}` : ""}`,
    command.description,
  ];
  return [
    ["Commands", ""],
    ...CLIENT_COMMANDS.map((command) => row(command)),
    ...engineCommands
      .filter((command) => !CLIENT_COMMANDS.some((own) => own.name === command.name))
      .map((command) => row(command)),
    ["Keys", ""],
    ...HELP_KEYS.filter(([key]) => platform !== "win32" || !NOT_ON_WINDOWS.includes(key)),
  ];
}
