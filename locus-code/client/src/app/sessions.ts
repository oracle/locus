// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * Sessions: opening a new one, loading an earlier one, and leaving the one
 * that is open. One session is open at a time.
 */
import type { SessionOpened, SessionOverrides } from "../acp/connection";
import type { SessionSummary } from "../acp/types";
import { formatRelativeTime, modelShortName } from "../render/format";
import { currentModel } from "../state/selectors";
import { RECENT_KEPT } from "../state/types";
import type { Context } from "./context";
import type { Dialogs } from "./dialogs";
import type { Settings } from "./settings";
import { messageOf, withTimeout } from "./support";
import type { Turns } from "./turns";
import type { StartOptions } from "./types";

const CLOSE_TIMEOUT_MS = 1000;
/** The list of saved sessions for the banner is waited for this long, and no longer. */
const RECENT_WAIT_MS = 400;
/** A session id is echoed in messages up to this length. */
const ID_SHOWN = 40;

function shownId(sessionId: string): string {
  return sessionId.length > ID_SHOWN ? `${sessionId.slice(0, ID_SHOWN)}…` : sessionId;
}

export class Sessions {
  /** While a `session/new` is in flight, updates wait here for its id. */
  private opening = false;
  private readonly early = new Map<string, unknown[]>();
  private overrides: SessionOverrides = {};

  constructor(
    private readonly ctx: Context,
    private readonly dialogs: Dialogs,
    private readonly turns: Turns,
    private readonly settings: Settings,
    /** The sessions that can be resumed in this folder, newest first. */
    private readonly list: () => Promise<SessionSummary[]>,
  ) {}

  /** An update for a session that is still being opened: it is shown once its id is known. */
  hold(sessionId: string, update: unknown): void {
    if (!this.opening) return;
    const queue = this.early.get(sessionId) ?? [];
    queue.push(update);
    this.early.set(sessionId, queue);
  }

  /**
   * The sessions this folder already has, for the banner. They are asked for
   * before the session opens, so that the new one is not among them, and not
   * waited for long: a slow list costs the banner a block, not the start its time.
   */
  private async noteRecent(): Promise<void> {
    const listed = await withTimeout(this.list(), RECENT_WAIT_MS).catch(() => undefined);
    if (!listed) return;
    const now = this.ctx.now();
    this.ctx.dispatch({
      type: "recent_sessions",
      sessions: listed
        .filter((session) => session.title !== "" && session.turns !== 0)
        .slice(0, RECENT_KEPT)
        .map((session) => ({
          id: session.sessionId,
          title: session.title,
          when: formatRelativeTime(session.updatedAt, now),
        })),
    });
  }

  /** Greets the engine and opens the session the command line asked for. */
  async start(options: StartOptions): Promise<void> {
    const connection = this.ctx.require();
    this.overrides = { model: options.model ?? null, mode: options.mode ?? null };
    const info = await connection.initialize(this.ctx.options.clientVersion);
    this.ctx.dispatch({
      type: "agent_info",
      name: info.name,
      version: info.version,
      engine: info.engine,
      sdk: info.sdk,
      image: info.image,
    });

    await this.noteRecent();

    let opened = false;
    let problem: string | null = null;
    if (typeof options.resume === "string") {
      // The engine lists what it can resume here. An id it does not list is
      // still tried (the list is not endless), but a refusal is then reported
      // in the client's words: the engine's own may be a file-system error.
      const listed = await this.findSession(options.resume).catch(() => undefined);
      const refusal = await this.loadSession(listed ?? options.resume);
      opened = refusal === null;
      if (refusal !== null)
        problem = listed
          ? `Could not load session ${shownId(listed)}: ${refusal}`
          : `No session ${shownId(options.resume)} in this directory`;
    } else if (options.continueLast) {
      const sessions = await this.list();
      if (sessions.length > 0) {
        const refusal = await this.loadSession(sessions[0]!.sessionId);
        opened = refusal === null;
        if (refusal !== null)
          problem = `Could not load session ${shownId(sessions[0]!.sessionId)}: ${refusal}`;
      } else {
        this.ctx.dispatch({
          type: "add_notice",
          severity: "info",
          title: "No earlier session in this directory",
          description: "starting a new one",
        });
      }
    }
    if (problem !== null) this.ctx.dispatch({ type: "add_error", message: problem });
    if (!opened) await this.newSession();
    if (options.resume === true) await this.pickSession();
  }

  private async afterOpen(opened: SessionOpened, resumed: boolean): Promise<void> {
    this.ctx.sessionId = opened.sessionId;
    this.ctx.knownFiles.clear();
    this.ctx.dispatch({
      type: "session_opened",
      sessionId: opened.sessionId,
      modes: opened.modes,
      configOptions: opened.configOptions,
      meta: opened.meta,
      resumed,
      now: this.ctx.now(),
    });
    for (const update of this.early.get(opened.sessionId) ?? []) {
      this.ctx.dispatch({ type: "session_update", update, now: this.ctx.now() });
    }
    this.early.clear();
    // Taken up while its turn runs (the client that started it went): shown at work.
    if (resumed && this.ctx.state.session.status.turnRunning) this.turns.rejoined();
    // The flags were sent with the request; an engine that ignored them is asked again.
    const { model, mode } = this.overrides;
    if (model && currentModel(this.ctx.state) !== model) await this.settings.setModel(model);
    if (mode && this.ctx.state.session.modeId !== mode) await this.settings.setMode(mode);
  }

