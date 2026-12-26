// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * Turns: one prompt, shell command or engine-requested round runs at a time.
 * What is sent meanwhile waits in the queue, the person's messages ahead of
 * what the engine asked for.
 */
import type { EngineConnection, PromptOutcome } from "../acp/connection";
import { str, type Json } from "../acp/types";
import { capOutput } from "../render/format";
import type { Action } from "../state/actions";
import type { PromptImage, QueuedPrompt } from "../state/types";
import type { Context } from "./context";
import type { Dialogs } from "./dialogs";
import { promptBlocks } from "./prompt";
import { messageOf } from "./support";

/** The longest message the agent reads while it works; a longer one waits for its own turn. */
const TYPED_MAX_CHARS = 8_000;

export class Turns {
  private turnSeq = 0;
  /** The turn in progress that this client did not start, by its number; null otherwise. */
  private rejoinedSeq: number | null = null;
  private shellRunning = false;
  /** The conversation is being compacted: nothing else runs until it is. */
  compacting = false;
  /** Turns the engine asked for (`_locus/wake`) that have not started yet. */
  private wakes: { id: string; title: string }[] = [];
  /** How many typed messages the engine was last told are waiting. */
  private told = 0;

  constructor(
    private readonly ctx: Context,
    private readonly dialogs: Dialogs,
  ) {}

  /** The answer of the turn that is running is not waited for any more. */
  abandon(): void {
    this.turnSeq += 1;
    this.rejoinedSeq = null;
  }

  /**
   * The session that was just taken up has a turn at work: another client
   * started it and went. It is shown as running; the engine says when it ends.
   */
  rejoined(): void {
    this.rejoinedSeq = this.turnSeq += 1;
    this.ctx.dispatch({ type: "prompt_started", text: "", now: this.ctx.now(), echo: false });
  }

  /** The engine says a turn this client took up has ended, and how. */
  turnEnded(params: Json): void {
    if (str(params["sessionId"]) !== this.ctx.sessionId) return;
    if (this.rejoinedSeq === null || this.rejoinedSeq !== this.turnSeq) return;
    this.rejoinedSeq = null;
    this.dialogs.cancelAll();
    this.ctx.dispatch({
      type: "prompt_finished",
      stopReason: str(params["stopReason"]) ?? "end_turn",
      error: str(params["error"]) ?? null,
      now: this.ctx.now(),
    });
    // What the person typed meanwhile goes now, as after a turn of their own.
    this.drainQueue();
  }

  /** Forgets the turns the engine asked for: they were for a session that is gone. */
  dropWakes(): void {
    this.wakes = [];
  }

  /**
   * The engine asks for a turn nobody typed: a loop's round, a scheduled
   * prompt, or background work that ended. It starts once nothing else is
   * running and the person's own queued messages have gone first.
   */
  wakeRequested(params: Json): void {
    const id = str(params["wakeId"]);
    if (!id || str(params["sessionId"]) !== this.ctx.sessionId) return;
    if (params["withdrawn"] === true) {
      this.wakes = this.wakes.filter((wake) => wake.id !== id);
      return;
    }
    if (!this.wakes.some((wake) => wake.id === id))
      this.wakes.push({ id, title: str(params["title"]) ?? "" });
    this.drainQueue();
  }

  private busy(): boolean {
    return (
      this.ctx.state.turn.running ||
      this.shellRunning ||
      this.compacting ||
      this.ctx.state.phase === "starting" ||
      this.ctx.sessionId === null
    );
  }

  /** Sends a line as a turn or a shell command, or queues it while the engine is busy. */
  submit(text: string, shell: boolean, images: PromptImage[]): void {
    if (this.ctx.state.phase === "crashed") {
      this.ctx.ui.hint("The engine has stopped: /exit to quit");
      return;
    }
    if (this.busy()) {
      this.ctx.dispatch({ type: "queue_push", text, shell, images });
      this.tellWaiting();
      return;
    }
    if (shell) void this.runShell(text.trim());
    else void this.sendPrompt(text, images);
  }

  /** Takes the newest queued message back for editing. */
  popQueued(): QueuedPrompt | null {
    const last = this.ctx.state.queue[this.ctx.state.queue.length - 1];
    if (!last) return null;
    this.ctx.dispatch({ type: "queue_pop" });
    this.tellWaiting();
    return last;
  }

  /**
   * How many messages at the head of the queue the agent can read while it
   * works: plain text. A command, a shell line, a message with pictures or a
   * very long one is a turn of its own, and so is everything queued after it.
   */
  private readable(): number {
    let count = 0;
    for (const queued of this.ctx.state.queue) {
      const text = queued.text.trim();
      if (queued.shell || queued.images.length > 0) break;
      if (text.startsWith("/") || text.length > TYPED_MAX_CHARS) break;
      count += 1;
    }
    return count;
  }

