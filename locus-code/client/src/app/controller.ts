// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * The controller: owns the state store and the engine connection, and turns
 * what the user does into protocol calls. It holds no agent logic and draws
 * nothing; the interface subscribes to the store and calls these methods.
 *
 * It is a front for its parts: `Sessions` opens and leaves sessions, `Turns`
 * runs one prompt at a time and keeps the queue, `Dialogs` holds what the
 * engine waits on the person for, and `ClientCommands` runs the `/` commands
 * the client handles itself.
 */
import type { ConnectionHandlers, EngineConnection, PermissionReply } from "../acp/connection";
import { str, type AskUserResult, type Json, type SessionSummary } from "../acp/types";
import type { Action } from "../state/actions";
import { currentModel } from "../state/selectors";
import type { AppState, PromptImage, QueuedPrompt } from "../state/types";
import { ClientCommands } from "./clientCommands";
import { Context } from "./context";
import { Dialogs } from "./dialogs";
import { Sessions } from "./sessions";
import { Settings } from "./settings";
import { withTimeout } from "./support";
import { Turns } from "./turns";
import type { ControllerOptions, StartOptions, UiHooks } from "./types";

/** At exit the engine may have a worktree to remove before it answers. */
const EXIT_CLOSE_TIMEOUT_MS = 3000;
const CONNECTION_LOST_GRACE_MS = 400;

export class Controller {
  private readonly ctx: Context;
  private readonly dialogs: Dialogs;
  private readonly turns: Turns;
  private readonly settings: Settings;
  private readonly sessions: Sessions;
  private readonly commands: ClientCommands;
  private fileSeq = 0;
  private exitReported = false;
  private lostTimer: ReturnType<typeof setTimeout> | null = null;
  /** A turn was running when the client began to leave: it is still to be cancelled. */
  private turnCutAtExit = false;

  constructor(options: ControllerOptions) {
    this.ctx = new Context(options);
    this.dialogs = new Dialogs(this.ctx);
    this.turns = new Turns(this.ctx, this.dialogs);
    this.settings = new Settings(this.ctx);
    this.sessions = new Sessions(this.ctx, this.dialogs, this.turns, this.settings, () =>
      this.listSessions(),
    );
    this.commands = new ClientCommands(this.ctx, this.sessions, this.turns, this.settings);
  }

  // Store ---------------------------------------------------------------------

  getState = (): AppState => this.ctx.store.getState();

  subscribe = (listener: () => void): (() => void) => this.ctx.store.subscribe(listener);

  dispatch(action: Action): void {
    this.ctx.dispatch(action);
  }

  attach(connection: EngineConnection): void {
    this.ctx.connection = connection;
    // A closed connection means the engine is gone. The process exit usually
    // reports it with more detail a moment later; this is the fallback.
    void connection.closed.then(
      () => {
        this.connectionLost();
      },
      () => {
        this.connectionLost();
      },
    );
  }

  private connectionLost(): void {
    if (this.ctx.closing || this.exitReported) return;
    this.lostTimer = setTimeout(() => {
      this.engineExited(null, null, "");
    }, CONNECTION_LOST_GRACE_MS);
  }

  setUi(ui: UiHooks): void {
    this.ctx.ui = ui;
  }

  // Engine → client -------------------------------------------------------------

  readonly handlers: ConnectionHandlers = {
    onSessionUpdate: (sessionId, update) => {
      if (sessionId === this.ctx.sessionId) {
        const model = currentModel(this.ctx.state);
        this.ctx.dispatch({ type: "session_update", update, now: this.ctx.now() });
        // Another model: what the status says of it (can it see pictures) is asked again.
        if (currentModel(this.ctx.state) !== model) void this.ctx.refreshStatus();
      } else {
        // One that is being opened is shown once its id is known; any other is not ours to show.
        this.sessions.hold(sessionId, update);
      }
    },
    onPermissionRequest: (params) => this.dialogs.permissionRequested(params),
    onAskUser: (params) => this.dialogs.askRequested(params),
    onTyped: (params) => this.turns.takeTyped(params),
    onWake: (params) => {
      this.turns.wakeRequested(params);
    },
    onMoved: (params) => {
      this.moved(params);
    },
    onSuggestion: (params) => {
      if (str(params["sessionId"]) !== this.ctx.sessionId) return;
      this.ctx.dispatch({ type: "suggestion", text: str(params["text"]) ?? "" });
    },
    onTurnEnded: (params) => {
      this.turns.turnEnded(params);
    },
  };

  /** The session works in another folder now: a worktree, or back from one. */
  private moved(params: Json): void {
    const cwd = str(params["cwd"]);
    if (!cwd || str(params["sessionId"]) !== this.ctx.sessionId) return;
    // The files offered after `@` were those of the folder it left.
    this.ctx.knownFiles.clear();
    this.ctx.dispatch({ type: "moved", cwd });
  }

  answerPermission(id: string, reply: PermissionReply): void {
    this.dialogs.answerPermission(id, reply);
  }

  answerQuestion(id: string, result: AskUserResult): void {
    this.dialogs.answerQuestion(id, result);
  }