  private async newSession(): Promise<void> {
    const connection = this.ctx.require();
    this.opening = true;
    try {
      const opened = await connection.newSession(this.ctx.options.cwd, this.overrides);
      await this.afterOpen(opened, false);
    } finally {
      this.opening = false;
    }
  }

  /**
   * Loads a session and shows its history. Returns null when it loaded, or
   * the engine's refusal; the caller says what happens next.
   */
  private async loadSession(sessionId: string): Promise<string | null> {
    const connection = this.ctx.require();
    const previous = this.ctx.sessionId;
    this.ctx.sessionId = sessionId;
    this.ctx.dispatch({ type: "replay_started" });
    try {
      const opened = await connection.loadSession(sessionId, this.ctx.options.cwd, this.overrides);
      await this.afterOpen(opened, true);
      return null;
    } catch (error) {
      this.ctx.sessionId = previous;
      this.ctx.dispatch({ type: "session_reset" });
      return messageOf(error);
    }
  }

  /**
   * The id of the session `wanted` names among those the engine can resume
   * here: the id itself, or the one id it is a prefix of. Null when it names
   * none, or more than one.
   */
  private async findSession(wanted: string): Promise<string | null> {
    const ids = (await this.list()).map((session) => session.sessionId);
    if (ids.includes(wanted)) return wanted;
    const starting = wanted === "" ? [] : ids.filter((id) => id.startsWith(wanted));
    return starting.length === 1 ? starting[0]! : null;
  }

  /** Ends the current session: the turn is abandoned and the transcript cleared. */
  private async leaveSession(): Promise<void> {
    const connection = this.ctx.require();
    const sessionId = this.ctx.sessionId;
    this.turns.abandon();
    this.dialogs.cancelAll();
    this.ctx.sessionId = null;
    // What the engine asked for was for the session that is being left.
    this.turns.dropWakes();
    let said: string[] = [];
    if (sessionId) {
      if (this.ctx.state.turn.running) await connection.cancel(sessionId);
      said =
        (await withTimeout(connection.closeSession(sessionId), CLOSE_TIMEOUT_MS).catch(
          () => undefined,
        )) ?? [];
    }
    this.ctx.ui.clearScreen();
    this.ctx.dispatch({ type: "session_reset" });
    // The next session starts in the folder the client was started in.
    this.ctx.dispatch({ type: "moved", cwd: this.ctx.options.cwd });
    // What the session that was left says as it ends: a worktree that is kept.
    if (said.length > 0)
      this.ctx.dispatch({
        type: "add_notice",
        severity: "info",
        title: said[0]!,
        description: said
          .slice(1)
          .map((line) => line.trim())
          .join("\n"),
      });
  }

  async clearSession(): Promise<void> {
    try {
      await this.leaveSession();
      await this.newSession();
    } catch (error) {
      this.ctx.dispatch({
        type: "add_error",
        message: `Could not start a new session: ${messageOf(error)}`,
      });
    } finally {
      // What was typed while the new session was opening.
      this.turns.drainQueue();
    }
  }

  /**
   * Opens another session in place of the current one. Nothing is given up
   * before the engine has said the session exists: an id that names none
   * leaves the session, the transcript and a running turn as they are.
   */
  async switchSession(wanted: string): Promise<void> {
    let sessionId: string | null;
    try {
      sessionId = await this.findSession(wanted);
    } catch {
      // An engine that cannot list its sessions: only loading tells. If that
      // fails, the session that was open is loaded again below.
      sessionId = wanted;
    }
    if (sessionId === null) {
      this.ctx.dispatch({
        type: "add_error",
        message: `No session ${shownId(wanted)} in this directory`,
      });
      return;
    }
    const previous = this.ctx.sessionId;
    if (sessionId === previous) {
      this.ctx.dispatch({ type: "add_notice", severity: "info", title: "Already in this session" });
      return;
    }
    try {
      await this.leaveSession();
      const refusal = await this.loadSession(sessionId);
      if (refusal === null) return;
      // Listed but not loadable: go back to the session that was open.
      const back = previous !== null && (await this.loadSession(previous)) === null;
      if (!back) await this.newSession();
      this.ctx.dispatch({
        type: "add_error",
        message: `Could not load session ${shownId(sessionId)}: ${refusal}`,
      });
    } catch (error) {
      this.ctx.dispatch({
        type: "add_error",
        message: `Could not open the session: ${messageOf(error)}`,
      });
    } finally {
      // What was typed while the session was opening.
      this.turns.drainQueue();
    }
  }

  /** Opens the session picker. */
  async pickSession(): Promise<void> {
    let sessions: SessionSummary[];
    try {
      sessions = await this.list();
    } catch (error) {
      this.ctx.dispatch({
        type: "add_error",
        message: `Could not list sessions: ${messageOf(error)}`,
      });
      return;
    }
    const now = this.ctx.now();
    const others = sessions.filter((session) => session.sessionId !== this.ctx.sessionId);
    this.ctx.ui.openPicker({
      title: "Resume a session",
      // The open session is not offered; say so when it is the only one.
      empty:
        others.length < sessions.length
          ? "No other session in this directory yet"
          : "No sessions in this directory yet",
      current: null,
      items: others.map((session) => ({
        id: session.sessionId,
        label: session.title.trim() || "(untitled session)",
        detail: [
          formatRelativeTime(session.updatedAt, now),
          session.turns !== null ? `${session.turns} turns` : "",
          session.model ? modelShortName(session.model) : "",
        ]
          .filter(Boolean)
          .join(" · "),
      })),
      onSelect: (id) => void this.switchSession(id),
    });
  }
}
