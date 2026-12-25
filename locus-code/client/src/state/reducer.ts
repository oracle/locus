// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * The reducer: protocol events in, view model out. All protocol-to-interface
 * logic lives here, with no I/O and no clock (times arrive in the actions), so
 * it is tested without a terminal. Everything received from the engine is read
 * defensively: unknown update kinds and missing fields are tolerated.
 */

import { parseStatus } from "../acp/types";
import type { Action } from "./actions";
import { parseConfigOptions, parseModes, usageFromStatus } from "./parse";
import { append, nextId, settleAll } from "./transcript";
import { STOP_NOTICES, endTurn, turnSaidError, turnShowsStop } from "./turnEnd";
import type { AppState, Item, Usage } from "./types";
import { applyUpdate } from "./updates";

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
    recent: [],
    detail: false,
    detailHintShown: false,
    replaying: false,
    suggestion: null,
    epoch: 0,
  };
}

// The client is leaving: what is still open is closed where it stands,
// so the last screen keeps the rows of the turn that was cut, marked
// as interrupted.
function closeForExit(
  state: AppState,
  action: Extract<Action, { type: "client_closing" }>,
): AppState {
  const closed = state.turn.running
    ? endTurn(state, action.now, () => null)
    : { ...state, items: settleAll(state.items, action.now) };
  const items = closed.items.map((item): Item =>
    item.type === "shell" && item.running
      ? { ...item, running: false, settled: true, error: "Interrupted" }
      : item,
  );
  return { ...closed, items, queue: [], permissions: [], questions: [] };
}

function openSession(
  state: AppState,
  action: Extract<Action, { type: "session_opened" }>,
): AppState {
  const { modes, current } = parseModes(action.modes);
  const status = parseStatus(action.meta);
  const configOptions = parseConfigOptions(action.configOptions);
  let next: AppState = {
    ...state,
    // A session that moved into a worktree is resumed there.
    cwd: status.cwd ?? state.cwd,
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
    suggestion: null,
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

function engineExited(
  state: AppState,
  action: Extract<Action, { type: "engine_exited" }>,
): AppState {
  const ended = state.turn.running
    ? endTurn(state, action.now, () => null)
    : { ...state, items: settleAll(state.items, action.now) };
  const how = action.signal
    ? `signal ${action.signal}`
    : action.code !== null
      ? `exit code ${action.code}`
      : "the connection closed";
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
    suggestion: null,
    permissions: [],
    questions: [],
    queue: [],
    items: withError.items.map((item) =>
      item.type === "shell" && item.running
        ? { ...item, running: false, settled: true, error: "engine stopped" }
        : item,
    ),
  };
}

type SessionAction = Extract<
  Action,
  {
    type:
      | "agent_info"
      | "session_reset"
      | "client_closing"
      | "moved"
      | "replay_started"
      | "recent_sessions"
      | "session_opened"
      | "session_update"
      | "mode_changed"
      | "config_options"
      | "status"
      | "engine_exited";
  }
>;

/** The session itself: opening and leaving it, where it works, its mode and model, and the engine going away. */
function reduceSession(state: AppState, action: SessionAction): AppState {
  switch (action.type) {
    case "agent_info":
      return {
        ...state,
        agent: {
          name: action.name,
          version: action.version,
          engine: action.engine,
          sdk: action.sdk,
          image: action.image ?? null,
        },
      };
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
        suggestion: null,
        epoch: state.epoch + 1,
      };
    case "client_closing":
      return closeForExit(state, action);
    case "moved":
      // The session went into a worktree, or came back: paths are shown from there.
      return action.cwd && action.cwd !== state.cwd ? { ...state, cwd: action.cwd } : state;
    case "replay_started":
      return { ...state, replaying: true };
    case "recent_sessions":
      return { ...state, recent: action.sessions };
    case "session_opened":
      return openSession(state, action);
    case "session_update":
      return applyUpdate(state, action.update, action.now);
    case "mode_changed":
      return { ...state, session: { ...state.session, modeId: action.modeId } };
    case "config_options":
      return Array.isArray(action.configOptions)
        ? {
            ...state,
            session: { ...state.session, configOptions: parseConfigOptions(action.configOptions) },
          }
        : state;
    case "status": {
      const status = parseStatus(action.status);
      return {
        ...state,
        session: { ...state.session, status: { ...state.session.status, ...status } },
        usage: usageFromStatus(state.usage, status),
      };
    }
    case "engine_exited":
      return engineExited(state, action);
  }
}

type TurnAction = Extract<
  Action,
  {
    type:
      "prompt_started" | "prompt_finished" | "prompt_failed" | "cancel_requested" | "suggestion";
  }
>;