  // Sessions --------------------------------------------------------------------

  async start(options: StartOptions): Promise<void> {
    await this.sessions.start(options);
    if (options.notice)
      this.ctx.dispatch({ type: "add_notice", severity: "info", title: options.notice });
    if (options.prompt) this.submit(options.prompt);
    // What was typed while the engine was starting waited for a session: the
    // prompt of the command line goes first, then this.
    this.turns.drainQueue();
  }

  clearSession(): Promise<void> {
    return this.sessions.clearSession();
  }

  switchSession(wanted: string): Promise<void> {
    return this.sessions.switchSession(wanted);
  }

  async listSessions(): Promise<SessionSummary[]> {
    return this.ctx.require().listSessions(this.ctx.options.cwd);
  }

  pickSession(): Promise<void> {
    return this.sessions.pickSession();
  }

  // Turns ----------------------------------------------------------------------

  /**
   * Handles a submitted line: a client command runs at once, anything else is
   * sent as a turn, or queued while the engine is busy. `images` are the
   * pictures the text refers to, in the order of its `[Image #n]` labels.
   */
  submit(text: string, options: { shell?: boolean; images?: PromptImage[] } = {}): void {
    const shell = options.shell === true;
    const images = shell ? [] : (options.images ?? []);
    const trimmed = text.trim();
    if (trimmed === "") return;
    if (!shell && trimmed.startsWith("/")) {
      const space = trimmed.search(/\s/);
      const name = (space === -1 ? trimmed.slice(1) : trimmed.slice(1, space)).toLowerCase();
      const args = space === -1 ? "" : trimmed.slice(space + 1).trim();
      if (this.commands.run(name, args)) return;
    }
    this.turns.submit(text, shell, images);
  }

  /** Takes the newest queued message back for editing. */
  popQueued(): QueuedPrompt | null {
    return this.turns.popQueued();
  }

  /** Stops the running turn. */
  cancel(): void {
    this.turns.cancel();
  }

  // Modes and models -----------------------------------------------------------

  cycleMode(): void {
    this.settings.cycleMode();
  }

  setMode(modeId: string): Promise<void> {
    return this.settings.setMode(modeId);
  }

  setModel(value: string): Promise<void> {
    return this.settings.setModel(value);
  }

  toggleDetail(): void {
    this.ctx.dispatch({ type: "toggle_detail" });
  }

  // File completion -------------------------------------------------------------

  /** Files matching `query`; `null` when a newer request has superseded this one. */
  async requestFiles(query: string, limit = 8): Promise<string[] | null> {
    if (!this.ctx.connection || !this.ctx.sessionId) return [];
    const seq = (this.fileSeq += 1);
    let files: string[] | undefined;
    try {
      files = await this.ctx.connection.files(this.ctx.sessionId, query, limit);
    } catch {
      files = [];
    }
    if (seq !== this.fileSeq) return null;
    for (const file of files ?? []) this.ctx.knownFiles.add(file);
    return (files ?? []).slice(0, limit);
  }

  /** Drops the answer of any file request still in flight. */
  cancelFileRequests(): void {
    this.fileSeq += 1;
  }

  // Lifecycle -------------------------------------------------------------------

  /** The engine process is gone. */
  engineExited(code: number | null, signal: string | null, stderr: string): void {
    if (this.lostTimer) clearTimeout(this.lostTimer);
    this.lostTimer = null;
    if (this.ctx.closing || this.exitReported) return;
    this.exitReported = true;
    this.turns.abandon();
    this.turns.dropWakes();
    this.dialogs.forget();
    this.ctx.dispatch({ type: "engine_exited", code, signal, stderr, now: this.ctx.now() });
  }

  /**
   * The client is about to leave: whatever is still running is closed where
   * it stands, so the last screen keeps the rows of a turn that was cut,
   * marked as interrupted. `shutdown` then tells the engine.
   */
  settleForExit(): void {
    if (this.ctx.closing) return;
    this.turnCutAtExit = this.turnCutAtExit || this.ctx.state.turn.running;
    // The answer of the turn that is cut is not waited for.
    this.turns.abandon();
    this.ctx.dispatch({ type: "client_closing", now: this.ctx.now() });
  }

  /**
   * Closes the session before the client exits. Never throws. Returns what
   * the engine says as the session ends, for the terminal.
   */
  async shutdown(): Promise<string[]> {
    if (this.ctx.closing) return [];
    this.ctx.closing = true;
    if (this.lostTimer) clearTimeout(this.lostTimer);
    const connection = this.ctx.connection;
    const sessionId = this.ctx.sessionId;
    if (!connection || connection.isClosed) return [];
    try {
      this.dialogs.cancelAll();
      if (sessionId) {
        if (this.ctx.state.turn.running || this.turnCutAtExit) await connection.cancel(sessionId);
        return (await withTimeout(connection.closeSession(sessionId), EXIT_CLOSE_TIMEOUT_MS)) ?? [];
      }
    } catch {
      // The engine is terminated next either way.
    }
    return [];
  }
}
