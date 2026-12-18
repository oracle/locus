// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * The controller: owns the state store and the engine connection, and turns
 * what the user does into protocol calls. It holds no agent logic and draws
 * nothing; the interface subscribes to the store and calls these methods.
 */
import type { ContentBlock } from "@agentclientprotocol/sdk";
import { resolve as resolvePath } from "node:path";
import { pathToFileURL } from "node:url";
import { EngineError, type ConnectionHandlers, type EngineConnection, type PermissionReply, type PromptOutcome, type SessionOpened, type SessionOverrides } from "../acp/connection";
import { arr, bool, isRecord, locusMeta, str, type AskQuestion, type AskUserResult, type Json, type SessionSummary } from "../acp/types";
import { MENTION_PATTERN, unquoteMention } from "../input/mention";
import { capOutput, formatCost, formatRelativeTime, formatTokens, modelShortName } from "../render/format";
import { initialState, parseToolContent, reduce, type Action } from "../state/reducer";
import { contextPercent, currentModel, lastAssistantText, modeName, nextMode } from "../state/selectors";
import type { AppState, PermissionRequest, PromptImage, QuestionRequest, QueuedPrompt } from "../state/types";
import { CLIENT_COMMANDS, HELP_KEYS } from "./commands";

export interface PickerItem {
  id: string;
  label: string;
  detail: string;
}

export interface PickerRequest {
  title: string;
  empty: string;
  items: PickerItem[];
  /** The item to start on, if any. */
  current: string | null;
  onSelect(id: string): void;
  onCancel?(): void;
}

/** What the controller needs from the interface. */
export interface UiHooks {
  openPicker(request: PickerRequest): void;
  exit(): void;
  /** Copies text to the clipboard; false when it could not. */
  copy(text: string): boolean;
  hint(text: string): void;
  /** Clears the terminal before the transcript restarts. */
  clearScreen(): void;
}

export interface StartOptions {
  resume?: boolean | string;
  continueLast?: boolean;
  model?: string | null;
  mode?: string | null;
  prompt?: string;
}

export interface ControllerOptions {
  cwd: string;
  clientVersion: string;
  now?: () => number;
  /** Schedules a store notification; the default coalesces per event-loop turn. */
  schedule?: (flush: () => void) => void;
}

const NO_UI: UiHooks = { openPicker: () => {}, exit: () => {}, copy: () => false, hint: () => {}, clearScreen: () => {} };
const CLOSE_TIMEOUT_MS = 1000;
/** Shown for the cost of a session whose model has no price the engine knows. */
const NO_PRICE = 'no price is known for this model: set "prices" in the settings to see it';
const CONNECTION_LOST_GRACE_MS = 400;
/** A session id is echoed in messages up to this length. */
const ID_SHOWN = 40;

function shownId(sessionId: string): string {
  return sessionId.length > ID_SHOWN ? `${sessionId.slice(0, ID_SHOWN)}…` : sessionId;
}

export class Controller {
  private state: AppState;
  private readonly listeners = new Set<() => void>();
  private notifyScheduled = false;
  private connection: EngineConnection | null = null;
  private ui: UiHooks = NO_UI;
  private readonly now: () => number;
  private readonly schedule: (flush: () => void) => void;

  private sessionId: string | null = null;
  /** While a `session/new` is in flight, updates wait here for its id. */
  private opening = false;
  private readonly early = new Map<string, unknown[]>();
  private turnSeq = 0;
  private counter = 0;
  private shellRunning = false;
  private compacting = false;
  /** Turns the engine asked for (`_locus/wake`) that have not started yet. */
  private wakes: Array<{ id: string; title: string }> = [];
  private closing = false;
  private overrides: SessionOverrides = {};
  private readonly permissionResolvers = new Map<string, (reply: PermissionReply) => void>();
  private readonly questionResolvers = new Map<string, (result: AskUserResult) => void>();
  private readonly knownFiles = new Set<string>();
  private fileSeq = 0;
  private exitReported = false;
  private lostTimer: ReturnType<typeof setTimeout> | null = null;
  /** A turn was running when the client began to leave: it is still to be cancelled. */
  private turnCutAtExit = false;

  constructor(private readonly options: ControllerOptions) {
    this.state = initialState({ cwd: options.cwd, clientVersion: options.clientVersion });
    this.now = options.now ?? Date.now;
    this.schedule = options.schedule ?? ((flush) => setImmediate(flush));
  }

