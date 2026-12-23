// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * The end of a turn: what was still streaming is settled, calls that never
 * finished are marked, and a row says why it stopped when nothing else does.
 */

import { nextId, settleAll } from "./transcript";
import type { AppState, Item } from "./types";

/** Why a turn stopped short, as title and description of a warning line. */
export const STOP_NOTICES: Record<string, [string, string]> = {
  max_tokens: ["The context window is full", "/compact frees space, /clear starts a new session"],
  max_turn_requests: [
    "The turn ran out of budget",
    "its limit of iterations, time or cost was reached",
  ],
  refusal: ["The model declined to continue", ""],
};

/** True when a tool call of the running turn was refused or left unfinished. */
export function turnShowsStop(state: AppState): boolean {
  for (let index = state.items.length - 1; index >= 0; index -= 1) {
    const item = state.items[index]!;
    if (item.type === "user") return false;
    if (item.type === "tool" && (!item.settled || item.interrupted || item.status === "failed"))
      return true;
  }
  return false;
}

/**
 * True when an error notice of the running turn already carries `message`.
 * The engine reports a failed turn twice, as a notice and in the result of
 * the prompt; the screen says it once.
 */
export function turnSaidError(state: AppState, message: string): boolean {
  const wanted = message.trim().toLowerCase();
  if (wanted === "") return false;
  for (let index = state.items.length - 1; index >= 0; index -= 1) {
    const item = state.items[index]!;
    if (item.type === "user") return false;
    if (
      item.type === "notice" &&
      item.severity === "error" &&
      `${item.title}\n${item.description}`.toLowerCase().includes(wanted)
    )
      return true;
  }
  return false;
}

export function endTurn(
  state: AppState,
  now: number,
  extra: (id: string) => Item | null,
): AppState {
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
