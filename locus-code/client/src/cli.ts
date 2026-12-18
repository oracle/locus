// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * Entry point of the Locus Code terminal client: parses the command line,
 * starts the engine process, connects to it over ACP and runs the screen.
 * Whatever way the client leaves, the terminal is restored, the session is
 * closed and the engine process is terminated.
 */
import { spawnSync } from "node:child_process";
import { statSync } from "node:fs";
import { resolve } from "node:path";
import { createElement } from "react";
import { render, type Instance } from "ink";
import { EngineConnection } from "./acp/connection";
import { nodeMessageStream, withoutSecrets, type Trace } from "./acp/stream";
import { Controller } from "./app/controller";
import { parseArgs, USAGE, UsageError, type CliOptions } from "./args";
import { createDebugLog, debugLogPath, historyPath, spawnEngine, type DebugLog, type EngineProcess } from "./engine";
import { fileHistory } from "./input/history";
import { createPictureSource } from "./input/pictures";
import { ShellWordsError, splitCommandLine } from "./shellwords";
import { App, type ReleaseTerminal } from "./ui/App";
import { Interaction } from "./ui/interaction";
import { VERSION } from "./version";

const NAME = "locus-code";
/** Upper bound for the whole shutdown; the engine is killed when it is reached. */
const SHUTDOWN_LIMIT_MS = 5000;
/**
 * After asking to be stopped, how long before the client concludes that it
 * was not: without job control the system discards the stop.
 */
const SUSPEND_FALLBACK_MS = 100;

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
  const trace: Trace | undefined = log ? withoutSecrets((direction, payload) => log.write(direction, safeJson(payload))) : undefined;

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
      // What is still running is closed where it stands, so the rows of a
      // turn that is cut stay on the last screen; then the live area goes.
      controller.settleForExit();
      interaction.close();
      if (instance) {
        // The store tells the view on the next turn of the event loop.
        await new Promise((r) => setImmediate(r));
        await new Promise((r) => setImmediate(r));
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

  // Suspending: Ctrl+Z, or SIGTSTP from outside. The terminal goes back to the
  // shell in the state the shell expects, then the whole process group (the
  // engine and what it runs included) is stopped, as the terminal would have
  // done in line mode. SIGCONT (`fg`) takes the terminal again and redraws.
  let releaseTerminal: ReleaseTerminal | null = null;
  let held: { resume(): Promise<void> } | null = null;
  let releasing = false;
  let continued = false;
  let takenBackAt = 0;
  const onStopSignal = (): void => void suspend();

  const takeBack = async (): Promise<void> => {
    const handle = held;
    if (!handle) return;
    held = null;
    takenBackAt = Date.now();
    if (!process.listeners("SIGTSTP").includes(onStopSignal)) process.on("SIGTSTP", onStopSignal);
    await handle.resume().catch(() => {});
  };

  const suspend = async (): Promise<void> => {
    if (leaving || held || releasing || !releaseTerminal) return;
    releasing = true;
    try {
      held = await releaseTerminal();
    } catch {
      return;
    } finally {
      releasing = false;
    }
    continued = false;
    // With no listener the signal has its default action again: it stops the process.
    process.removeListener("SIGTSTP", onStopSignal);
    try {
      process.kill(0, "SIGTSTP");
    } catch {
      // Not stopped: the terminal is taken back below.
    }
    // Execution goes on from here once the shell continues the process. If
    // the stop was discarded (no shell with job control above the client),
    // nothing will: take the terminal back and say so. The check runs after
    // pending signals, so a real SIGCONT is seen first.
    setTimeout(() => {
      setImmediate(() => {
        const discarded = !continued;
        void takeBack().then(() => {
          if (discarded && !leaving) interaction.hint("Cannot suspend here: no shell to return to");
        });
      });
    }, SUSPEND_FALLBACK_MS);
  };

  const interaction = new Interaction(controller, {
    history: fileHistory(historyPath(), cwd),
    onExit: () => void leave(crashed ? 1 : 0),
    onSuspend: () => void suspend(),
    pictures: createPictureSource(),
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
  process.on("SIGTSTP", onStopSignal);
  process.on("SIGCONT", () => {
    continued = true;
    if (leaving) return;
    if (held) {
      void takeBack();
    } else if (releaseTerminal && Date.now() - takenBackAt > 1000) {
      // Stopped and continued by other means (SIGSTOP): the shell had the
      // terminal in between. Take it again, in raw mode, and redraw.
      void releaseTerminal()
        .then((handle) => handle.resume())
        .catch(() => {});
    }
  });
  // Node starts its inspector on SIGUSR1 and prints over the screen. The
  // launcher switches that off where Node can; a listener does it everywhere.
  process.on("SIGUSR1", () => {});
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

  const onTerminalControl = (release: ReleaseTerminal | null): void => {
    releaseTerminal = release;
  };
  instance = render(createElement(App, { controller, interaction, onTerminalControl }), {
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
  atExit = options.atExit;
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

/** Runs the launcher's closing command on the restored terminal. Its result does not change the exit code. */
function runAtExit(commandLine: string | null): void {
  if (!commandLine) return;
  try {
    const argv = splitCommandLine(commandLine);
    if (argv.length === 0) return;
    restoreTerminal();
    spawnSync(argv[0]!, argv.slice(1), { stdio: "inherit", timeout: 60_000 });
  } catch {
    // What it would have said is lost; the session itself ended well.
  }
}

let atExit: string | null = null;

main().then(
  (code) => {
    runAtExit(atExit);
    process.exit(code);
  },
  (error: unknown) => {
    restoreTerminal();
    process.stderr.write(`${NAME}: ${error instanceof Error ? (error.stack ?? error.message) : String(error)}\n`);
    process.exit(1);
  },
);