  // Store ---------------------------------------------------------------------

  getState = (): AppState => this.state;

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  dispatch(action: Action): void {
    const next = reduce(this.state, action);
    if (next === this.state) return;
    this.state = next;
    if (this.notifyScheduled) return;
    this.notifyScheduled = true;
    this.schedule(() => {
      this.notifyScheduled = false;
      for (const listener of [...this.listeners]) listener();
    });
  }

  attach(connection: EngineConnection): void {
    this.connection = connection;
    // A closed connection means the engine is gone. The process exit usually
    // reports it with more detail a moment later; this is the fallback.
    void connection.closed.then(
      () => this.connectionLost(),
      () => this.connectionLost(),
    );
  }

  private connectionLost(): void {
    if (this.closing || this.exitReported) return;
    this.lostTimer = setTimeout(() => this.engineExited(null, null, ""), CONNECTION_LOST_GRACE_MS);
  }

  setUi(ui: UiHooks): void {
    this.ui = ui;
  }

  // Engine → client -------------------------------------------------------------

  readonly handlers: ConnectionHandlers = {
    onSessionUpdate: (sessionId, update) => {
      if (sessionId === this.sessionId) {
        const model = currentModel(this.state);
        this.dispatch({ type: "session_update", update, now: this.now() });
        // Another model: what the status says of it (can it see pictures) is asked again.
        if (currentModel(this.state) !== model) void this.refreshStatus();
      } else if (this.opening) {
        const queue = this.early.get(sessionId) ?? [];
        queue.push(update);
        this.early.set(sessionId, queue);
      }
      // Updates of any other session are not ours to show.
    },
    onPermissionRequest: (params) => this.permissionRequested(params),
    onAskUser: (params) => this.askRequested(params),
    onWake: (params) => this.wakeRequested(params),
  };

  /**
   * The engine asks for a turn nobody typed: a loop's round, a scheduled
   * prompt, or background work that ended. It starts once nothing else is
   * running and the person's own queued messages have gone first.
   */
  private wakeRequested(params: Json): void {
    const id = str(params["wakeId"]);
    if (!id || str(params["sessionId"]) !== this.sessionId) return;
    if (params["withdrawn"] === true) {
      this.wakes = this.wakes.filter((wake) => wake.id !== id);
      return;
    }
    if (!this.wakes.some((wake) => wake.id === id)) this.wakes.push({ id, title: str(params["title"]) ?? "" });
    this.drainQueue();
  }

  private permissionRequested(params: Json): Promise<PermissionReply> {
    const toolCall = isRecord(params["toolCall"]) ? params["toolCall"] : {};
    const meta = locusMeta(toolCall);
    const options = arr(params["options"]).flatMap((option) => {
      if (!isRecord(option)) return [];
      const optionId = str(option["optionId"]);
      if (!optionId) return [];
      return [{ optionId, name: str(option["name"]) ?? optionId, kind: str(option["kind"]) ?? "" }];
    });
    if (options.length === 0) return Promise.resolve({ outcome: { outcome: "cancelled" } });
    const id = `p${(this.counter += 1)}`;
    const request: PermissionRequest = {
      id,
      toolCallId: str(toolCall["toolCallId"]) ?? "",
      title: str(toolCall["title"]) ?? "",
      kind: str(toolCall["kind"]) ?? "other",
      tool: str(meta["tool"]) ?? null,
      rawInput: toolCall["rawInput"],
      content: parseToolContent(toolCall["content"]),
      reason: str(meta["reason"]) ?? null,
      options,
    };
    return new Promise((resolve) => {
      this.permissionResolvers.set(id, resolve);
      this.dispatch({ type: "permission_requested", request });
    });
  }

  private askRequested(params: Json): Promise<AskUserResult> {
    const questions: AskQuestion[] = [];
    for (const entry of arr(params["questions"])) {
      if (!isRecord(entry)) continue;
      const question = str(entry["question"]);
      if (!question) continue;
      questions.push({
        question,
        header: str(entry["header"]) ?? "",
        multiSelect: bool(entry["multiSelect"]) ?? false,
        secret: bool(entry["secret"]) ?? false,
        options: arr(entry["options"]).flatMap((option) => {
          if (!isRecord(option)) return [];
          const label = str(option["label"]);
          return label ? [{ label, description: str(option["description"]) ?? "" }] : [];
        }),
      });
    }
    if (questions.length === 0) return Promise.resolve({ cancelled: true });
    const id = `q${(this.counter += 1)}`;
    const request: QuestionRequest = { id, toolCallId: str(params["toolCallId"]) ?? "", questions };
    return new Promise((resolve) => {
      this.questionResolvers.set(id, resolve);
      this.dispatch({ type: "question_requested", request });
    });
  }

