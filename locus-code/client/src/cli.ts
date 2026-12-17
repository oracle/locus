// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * Entry point of the Locus Code terminal client: parses the command line,
 * starts the engine process, connects to it over ACP and runs the screen.
 * Whatever way the client leaves, the terminal is restored, the session is
 * closed and the engine process is terminated.
 */
import { statSync } from "node:fs";
import { resolve } from "node:path";
import { createElement } from "react";
import { render, type Instance } from "ink";
import { EngineConnection } from "./acp/connection";
import { nodeMessageStream, type Trace } from "./acp/stream";
import { Controller } from "./app/controller";
import { parseArgs, USAGE, UsageError, type CliOptions } from "./args";
import { createDebugLog, debugLogPath, historyPath, spawnEngine, type DebugLog, type EngineProcess } from "./engine";
import { fileHistory } from "./input/history";
import { ShellWordsError, splitCommandLine } from "./shellwords";
import { App } from "./ui/App";
import { Interaction } from "./ui/interaction";
import { VERSION } from "./version";

const NAME = "locus-code";
/** Upper bound for the whole shutdown; the engine is killed when it is reached. */
const SHUTDOWN_LIMIT_MS = 5000;

function fail(message: string): number {
  process.stderr.write(`${NAME}: ${message}\n`);
  return 2;
}

function isDirectory(path: string): boolean {
  try {
    return statSync(path).isDirectory();
  } catch {
    return false;
  }
}

/** Keeps stray `console` output (the ACP library logs there) off the screen. */
function silenceConsole(log: DebugLog | null): void {
  const sink = (...args: unknown[]): void => {
    log?.write("console", args.map((arg) => (arg instanceof Error ? (arg.stack ?? arg.message) : typeof arg === "string" ? arg : safeJson(arg))).join(" "));
  };
  console.log = sink;
  console.info = sink;
  console.warn = sink;
  console.error = sink;
  console.debug = sink;
}

function safeJson(value: unknown): string {
  try {
    return JSON.stringify(value) ?? String(value);
  } catch {
    return String(value);
  }
}

function describeExit(code: number | null, signal: string | null): string {
  return signal ? `signal ${signal}` : `exit code ${code ?? "unknown"}`;
}

