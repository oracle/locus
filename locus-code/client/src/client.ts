// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * One run of the client: the engine process, the connection to it, the
 * controller and the screen, from the moment the engine is started to the
 * moment the client leaves. Whatever way it leaves, the terminal is restored,
 * the session is closed and the engine process is terminated.
 */
import { render, type Instance } from "ink";
import { createElement } from "react";
import { EngineConnection } from "./acp/connection";
import { nodeMessageStream, withoutSecrets, type Trace } from "./acp/stream";
import { Controller } from "./app/controller";
import type { CliOptions } from "./args";
import {
  createDebugLog,
  debugLogPath,
  historyPath,
  spawnEngine,
  type DebugLog,
  type EngineProcess,
} from "./engine";
import { fileHistory } from "./input/history";
import { createPictureSource } from "./input/pictures";
import { sanitize } from "./render/text";
import { Suspender } from "./suspend";
import { restoreTerminal, safeJson, silenceConsole } from "./terminal";
import { App } from "./ui/App";
import { Interaction } from "./ui/interaction";
import { VERSION } from "./version";

const NAME = "locus";
/** Upper bound for the whole shutdown; the engine is killed when it is reached. */
const SHUTDOWN_LIMIT_MS = 5000;

function describeExit(code: number | null, signal: string | null): string {
  return signal ? `signal ${signal}` : `exit code ${code ?? "unknown"}`;
}

/**
 * What the client prints when it gives up: why, the last lines the engine
 * wrote to standard error, and where the debug log is.
 *
 * The reason can quote the engine, and the engine's lines can hold what a
 * command or a file put there. They are printed on the terminal the person
 * returns to, which obeys escape sequences, so both are made safe to print
 * the way everything drawn on the screen is.
 */
export function fatalReport(
  message: string,
  engineOutput: string,
  logPath: string | null,
): string[] {
  const lines = [`${NAME}: ${sanitize(message)}`];
  const output = sanitize(engineOutput);
  if (output) lines.push("", "Engine output:", ...output.split("\n").map((line) => `  ${line}`));
  if (logPath) lines.push("", `Debug log: ${logPath}`);
  return lines;
}

export class Client {
  private readonly log: DebugLog | null;
  private readonly engine: EngineProcess;
  private readonly controller: Controller;
  private readonly connection: EngineConnection;
  private readonly interaction: Interaction;
  private readonly suspender: Suspender;
  private instance: Instance | null = null;
  private leaving = false;
  private crashed = false;
  private finish: (code: number) => void = () => {};
  private readonly done: Promise<number>;

  constructor(
    private readonly options: CliOptions,
    private readonly engineArgv: string[],
    cwd: string,
  ) {
    const log = options.debug ? createDebugLog(debugLogPath(process.pid)) : null;
    this.log = log;
    log?.write("client", `${NAME} ${VERSION} engine=${safeJson(engineArgv)} cwd=${cwd}`);
    silenceConsole(log);
    const trace: Trace | undefined = log
      ? withoutSecrets((direction, payload) => {
          log.write(direction, safeJson(payload));
        })
      : undefined;

    this.engine = spawnEngine(
      engineArgv,
      cwd,
      log
        ? (line) => {
            log.write("stderr", line);
          }
        : undefined,
    );
    this.controller = new Controller({ cwd, clientVersion: VERSION });
    this.connection = new EngineConnection(
      nodeMessageStream(this.engine.stdout, this.engine.stdin, trace),
      this.controller.handlers,
      trace,
    );
    this.controller.attach(this.connection);
    this.done = new Promise<number>((resolveDone) => {
      this.finish = resolveDone;
    });
    this.suspender = new Suspender(
      () => this.leaving,
      (text) => {
        this.interaction.hint(text);
      },
    );
    this.interaction = new Interaction(this.controller, {
      history: fileHistory(historyPath(), cwd),
      onExit: () => void this.leave(this.crashed ? 1 : 0),
      onSuspend: () => void this.suspender.suspend(),
      pictures: createPictureSource(),
    });
  }

  /** Runs the screen until the client leaves. Resolves to the exit code. */
  run(): Promise<number> {
    this.watchEngine();
    this.installSignals();
    this.mount();
    this.openSession();
    return this.done;
  }