  answerPermission(id: string, reply: PermissionReply): void {
    const resolve = this.permissionResolvers.get(id);
    this.permissionResolvers.delete(id);
    this.dispatch({ type: "permission_resolved", id, feedback: reply._meta?.locus.feedback, now: this.now() });
    resolve?.(reply);
  }

  answerQuestion(id: string, result: AskUserResult): void {
    const resolve = this.questionResolvers.get(id);
    this.questionResolvers.delete(id);
    this.dispatch({ type: "question_resolved", id });
    resolve?.(result);
  }

  /** Answers every open dialog as cancelled: the turn is being stopped. */
  private cancelPending(): void {
    for (const id of [...this.permissionResolvers.keys()]) this.answerPermission(id, { outcome: { outcome: "cancelled" } });
    for (const id of [...this.questionResolvers.keys()]) this.answerQuestion(id, { cancelled: true });
  }

  // Sessions --------------------------------------------------------------------

  async start(options: StartOptions): Promise<void> {
    const connection = this.require();
    this.overrides = { model: options.model ?? null, mode: options.mode ?? null };
    const info = await connection.initialize(this.options.clientVersion);
    this.dispatch({ type: "agent_info", name: info.name, version: info.version, engine: info.engine, sdk: info.sdk, image: info.image });

    let opened = false;
    let problem: string | null = null;
    if (typeof options.resume === "string") {
      // The engine lists what it can resume here. An id it does not list is
      // still tried (the list is not endless), but a refusal is then reported
      // in the client's words: the engine's own may be a file-system error.
      const listed = await this.findSession(options.resume).catch(() => undefined);
      const refusal = await this.loadSession(listed ?? options.resume);
      opened = refusal === null;
      if (refusal !== null) problem = listed ? `Could not load session ${shownId(listed)}: ${refusal}` : `No session ${shownId(options.resume)} in this directory`;
    } else if (options.continueLast) {
      const sessions = await this.listSessions();
      if (sessions.length > 0) {
        const refusal = await this.loadSession(sessions[0]!.sessionId);
        opened = refusal === null;
        if (refusal !== null) problem = `Could not load session ${shownId(sessions[0]!.sessionId)}: ${refusal}`;
      } else {
        this.dispatch({ type: "add_notice", severity: "info", title: "No earlier session in this directory", description: "starting a new one" });
      }
    }
    if (problem !== null) this.dispatch({ type: "add_error", message: problem });
    if (!opened) await this.newSession();
    if (options.resume === true) await this.pickSession();
    if (options.prompt) this.submit(options.prompt);
  }

  private require(): EngineConnection {
    if (!this.connection) throw new Error("the controller has no engine connection");
    return this.connection;
  }

  private async afterOpen(opened: SessionOpened, resumed: boolean): Promise<void> {
    this.sessionId = opened.sessionId;
    this.knownFiles.clear();
    this.dispatch({
      type: "session_opened",
      sessionId: opened.sessionId,
      modes: opened.modes,
      configOptions: opened.configOptions,
      meta: opened.meta,
      resumed,
      now: this.now(),
    });
    for (const update of this.early.get(opened.sessionId) ?? []) {
      this.dispatch({ type: "session_update", update, now: this.now() });
    }
    this.early.clear();
    // The flags were sent with the request; an engine that ignored them is asked again.
    const { model, mode } = this.overrides;
    if (model && currentModel(this.state) !== model) await this.setModel(model);
    if (mode && this.state.session.modeId !== mode) await this.setMode(mode);
  }