/** A turn: its start, its end, the request to stop it, and the guess at the next message. */
function reduceTurn(state: AppState, action: TurnAction): AppState {
  switch (action.type) {
    case "prompt_started": {
      const started: AppState = {
        ...state,
        // The guess was at this message, or at one that was not sent.
        suggestion: null,
        turn: {
          running: true,
          startedAt: action.now,
          cancelling: false,
          tokensAtStart: state.usage.tokens?.total ?? null,
        },
        plan: { ...state.plan, changed: false },
      };
      if (action.echo === false) return started;
      return append(
        started,
        (id) => ({ type: "user", id, settled: true, text: action.text, messageId: null }),
        action.now,
      );
    }
    case "prompt_finished":
      return endTurn(state, action.now, (id) => {
        if (action.error)
          return turnSaidError(state, action.error)
            ? null
            : { type: "error", id, settled: true, message: action.error, detail: "" };
        if (action.stopReason === "cancelled") {
          // A tool row that already reads "Interrupted" or "Declined" says it.
          if (turnShowsStop(state)) return null;
          return {
            type: "notice",
            id,
            settled: true,
            severity: "info",
            title: "Interrupted",
            description: "",
          };
        }
        const notice = STOP_NOTICES[action.stopReason];
        return notice
          ? {
              type: "notice",
              id,
              settled: true,
              severity: "warning",
              title: notice[0],
              description: notice[1],
            }
          : null;
      });
    case "prompt_failed":
      return endTurn(state, action.now, (id) => ({
        type: "error",
        id,
        settled: true,
        message: action.message,
        detail: "",
      }));
    case "cancel_requested":
      return state.turn.running ? { ...state, turn: { ...state.turn, cancelling: true } } : state;
    case "suggestion": {
      const text = action.text.replace(/\s+/g, " ").trim();
      return state.phase === "crashed" || !text ? state : { ...state, suggestion: text };
    }
  }
}

type DialogAction = Extract<
  Action,
  {
    type:
      "permission_requested" | "permission_resolved" | "question_requested" | "question_resolved";
  }
>;

/** What the engine waits on the person for: permission requests and questions. */
function reduceDialog(state: AppState, action: DialogAction): AppState {
  switch (action.type) {
    case "permission_requested":
      return { ...state, permissions: [...state.permissions, action.request] };
    case "permission_resolved": {
      const rest: AppState = {
        ...state,
        permissions: state.permissions.filter((request) => request.id !== action.id),
      };
      const feedback = action.feedback?.trim();
      // What the person told the agent instead stays on the record, as their words.
      if (!feedback || rest.permissions.length === state.permissions.length) return rest;
      return append(
        rest,
        (id) => ({ type: "user", id, settled: true, text: feedback, messageId: null }),
        action.now ?? 0,
      );
    }
    case "question_requested":
      return { ...state, questions: [...state.questions, action.request] };
    case "question_resolved":
      return { ...state, questions: state.questions.filter((request) => request.id !== action.id) };
  }
}

type QueueAction = Extract<
  Action,
  { type: "queue_push" | "queue_shift" | "queue_pop" | "queue_take" }
>;

/** The messages typed while the engine was busy. */
function reduceQueue(state: AppState, action: QueueAction): AppState {
  switch (action.type) {
    case "queue_push": {
      const [id, next] = nextId(state);
      return {
        ...next,
        queue: [
          ...next.queue,
          { id, text: action.text, shell: action.shell, images: action.images ?? [] },
        ],
      };
    }
    case "queue_shift":
      return { ...state, queue: state.queue.slice(1) };
    case "queue_pop":
      return { ...state, queue: state.queue.slice(0, -1) };
    case "queue_take": {
      // The agent read them while it worked: they are sent, where it read them.
      let next: AppState = { ...state, queue: state.queue.slice(action.count) };
      for (const taken of state.queue.slice(0, action.count))
        next = append(
          next,
          (id) => ({ type: "user", id, settled: true, text: taken.text, messageId: null }),
          action.now,
        );
      return next;
    }
  }
}

type TranscriptAction = Extract<
  Action,
  {
    type:
      | "toggle_detail"
      | "add_notice"
      | "add_error"
      | "add_info"
      | "shell_started"
      | "shell_finished";
  }
>;

/** Rows the client adds to the transcript itself: notices, errors, tables, and `!` commands. */
function reduceTranscript(state: AppState, action: TranscriptAction): AppState {
  switch (action.type) {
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
        (id) => ({
          type: "notice",
          id,
          settled: true,
          severity: action.severity,
          title: action.title,
          description: action.description ?? "",
        }),
        0,
      );
    case "add_error":
      return append(
        state,
        (id) => ({
          type: "error",
          id,
          settled: true,
          message: action.message,
          detail: action.detail ?? "",
        }),
        0,
      );
    case "add_info":
      return append(
        state,
        (id) => ({
          type: "info",
          id,
          settled: true,
          title: action.title,
          rows: action.rows ?? [],
          text: action.text ?? "",
        }),
        0,
      );
    case "shell_started":
      return append(
        state,
        () => ({
          type: "shell",
          id: action.key,
          settled: false,
          command: action.command,
          output: "",
          exitCode: null,
          running: true,
          error: null,
        }),
        0,
      );
    case "shell_finished":
      return {
        ...state,
        items: state.items.map((item) =>
          item.type === "shell" && item.id === action.key
            ? {
                ...item,
                settled: true,
                running: false,
                output: action.output,
                exitCode: action.exitCode,
                error: action.error,
              }
            : item,
        ),
      };
  }
}

export function reduce(state: AppState, action: Action): AppState {
  switch (action.type) {
    case "agent_info":
    case "session_reset":
    case "client_closing":
    case "moved":
    case "replay_started":
    case "recent_sessions":
    case "session_opened":
    case "session_update":
    case "mode_changed":
    case "config_options":
    case "status":
    case "engine_exited":
      return reduceSession(state, action);
    case "prompt_started":
    case "prompt_finished":
    case "prompt_failed":
    case "cancel_requested":
    case "suggestion":
      return reduceTurn(state, action);
    case "permission_requested":
    case "permission_resolved":
    case "question_requested":
    case "question_resolved":
      return reduceDialog(state, action);
    case "queue_push":
    case "queue_shift":
    case "queue_pop":
    case "queue_take":
      return reduceQueue(state, action);
    case "toggle_detail":
    case "add_notice":
    case "add_error":
    case "add_info":
    case "shell_started":
    case "shell_finished":
      return reduceTranscript(state, action);
  }
}
