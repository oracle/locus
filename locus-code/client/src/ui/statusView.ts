// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * The two rows that are always there: the working line above the composer
 * and the status row below it.
 */

import { formatCost, formatElapsed, formatTokens, modelShortName } from "../render/format";
import { type Line, type Segment, lineWidth, textWidth, truncateLine } from "../render/text";
import { glyphs, S, SPINNER_FRAMES } from "../render/theme";
import {
  activity,
  contextPercent,
  currentEffort,
  currentModel,
  turnTokens,
} from "../state/selectors";
import type { AppState } from "../state/types";
import type { UiState } from "./state";
import type { FrameContext } from "./widgets";

const IDLE_VERBS = ["Working", "Reasoning", "Checking", "Planning"];

/** How many steps past asking a mode goes, and what it is called; none is the paused mode. */
const MODE_INDICATORS: Record<string, [steps: number, name: string]> = {
  "accept-edits": [2, "accept edits on"],
  plan: [0, "plan mode on"],
  auto: [3, "auto mode on"],
  bypass: [4, "bypass permissions on"],
};

function modeIndicator(modeId: string): string {
  const known = MODE_INDICATORS[modeId];
  if (!known) return `${modeId} mode on`;
  const [steps, name] = known;
  return `${steps ? glyphs.modeOn.repeat(steps) : glyphs.modePaused} ${name}`;
}

export function statusRow(app: AppState, ui: UiState, width: number, now: number): Line {
  const left: Segment[] = [{ text: "  " }];
  if (ui.hint && ui.hint.until > now) {
    left.push({ text: ui.hint.text, style: S.warning });
  } else if (app.session.modeId !== "default" && app.session.id !== null) {
    const label = modeIndicator(app.session.modeId);
    // The mode in which nothing asks is shown as a warning for as long as it is on.
    const style =
      app.session.modeId === "plan" ? S.info : app.session.modeId === "bypass" ? S.error : S.accent;
    left.push({ text: label, style }, { text: " (shift+tab to cycle)", style: S.dim });
  } else if (ui.shellMode) {
    left.push({ text: "! shell mode", style: S.shell }, { text: " (esc to leave)", style: S.dim });
  }
  // What the right-hand side says, each with how soon it goes when room runs out.
  const parts: { text: string; keep: number }[] = [];
  const model = modelShortName(currentModel(app));
  if (model) parts.push({ text: model, keep: 3 });
  const effort = currentEffort(app);
  if (effort) parts.push({ text: `${effort} effort`, keep: 0 });
  const percent = contextPercent(app);
  if (percent !== null) parts.push({ text: `${percent}% context`, keep: 2 });
  if (app.usage.cost && app.usage.cost.amount > 0)
    parts.push({ text: formatCost(app.usage.cost.amount, app.usage.cost.currency), keep: 1 });

  const leftWidth = lineWidth(left);
  const joined = (): string => parts.map((part) => part.text).join(" · ");
  // Drop right-hand parts, the least needed first, until both sides fit.
  while (parts.length > 0 && leftWidth + 2 + textWidth(joined()) + 1 > width) {
    const least = parts.reduce((a, b) => (b.keep < a.keep ? b : a));
    parts.splice(parts.indexOf(least), 1);
  }
  const right = joined();
  if (right === "") return truncateLine(left, width);
  const gap = Math.max(2, width - leftWidth - textWidth(right) - 1);
  return truncateLine([...left, { text: " ".repeat(gap) }, { text: right, style: S.dim }], width);
}

/** What the working line says while a tool of each kind runs. */
const TOOL_VERBS: Record<string, string> = {
  read: "Reading",
  edit: "Editing",
  delete: "Deleting",
  move: "Moving",
  search: "Searching",
  execute: "Running",
  think: "Thinking",
  fetch: "Fetching",
  switch_mode: "Planning",
};

export function workingLine(app: AppState, ctx: FrameContext): Line | null {
  const spinner: Segment = {
    text: SPINNER_FRAMES[Math.max(0, ctx.frame) % SPINNER_FRAMES.length]!,
    style: S.accent,
  };
  if (app.phase === "starting") return [spinner, { text: " Starting the engine…", style: S.dim }];
  if (!app.turn.running) return null;
  const elapsed = app.turn.startedAt === null ? 0 : ctx.now - app.turn.startedAt;
  const current = activity(app);
  // A dialog is open: it says what is awaited, the clock does not run on the person.
  if (current.kind === "permission") return null;
  let verb: string;
  switch (current.kind) {
    case "thinking":
      verb = "Thinking";
      break;
    case "writing":
      verb = "Writing";
      break;
    case "tool":
      verb = TOOL_VERBS[current.toolKind] ?? "Working";
      break;
    case "cancelling":
      verb = "Stopping";
      break;
    default:
      verb = IDLE_VERBS[Math.floor(elapsed / 4000) % IDLE_VERBS.length]!;
  }
  const details = [formatElapsed(elapsed)];
  const tokens = turnTokens(app);
  if (tokens !== null) details.push(`${formatTokens(tokens)} tokens`);
  if (current.kind !== "cancelling") details.push("esc to interrupt");
  return [spinner, { text: ` ${verb}…` }, { text: ` (${details.join(" · ")})`, style: S.dim }];
}