async function run(options: CliOptions, engineArgv: string[], cwd: string): Promise<number> {
  const log = options.debug ? createDebugLog(debugLogPath(process.pid)) : null;
  log?.write("client", `${NAME} ${VERSION} engine=${safeJson(engineArgv)} cwd=${cwd}`);
  silenceConsole(log);
  const trace: Trace | undefined = log ? (direction, payload) => log.write(direction, safeJson(payload)) : undefined;

  const engine: EngineProcess = spawnEngine(engineArgv, cwd, log ? (line) => log.write("stderr", line) : undefined);
  const controller = new Controller({ cwd, clientVersion: VERSION });
  const connection = new EngineConnection(nodeMessageStream(engine.stdout, engine.stdin, trace), controller.handlers, trace);
  controller.attach(connection);

  let instance: Instance | null = null;
  let leaving = false;
  let crashed = false;
  let finish: (code: number) => void = () => {};
  const done = new Promise<number>((resolveDone) => {
    finish = resolveDone;
  });

  /** Leaves the client: screen first, then the session, then the engine. */
  const leave = async (code: number, lines: string[] = []): Promise<void> => {
    if (leaving) return;
    leaving = true;
    const limit = setTimeout(() => {
      engine.killNow();
      finish(code);
    }, SHUTDOWN_LIMIT_MS);
    try {
      interaction.close();
      if (instance) {
        await Promise.race([instance.waitUntilRenderFlush(), new Promise((r) => setTimeout(r, 200))]).catch(() => {});
        instance.unmount();
      }
    } catch {
      // The terminal is restored below in any case.
    }
    restoreTerminal();
    for (const line of lines) process.stderr.write(`${line}\n`);
    await controller.shutdown();
    try {
      connection.close();
    } catch {
      // Already closed.
    }
    await engine.stop();
    clearTimeout(limit);
    finish(code);
  };

  const interaction = new Interaction(controller, {
    history: fileHistory(historyPath(), cwd),
    onExit: () => void leave(crashed ? 1 : 0),
  });

  /** A failure the screen cannot recover from: leave and say why. */
  const fatal = (message: string): void => {
    const tail = engine.stderrTail();
    const lines = [`${NAME}: ${message}`];
    if (tail) lines.push("", "Engine output:", ...tail.split("\n").map((line) => `  ${line}`));
    if (log) lines.push("", `Debug log: ${log.path}`);
    void leave(1, lines);
  };

  void engine.exited.then((exit) => {
    if (leaving) return;
    if (exit.spawnError) {
      fatal(`cannot start the engine (${engineArgv[0]}): ${exit.spawnError.message}`);
    } else if (controller.getState().phase === "starting") {
      fatal(`the engine stopped before it was ready (${describeExit(exit.code, exit.signal)})`);
    } else {
      crashed = true;
      controller.engineExited(exit.code, exit.signal, engine.stderrTail());
    }
  });

  for (const [signal, code] of [
    ["SIGINT", 130],
    ["SIGTERM", 143],
    ["SIGHUP", 129],
  ] as const) {
    process.on(signal, () => void leave(code));
  }
  process.on("exit", () => {
    engine.killNow();
    restoreTerminal();
  });
  process.on("uncaughtException", (error) => {
    log?.write("client", `uncaught: ${error.stack ?? error.message}`);
    fatal(`unexpected error: ${error.message}`);
  });
  process.on("unhandledRejection", (reason) => {
    log?.write("client", `unhandled rejection: ${reason instanceof Error ? (reason.stack ?? reason.message) : String(reason)}`);
  });

  instance = render(createElement(App, { controller, interaction }), {
    exitOnCtrlC: false,
    patchConsole: false,
    maxFps: 30,
    kittyKeyboard: { mode: "auto", flags: ["disambiguateEscapeCodes"] },
  });

  controller
    .start({
      resume: options.resume,
      continueLast: options.continueLast,
      model: options.model,
      mode: options.mode,
      prompt: options.prompt || undefined,
    })
    .catch(async (error: unknown) => {
      // A closed pipe is seen before the exit of the process behind it: give
      // the exit a moment, its report says more than "connection closed".
      await Promise.race([engine.exited, new Promise((resolve) => setTimeout(resolve, 500))]);
      if (leaving || engine.hasExited()) return;
      fatal(`could not open a session: ${error instanceof Error ? error.message : String(error)}`);
    });

  return done;
}

let terminalRestored = false;
function restoreTerminal(): void {
  if (terminalRestored) return;
  terminalRestored = true;
  try {
    if (process.stdin.isTTY && process.stdin.isRaw) process.stdin.setRawMode(false);
  } catch {
    // Not a terminal any more.
  }
  // Bracketed paste off, cursor shown: harmless when they already are.
  if (process.stdout.isTTY) process.stdout.write("\u001b[?2004l\u001b[?25h");
}

async function main(): Promise<number> {
  let options: CliOptions;
  try {
    options = parseArgs(process.argv.slice(2), process.env);
  } catch (error) {
    if (error instanceof UsageError) {
      process.stderr.write(`${NAME}: ${error.message}\n\n${USAGE}`);
      return 2;
    }
    throw error;
  }
  if (options.help) {
    process.stdout.write(USAGE);
    return 0;
  }
  if (options.version) {
    process.stdout.write(`${VERSION}\n`);
    return 0;
  }
  if (!options.engine) {
    return fail('no engine to talk to: pass --engine "<command line>" or set LOCUS_CODE_ENGINE');
  }
  let engineArgv: string[];
  try {
    engineArgv = splitCommandLine(options.engine);
  } catch (error) {
    if (error instanceof ShellWordsError) return fail(`cannot read the engine command line: ${error.message}`);
    throw error;
  }
  if (engineArgv.length === 0) return fail("the engine command line is empty");
  const cwd = resolve(options.cwd ?? process.cwd());
  if (!isDirectory(cwd)) return fail(`not a directory: ${cwd}`);
  if (!process.stdin.isTTY || !process.stdout.isTTY) {
    return fail("an interactive terminal is needed: standard input and output must be a TTY");
  }
  return run(options, engineArgv, cwd);
}

main().then(
  (code) => process.exit(code),
  (error: unknown) => {
    restoreTerminal();
    process.stderr.write(`${NAME}: ${error instanceof Error ? (error.stack ?? error.message) : String(error)}\n`);
    process.exit(1);
  },
);