  private async newSession(): Promise<void> {
    const connection = this.require();
    this.opening = true;
    try {
      const opened = await connection.newSession(this.options.cwd, this.overrides);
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
    const connection = this.require();
    const previous = this.sessionId;
    this.sessionId = sessionId;
    this.dispatch({ type: "replay_started" });
    try {
      const opened = await connection.loadSession(sessionId, this.options.cwd, this.overrides);
      await this.afterOpen(opened, true);
      return null;
    } catch (error) {
      this.sessionId = previous;
      this.dispatch({ type: "session_reset" });
      return messageOf(error);
    }
  }

  /**
   * The id of the session `wanted` names among those the engine can resume
   * here: the id itself, or the one id it is a prefix of. Null when it names
   * none, or more than one.
   */
  private async findSession(wanted: string): Promise<string | null> {
    const ids = (await this.listSessions()).map((session) => session.sessionId);
    if (ids.includes(wanted)) return wanted;
    const starting = wanted === "" ? [] : ids.filter((id) => id.startsWith(wanted));
    return starting.length === 1 ? starting[0]! : null;
  }

  /** Ends the current session: the turn is abandoned and the transcript cleared. */
  private async leaveSession(): Promise<void> {
    const connection = this.require();
    const sessionId = this.sessionId;
    this.turnSeq += 1;
    this.cancelPending();
    this.sessionId = null;
    // What the engine asked for was for the session that is being left.
    this.wakes = [];
    if (sessionId) {
      if (this.state.turn.running) await connection.cancel(sessionId);
      await withTimeout(connection.closeSession(sessionId), CLOSE_TIMEOUT_MS).catch(() => {});
    }
    this.ui.clearScreen();
    this.dispatch({ type: "session_reset" });
  }

  async clearSession(): Promise<void> {
    try {
      await this.leaveSession();
      await this.newSession();
    } catch (error) {
      this.dispatch({ type: "add_error", message: `Could not start a new session: ${messageOf(error)}` });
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
      this.dispatch({ type: "add_error", message: `No session ${shownId(wanted)} in this directory` });
      return;
    }
    const previous = this.sessionId;
    if (sessionId === previous) {
      this.dispatch({ type: "add_notice", severity: "info", title: "Already in this session" });
      return;
    }
    try {
      await this.leaveSession();
      const refusal = await this.loadSession(sessionId);
      if (refusal === null) return;
      // Listed but not loadable: go back to the session that was open.
      const back = previous !== null && (await this.loadSession(previous)) === null;
      if (!back) await this.newSession();
      this.dispatch({ type: "add_error", message: `Could not load session ${shownId(sessionId)}: ${refusal}` });
    } catch (error) {
      this.dispatch({ type: "add_error", message: `Could not open the session: ${messageOf(error)}` });
    }
  }

  async listSessions(): Promise<SessionSummary[]> {
    return this.require().listSessions(this.options.cwd);
  }

  /** Opens the session picker. */
  async pickSession(): Promise<void> {
    let sessions: SessionSummary[];
    try {
      sessions = await this.listSessions();
    } catch (error) {
      this.dispatch({ type: "add_error", message: `Could not list sessions: ${messageOf(error)}` });
      return;
    }
    const now = this.now();
    const others = sessions.filter((session) => session.sessionId !== this.sessionId);
    this.ui.openPicker({
      title: "Resume a session",
      // The open session is not offered; say so when it is the only one.
      empty: others.length < sessions.length ? "No other session in this directory yet" : "No sessions in this directory yet",
      current: null,
      items: others
        .map((session) => ({
          id: session.sessionId,
          label: session.title.trim() || "(untitled session)",
          detail: [formatRelativeTime(session.updatedAt, now), session.turns !== null ? `${session.turns} turns` : "", session.model ? modelShortName(session.model) : ""]
            .filter(Boolean)
            .join(" · "),
        })),
      onSelect: (id) => void this.switchSession(id),
    });
  }

  // Turns ----------------------------------------------------------------------

  private busy(): boolean {
    return this.state.turn.running || this.shellRunning || this.compacting || this.state.phase === "starting" || this.sessionId === null;
  }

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
      if (this.runClientCommand(name, args)) return;
    }
    if (this.state.phase === "crashed") {
      this.ui.hint("The engine has stopped: /exit to quit");
      return;
    }
    if (this.busy()) {
      this.dispatch({ type: "queue_push", text, shell, images });
      return;
    }
    if (shell) void this.runShell(trimmed);
    else void this.sendPrompt(text, images);
  }

  /** Takes the newest queued message back for editing. */
  popQueued(): QueuedPrompt | null {
    const last = this.state.queue[this.state.queue.length - 1];
    if (!last) return null;
    this.dispatch({ type: "queue_pop" });
    return last;
  }

  private drainQueue(): void {
    if (this.busy() || this.state.phase === "crashed") return;
    const next = this.state.queue[0];
    if (next) {
      this.dispatch({ type: "queue_shift" });
      if (next.shell) void this.runShell(next.text.trim());
      else void this.sendPrompt(next.text, next.images);
      return;
    }
    // The person's messages first; then what the engine asked to run.
    const wake = this.wakes.shift();
    if (wake) void this.sendWake(wake.id);
  }

  private promptBlocks(text: string, images: readonly PromptImage[]): ContentBlock[] {
    const blocks: ContentBlock[] = [{ type: "text", text }];
    // Picture k is the one `[Image #k]` in the text stands for.
    for (const image of images) blocks.push({ type: "image", mimeType: image.mimeType, data: image.data });
    const seen = new Set<string>();
    for (const match of text.matchAll(MENTION_PATTERN)) {
      // A quoted mention names the file exactly, escapes undone.
      let path = match[2] !== undefined ? unquoteMention(match[2]) : match[3]!;
      // Trailing punctuation belongs to the sentence unless the file has it.
      if (match[2] === undefined) while (!this.knownFiles.has(path) && /[.,;:!?)\]]$/.test(path)) path = path.slice(0, -1);
      if (!this.knownFiles.has(path) || seen.has(path)) continue;
      seen.add(path);
      blocks.push({ type: "resource_link", uri: pathToFileURL(resolvePath(this.options.cwd, path)).href, name: path });
    }
    return blocks;
  }

  private sendPrompt(text: string, images: readonly PromptImage[] = []): Promise<void> {
    return this.runTurn({ type: "prompt_started", text, now: this.now() }, (connection, sessionId) => connection.prompt(sessionId, this.promptBlocks(text, images)));
  }

  /** Starts the turn the engine asked for. What it runs, and what it shows of it, is the engine's. */
  private sendWake(wakeId: string): Promise<void> {
    return this.runTurn({ type: "prompt_started", text: "", now: this.now(), echo: false }, (connection, sessionId) => connection.prompt(sessionId, [], wakeId));
  }

  private async runTurn(started: Action, send: (connection: EngineConnection, sessionId: string) => Promise<PromptOutcome>): Promise<void> {
    const connection = this.require();
    const sessionId = this.sessionId;
    if (!sessionId) return;
    const seq = (this.turnSeq += 1);
    this.dispatch(started);
    try {
      const outcome = await send(connection, sessionId);
      if (seq !== this.turnSeq) return;
      this.cancelPending();
      this.dispatch({ type: "prompt_finished", stopReason: outcome.stopReason, error: outcome.error, now: this.now() });
    } catch (error) {
      if (seq !== this.turnSeq || this.closing) return;
      // The engine went away mid-turn: its exit is reported on its own.
      if (connection.isClosed || this.state.phase === "crashed") return;
      this.cancelPending();
      this.dispatch({ type: "prompt_failed", message: messageOf(error), now: this.now() });
    }
    this.drainQueue();
  }

  private async runShell(command: string): Promise<void> {
    const connection = this.require();
    const sessionId = this.sessionId;
    if (!sessionId) return;
    const key = `sh${(this.counter += 1)}`;
    this.shellRunning = true;
    this.dispatch({ type: "shell_started", key, command });
    try {
      const result = await connection.shell(sessionId, command);
      if (result === undefined) {
        this.dispatch({ type: "shell_finished", key, output: "", exitCode: null, error: "This engine cannot run shell commands for you" });
      } else {
        const error = result.timedOut ? "The command timed out" : null;
        this.dispatch({ type: "shell_finished", key, output: capOutput(result.output), exitCode: result.exitCode, error: error && !result.output ? error : null });
        if (error && result.output) this.dispatch({ type: "add_notice", severity: "warning", title: error });
      }
    } catch (error) {
      this.dispatch({ type: "shell_finished", key, output: "", exitCode: null, error: messageOf(error) });
    } finally {
      this.shellRunning = false;
    }
    this.drainQueue();
  }

  /**
   * Stops the running turn. Every open permission or question dialog is
   * answered as cancelled, as the contract requires with `session/cancel`.
   */
  cancel(): void {
    if (!this.state.turn.running || !this.sessionId) return;
    this.dispatch({ type: "cancel_requested" });
    this.cancelPending();
    void this.require().cancel(this.sessionId);
  }

  // Modes and models -----------------------------------------------------------

  cycleMode(): void {
    const next = nextMode(this.state);
    if (next) void this.setMode(next);
  }

  async setMode(modeId: string): Promise<void> {
    if (!this.sessionId) return;
    const previous = this.state.session.modeId;
    // Optimistic: the engine's current_mode_update corrects it if needed.
    this.dispatch({ type: "mode_changed", modeId });
    try {
      await this.require().setMode(this.sessionId, modeId);
    } catch (error) {
      this.dispatch({ type: "mode_changed", modeId: previous });
      this.dispatch({ type: "add_error", message: `Could not switch to mode ${modeId}: ${messageOf(error)}` });
    }
  }

  async setModel(value: string): Promise<void> {
    if (!this.sessionId) return;
    const option = this.state.session.configOptions.find((o) => o.id === "model");
    const wanted = value.toLowerCase();
    const choice = option?.choices.find(
      (c) => c.value.toLowerCase() === wanted || c.name.toLowerCase() === wanted || modelShortName(c.value).toLowerCase() === wanted,
    );
    const target = choice?.value ?? value;
    try {
      const configOptions = await this.require().setConfigOption(this.sessionId, option?.id ?? "model", target);
      this.dispatch({ type: "config_options", configOptions });
      this.dispatch({ type: "add_notice", severity: "info", title: "Model", description: currentModel(this.state) || target });
      // Whether the model can see pictures is part of the status.
      await this.refreshStatus();
    } catch (error) {
      this.dispatch({ type: "add_error", message: `Could not switch to model ${target}: ${messageOf(error)}` });
    }
  }

  toggleDetail(): void {
    this.dispatch({ type: "toggle_detail" });
  }

  // File completion -------------------------------------------------------------

  /** Files matching `query`; `null` when a newer request has superseded this one. */
  async requestFiles(query: string, limit = 8): Promise<string[] | null> {
    if (!this.connection || !this.sessionId) return [];
    const seq = (this.fileSeq += 1);
    let files: string[] | undefined;
    try {
      files = await this.connection.files(this.sessionId, query, limit);
    } catch {
      files = [];
    }
    if (seq !== this.fileSeq) return null;
    for (const file of files ?? []) this.knownFiles.add(file);
    return (files ?? []).slice(0, limit);
  }

  /** Drops the answer of any file request still in flight. */
  cancelFileRequests(): void {
    this.fileSeq += 1;
  }

  // Client commands -------------------------------------------------------------

  /** Runs a client command. False when `name` is not one (it goes to the engine). */
  private runClientCommand(name: string, args: string): boolean {
    switch (name) {
      case "help":
        this.dispatch({
          type: "add_info",
          title: "Locus Code help",
          rows: [
            ["Commands", ""],
            ...CLIENT_COMMANDS.map((command): [string, string] => [`/${command.name}${command.hint ? ` ${command.hint}` : ""}`, command.description]),
            ...this.state.commands
              .filter((command) => !CLIENT_COMMANDS.some((own) => own.name === command.name))
              .map((command): [string, string] => [`/${command.name}${command.hint ? ` ${command.hint}` : ""}`, command.description]),
            ["Keys", ""],
            ...HELP_KEYS,
          ],
        });
        return true;
      case "exit":
      case "quit":
        this.ui.exit();
        return true;
      case "copy": {
        const text = lastAssistantText(this.state);
        if (!text) this.dispatch({ type: "add_notice", severity: "info", title: "Nothing to copy yet" });
        else if (this.ui.copy(text)) this.dispatch({ type: "add_notice", severity: "info", title: "Copied the last answer", description: `${text.length} characters` });
        else this.dispatch({ type: "add_notice", severity: "warning", title: "Could not reach the clipboard" });
        return true;
      }
    }
    if (this.state.phase === "crashed") return false;
    switch (name) {
      case "clear":
      case "new":
        void this.clearSession();
        return true;
      case "resume":
        if (args) void this.switchSession(args);
        else void this.pickSession();
        return true;
      case "model":
        if (args) void this.setModel(args);
        else this.pickModel();
        return true;
      case "mode":
        if (args) void this.setMode(args);
        else this.pickMode();
        return true;
      case "status":
        void this.showStatus();
        return true;
      case "cost":
        void this.showCost();
        return true;
      case "audit":
        void this.showAudit();
        return true;
      case "compact":
        void this.compact(args);
        return true;
      default:
        return false;
    }
  }

  private pickModel(): void {
    const option = this.state.session.configOptions.find((o) => o.id === "model");
    this.ui.openPicker({
      title: "Select a model",
      empty: "This engine offers no model choice",
      current: option?.currentValue ?? null,
      items: (option?.choices ?? []).map((choice) => ({
        id: choice.value,
        label: choice.name === choice.value ? choice.value : `${choice.name}  ${choice.value}`,
        detail: choice.description,
      })),
      onSelect: (id) => void this.setModel(id),
    });
  }

  private pickMode(): void {
    this.ui.openPicker({
      title: "Select a mode",
      empty: "This engine offers no modes",
      current: this.state.session.modeId,
      items: this.state.session.modes.map((mode) => ({ id: mode.id, label: mode.name, detail: mode.description })),
      onSelect: (id) => void this.setMode(id),
    });
  }

  private async refreshStatus(): Promise<void> {
    if (!this.sessionId) return;
    try {
      const status = await this.require().status(this.sessionId);
      if (status) this.dispatch({ type: "status", status });
    } catch {
      // Show what is known locally.
    }
  }

  private async showStatus(): Promise<void> {
    await this.refreshStatus();
    const state = this.state;
    const status = state.session.status;
    const percent = contextPercent(state);
    const rows: Array<[string, string]> = [
      ["Model", currentModel(state) || "unknown"],
      ["Mode", `${modeName(state)} (${state.session.modeId})`],
      ["Directory", status.cwd ?? state.cwd],
    ];
    if (status.branch) rows.push(["Branch", status.branch]);
    if (status.worktree) rows.push(["Worktree", status.worktree]);
    if (status.goal) rows.push(["Goal", status.goal]);
    if (status.workspace) rows.push(["Workspace", status.workspace]);
    if (state.usage.used !== null) {
      const size = state.usage.size ? ` of ${formatTokens(state.usage.size)}` : "";
      rows.push(["Context", `${formatTokens(state.usage.used)}${size} tokens${percent !== null ? ` (${percent}%)` : ""}`]);
    }
    rows.push(["Cost", state.usage.cost ? formatCost(state.usage.cost.amount, state.usage.cost.currency) : NO_PRICE]);
    if (state.usage.tokens) rows.push(["Tokens", tokenLine(state.usage.tokens)]);
    if (status.tools) rows.push(["Tools", `${status.tools.length}: ${status.tools.join(", ")}`]);
    if (status.instructions) rows.push(["Instructions", status.instructions.length > 0 ? status.instructions.join(", ") : "none"]);
    if (status.skills && status.skills.length > 0) rows.push(["Skills", status.skills.join(", ")]);
    if (status.vision !== undefined) rows.push(["Pictures", status.vision ? "the model can see them" : "the model cannot see them"]);
    for (const signed of status.signedIn ?? []) rows.push(["Signed in", `${signed.label} (${signed.name})${signed.detail ? `: ${signed.detail}` : ""}`]);
    for (const problem of status.problems ?? []) rows.push(["Problem", problem]);
    if (this.sessionId) rows.push(["Session", this.sessionId]);
    const engine = [state.agent.name, state.agent.engine || state.agent.version, state.agent.sdk ? `locus-sdk ${state.agent.sdk}` : ""].filter(Boolean).join(" ");
    if (engine) rows.push(["Engine", engine]);
    rows.push(["Client", `locus-code-cli ${state.clientVersion}`]);
    this.dispatch({ type: "add_info", title: "Status", rows });
  }

  private async showCost(): Promise<void> {
    await this.refreshStatus();
    const { usage } = this.state;
    const rows: Array<[string, string]> = [["Cost", usage.cost ? `${formatCost(usage.cost.amount, usage.cost.currency)} (from the model's list price, or the prices in your settings)` : NO_PRICE]];
    if (usage.tokens) rows.push(["Tokens", tokenLine(usage.tokens)]);
    else rows.push(["Tokens", "not reported"]);
    this.dispatch({ type: "add_info", title: "Session cost", rows });
  }

  private async showAudit(): Promise<void> {
    if (!this.sessionId) return;
    try {
      const audit = await this.require().audit(this.sessionId);
      if (!audit) {
        this.dispatch({ type: "add_notice", severity: "warning", title: "Audit", description: "this engine keeps no audit log" });
        return;
      }
      this.dispatch({
        type: "add_info",
        title: "Audit log",
        rows: [
          ["Records", audit.records === null ? "unknown" : String(audit.records)],
          ["Chain", audit.verified === null ? "not checked" : audit.verified ? "verified" : "BROKEN: the log was altered after it was written"],
          ["File", audit.path ?? "unknown"],
        ],
      });
    } catch (error) {
      this.dispatch({ type: "add_error", message: `Audit failed: ${messageOf(error)}` });
    }
  }

  private async compact(instructions: string): Promise<void> {
    if (!this.sessionId) return;
    if (this.state.turn.running) {
      this.ui.hint("Wait for the turn to end before compacting");
      return;
    }
    this.compacting = true;
    try {
      const result = await this.require().compact(this.sessionId, instructions || undefined).finally(() => {
        this.compacting = false;
      });
      if (!result) {
        // No extension: the engine may still offer it as a command.
        void this.sendPrompt(instructions ? `/compact ${instructions}` : "/compact");
        return;
      }
      if (!result.compacted) {
        this.dispatch({ type: "add_notice", severity: "info", title: "Nothing to compact", description: result.reason ?? "" });
        return;
      }
      const before = result.before === null ? "?" : formatTokens(result.before);
      const after = result.after === null ? "?" : formatTokens(result.after);
      this.dispatch({ type: "add_notice", severity: "info", title: "Compacted the conversation", description: `${before} → ${after} tokens` });
      await this.refreshStatus();
    } catch (error) {
      this.dispatch({ type: "add_error", message: `Compaction failed: ${messageOf(error)}` });
    } finally {
      // What was typed, or asked for by the engine, while it ran.
      this.drainQueue();
    }
  }

  // Lifecycle -------------------------------------------------------------------

  /** The engine process is gone. */
  engineExited(code: number | null, signal: string | null, stderr: string): void {
    if (this.lostTimer) clearTimeout(this.lostTimer);
    this.lostTimer = null;
    if (this.closing || this.exitReported) return;
    this.exitReported = true;
    this.turnSeq += 1;
    this.wakes = [];
    this.permissionResolvers.clear();
    this.questionResolvers.clear();
    this.dispatch({ type: "engine_exited", code, signal, stderr, now: this.now() });
  }

  /**
   * The client is about to leave: whatever is still running is closed where
   * it stands, so the last screen keeps the rows of a turn that was cut,
   * marked as interrupted. `shutdown` then tells the engine.
   */
  settleForExit(): void {
    if (this.closing) return;
    this.turnCutAtExit = this.turnCutAtExit || this.state.turn.running;
    // The answer of the turn that is cut is not waited for.
    this.turnSeq += 1;
    this.dispatch({ type: "client_closing", now: this.now() });
  }

  /** Closes the session before the client exits. Never throws. */
  async shutdown(): Promise<void> {
    if (this.closing) return;
    this.closing = true;
    if (this.lostTimer) clearTimeout(this.lostTimer);
    const connection = this.connection;
    const sessionId = this.sessionId;
    if (!connection || connection.isClosed) return;
    try {
      this.cancelPending();
      if (sessionId) {
        if (this.state.turn.running || this.turnCutAtExit) await connection.cancel(sessionId);
        await withTimeout(connection.closeSession(sessionId), CLOSE_TIMEOUT_MS);
      }
    } catch {
      // The engine is terminated next either way.
    }
  }
}

function tokenLine(tokens: { input: number; output: number; cached: number; total: number }): string {
  return `${formatTokens(tokens.total)} total · ${formatTokens(tokens.input)} in · ${formatTokens(tokens.output)} out · ${formatTokens(tokens.cached)} cached`;
}

function messageOf(error: unknown): string {
  if (error instanceof EngineError) return error.message;
  if (error instanceof Error) return error.message;
  return String(error);
}

function withTimeout<T>(promise: Promise<T>, ms: number): Promise<T | undefined> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => resolve(undefined), ms);
    promise.then(
      (value) => {
        clearTimeout(timer);
        resolve(value);
      },
      (error) => {
        clearTimeout(timer);
        reject(error);
      },
    );
  });
}