  /** Leaves the client: screen first, then the session, then the engine. */
  private async leave(code: number, lines: string[] = []): Promise<void> {
    if (this.leaving) return;
    this.leaving = true;
    const limit = setTimeout(() => {
      this.engine.killNow();
      this.finish(code);
    }, SHUTDOWN_LIMIT_MS);
    await this.closeScreen();
    restoreTerminal();
    for (const line of lines) process.stderr.write(`${line}\n`);
    // What the engine says as the session ends is its text, not the client's.
    for (const line of await this.controller.shutdown())
      process.stderr.write(`${sanitize(line)}\n`);
    try {
      this.connection.close();
    } catch {
      // Already closed.
    }
    await this.engine.stop();
    clearTimeout(limit);
    this.finish(code);
  }

  /**
   * What is still running is closed where it stands, so the rows of a turn
   * that is cut stay on the last screen; then the live area goes.
   */
  private async closeScreen(): Promise<void> {
    try {
      this.controller.settleForExit();
      this.interaction.close();
      const instance = this.instance;
      if (instance) {
        // The store tells the view on the next turn of the event loop.
        await new Promise((r) => setImmediate(r));
        await new Promise((r) => setImmediate(r));
        await Promise.race([
          instance.waitUntilRenderFlush(),
          new Promise((r) => setTimeout(r, 200)),
        ]).catch(() => {});
        instance.unmount();
      }
    } catch {
      // The terminal is restored by the caller in any case.
    }
  }

  /** A failure the screen cannot recover from: leave and say why. */
  private fatal(message: string): void {
    const lines = fatalReport(message, this.engine.stderrTail(), this.log?.path ?? null);
    void this.leave(1, lines);
  }

  /** The engine going away: fatal before a session is open, a crash on the screen after. */
  private watchEngine(): void {
    void this.engine.exited.then((exit) => {
      if (this.leaving) return;
      if (exit.spawnError) {
        this.fatal(`cannot start the engine (${this.engineArgv[0]}): ${exit.spawnError.message}`);
      } else if (this.controller.getState().phase === "starting") {
        this.fatal(
          `the engine stopped before it was ready (${describeExit(exit.code, exit.signal)})`,
        );
      } else {
        this.crashed = true;
        this.controller.engineExited(exit.code, exit.signal, this.engine.stderrTail());
      }
    });
  }

  private installSignals(): void {
    for (const [signal, code] of [
      ["SIGINT", 130],
      ["SIGTERM", 143],
      ["SIGHUP", 129],
    ] as const) {
      process.on(signal, () => void this.leave(code));
    }
    this.suspender.install();
    // Node starts its inspector on SIGUSR1 and prints over the screen. The
    // launcher switches that off where Node can; a listener does it everywhere.
    process.on("SIGUSR1", () => {});
    process.on("exit", () => {
      this.engine.killNow();
      restoreTerminal();
    });
    process.on("uncaughtException", (error) => {
      this.log?.write("client", `uncaught: ${error.stack ?? error.message}`);
      this.fatal(`unexpected error: ${error.message}`);
    });
    process.on("unhandledRejection", (reason) => {
      this.log?.write(
        "client",
        `unhandled rejection: ${reason instanceof Error ? (reason.stack ?? reason.message) : String(reason)}`,
      );
    });
  }

  private mount(): void {
    const { controller, interaction } = this;
    this.instance = render(
      createElement(App, {
        controller,
        interaction,
        onTerminalControl: (release) => {
          this.suspender.setRelease(release);
        },
      }),
      {
        exitOnCtrlC: false,
        patchConsole: false,
        maxFps: 30,
        // Only the rows that changed are written again. Without it every
        // frame erases the rows under the transcript and writes them back,
        // the prompt among them. A terminal that shows a frame before it is
        // whole (tmux hands it on a piece at a time) shows the erased rows:
        // the prompt flashes for as long as the agent works.
        incrementalRendering: true,
        kittyKeyboard: { mode: "auto", flags: ["disambiguateEscapeCodes"] },
      },
    );
  }

  private openSession(): void {
    const { options, engine } = this;
    this.controller
      .start({
        resume: options.resume,
        continueLast: options.continueLast,
        model: options.model,
        mode: options.mode,
        prompt: options.prompt || undefined,
        notice: options.notice ?? undefined,
      })
      .catch(async (error: unknown) => {
        // A closed pipe is seen before the exit of the process behind it: give
        // the exit a moment, its report says more than "connection closed".
        await Promise.race([engine.exited, new Promise((resolve) => setTimeout(resolve, 500))]);
        if (this.leaving || engine.hasExited()) return;
        this.fatal(
          `could not open a session: ${error instanceof Error ? error.message : String(error)}`,
        );
      });
  }
}