  /** Tells the engine how many typed messages wait: it asks for them at its next step. */
  private tellWaiting(): void {
    const sessionId = this.ctx.sessionId;
    if (!this.ctx.state.turn.running || !sessionId) return;
    const count = this.readable();
    if (count === this.told) return;
    this.told = count;
    void this.ctx.require().waiting(sessionId, count);
  }

  /**
   * The agent reached a step where it can read what was typed while it worked
   * (`_locus/typed`). The messages leave the queue and join the conversation
   * where they were read; what cannot be read this way stays queued.
   */
  takeTyped(params: Json): string[] {
    if (str(params["sessionId"]) !== this.ctx.sessionId || !this.ctx.state.turn.running) return [];
    const count = this.readable();
    const messages = this.ctx.state.queue.slice(0, count).map((queued) => queued.text.trim());
    if (count > 0) this.ctx.dispatch({ type: "queue_take", count, now: this.ctx.now() });
    this.told = 0;
    return messages;
  }

  /** Starts what waits, once nothing is running. */
  drainQueue(): void {
    if (this.busy() || this.ctx.state.phase === "crashed") return;
    const next = this.ctx.state.queue[0];
    if (next) {
      this.ctx.dispatch({ type: "queue_shift" });
      if (next.shell) void this.runShell(next.text.trim());
      else void this.sendPrompt(next.text, next.images);
      return;
    }
    // The person's messages first; then what the engine asked to run.
    const wake = this.wakes.shift();
    if (wake) void this.sendWake(wake.id);
  }

  sendPrompt(text: string, images: readonly PromptImage[] = []): Promise<void> {
    return this.runTurn(
      { type: "prompt_started", text, now: this.ctx.now() },
      (connection, sessionId) =>
        connection.prompt(
          sessionId,
          promptBlocks(text, images, this.ctx.knownFiles, this.ctx.state.cwd),
        ),
    );
  }

  /** Starts the turn the engine asked for. What it runs, and what it shows of it, is the engine's. */
  private sendWake(wakeId: string): Promise<void> {
    return this.runTurn(
      { type: "prompt_started", text: "", now: this.ctx.now(), echo: false },
      (connection, sessionId) => connection.prompt(sessionId, [], wakeId),
    );
  }

  private async runTurn(
    started: Action,
    send: (connection: EngineConnection, sessionId: string) => Promise<PromptOutcome>,
  ): Promise<void> {
    const connection = this.ctx.require();
    const sessionId = this.ctx.sessionId;
    if (!sessionId) return;
    const seq = (this.turnSeq += 1);
    this.ctx.dispatch(started);
    // What was queued before this turn began is read at its first step.
    this.told = 0;
    this.tellWaiting();
    try {
      const outcome = await send(connection, sessionId);
      if (seq !== this.turnSeq) return;
      this.dialogs.cancelAll();
      this.ctx.dispatch({
        type: "prompt_finished",
        stopReason: outcome.stopReason,
        error: outcome.error,
        now: this.ctx.now(),
      });
    } catch (error) {
      if (seq !== this.turnSeq || this.ctx.closing) return;
      // The engine went away mid-turn: its exit is reported on its own.
      if (connection.isClosed || this.ctx.state.phase === "crashed") return;
      this.dialogs.cancelAll();
      this.ctx.dispatch({ type: "prompt_failed", message: messageOf(error), now: this.ctx.now() });
    }
    this.drainQueue();
  }

  private async runShell(command: string): Promise<void> {
    const connection = this.ctx.require();
    const sessionId = this.ctx.sessionId;
    if (!sessionId) return;
    const key = this.ctx.nextId("sh");
    this.shellRunning = true;
    this.ctx.dispatch({ type: "shell_started", key, command });
    try {
      const result = await connection.shell(sessionId, command);
      if (result === undefined) {
        this.ctx.dispatch({
          type: "shell_finished",
          key,
          output: "",
          exitCode: null,
          error: "This engine cannot run shell commands for you",
        });
      } else {
        const error = result.timedOut ? "The command timed out" : null;
        this.ctx.dispatch({
          type: "shell_finished",
          key,
          output: capOutput(result.output),
          exitCode: result.exitCode,
          error: error && !result.output ? error : null,
        });
        if (error && result.output)
          this.ctx.dispatch({ type: "add_notice", severity: "warning", title: error });
      }
    } catch (error) {
      this.ctx.dispatch({
        type: "shell_finished",
        key,
        output: "",
        exitCode: null,
        error: messageOf(error),
      });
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
    if (!this.ctx.state.turn.running || !this.ctx.sessionId) return;
    this.ctx.dispatch({ type: "cancel_requested" });
    this.dialogs.cancelAll();
    void this.ctx.require().cancel(this.ctx.sessionId);
  }
}
