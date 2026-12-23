// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * The engine child process: started without a shell, stdio as pipes. Standard
 * error is the engine's log; the last lines are kept to explain a crash.
 */
import { spawn, type ChildProcess } from "node:child_process";
import { appendFileSync, mkdirSync } from "node:fs";
import { homedir } from "node:os";
import { dirname, join } from "node:path";
import { StringDecoder } from "node:string_decoder";

export const STDERR_TAIL_LINES = 200;
/** How long the engine gets to leave by itself before it is killed. */
export const KILL_GRACE_MS = 2000;

export interface EngineExit {
  code: number | null;
  signal: NodeJS.Signals | null;
  /** Set when the process could not be started at all. */
  spawnError: Error | null;
}

export interface EngineProcess {
  readonly child: ChildProcess;
  readonly stdin: NodeJS.WritableStream;
  readonly stdout: NodeJS.ReadableStream;
  /** Resolves when the process has exited (or failed to start). */
  readonly exited: Promise<EngineExit>;
  /** The last lines the engine wrote to standard error. */
  stderrTail(): string;
  hasExited(): boolean;
  /**
   * Closes the engine's input and asks it to stop, then kills it after two
   * seconds. Resolves when the process is gone. The request is SIGTERM; on
   * Windows, which has none, the closed input is the request.
   */
  stop(): Promise<void>;
  /** SIGKILL right now, synchronously: the last resort when the client exits. */
  killNow(): void;
}

export function spawnEngine(
  argv: readonly string[],
  cwd: string,
  onStderrLine?: (line: string) => void,
  platform: NodeJS.Platform = process.platform,
): EngineProcess {
  const [command, ...args] = argv;
  if (!command) throw new Error("the engine command is empty");
  const child = spawn(command, args, { cwd, stdio: ["pipe", "pipe", "pipe"], env: process.env });

  const tail: string[] = [];
  const decoder = new StringDecoder("utf8");
  let partial = "";
  const pushLine = (line: string): void => {
    tail.push(line);
    if (tail.length > STDERR_TAIL_LINES) tail.splice(0, tail.length - STDERR_TAIL_LINES);
    onStderrLine?.(line);
  };
  child.stderr.on("data", (chunk: Buffer) => {
    partial += decoder.write(chunk);
    const lines = partial.split("\n");
    partial = lines.pop() ?? "";
    for (const line of lines) pushLine(line.replace(/\r$/, ""));
  });
  // A closed pipe must not take the client down with an unhandled error event.
  child.stdin.on("error", () => {});
  child.stdout.on("error", () => {});
  child.stderr.on("error", () => {});

  let exit: EngineExit | null = null;
  const exited = new Promise<EngineExit>((resolve) => {
    const settle = (value: EngineExit): void => {
      if (exit) return;
      if (partial !== "") {
        pushLine(partial);
        partial = "";
      }
      exit = value;
      resolve(value);
    };
    child.once("error", (error) => {
      settle({ code: null, signal: null, spawnError: error });
    });
    child.once("exit", (code, signal) => {
      settle({ code, signal, spawnError: null });
    });
  });

  return {
    child,
    stdin: child.stdin,
    stdout: child.stdout,
    exited,
    stderrTail: () => tail.join("\n"),
    hasExited: () => exit !== null,
    async stop(): Promise<void> {
      if (exit) return;
      try {
        child.stdin.end();
      } catch {
        // Already closed.
      }
      // On Windows `kill` ends the process at once, whatever the signal: the
      // engine would not close its sessions or stop the commands they run. It
      // leaves by itself when its input ends, so there it is given the time.
      if (platform !== "win32") child.kill("SIGTERM");
      const timer = setTimeout(() => {
        if (!exit) child.kill("SIGKILL");
      }, KILL_GRACE_MS);
      await exited;
      clearTimeout(timer);
    },
    killNow(): void {
      if (!exit) {
        try {
          child.kill("SIGKILL");
        } catch {
          // Nothing left to kill.
        }
      }
    },
  };
}

/**
 * Where Locus Code keeps its own files: `~/.locus`, or `$LOCUS_CODE_HOME` when
 * that is set. The engine uses the same rule, so one variable moves every
 * file the product writes.
 */
export function productHome(env: Record<string, string | undefined> = process.env): string {
  const override = env["LOCUS_CODE_HOME"];
  if (!override) return join(homedir(), ".locus");
  if (override === "~") return homedir();
  // `~\x` is how the same folder is written on Windows.
  return /^~[\\/]/.test(override) ? join(homedir(), override.slice(2)) : override;
}

/** The `--debug` log of this client process: `<home>/logs/client-<pid>.log`. */
export function debugLogPath(
  pid: number,
  env: Record<string, string | undefined> = process.env,
): string {
  return join(productHome(env), "logs", `client-${pid}.log`);
}

/** The prompt history, shared by all projects: `<home>/history.jsonl`. */
export function historyPath(env: Record<string, string | undefined> = process.env): string {
  return join(productHome(env), "history.jsonl");
}

export interface DebugLog {
  readonly path: string;
  write(kind: string, text: string): void;
}

/** The `--debug` log: engine stderr and every JSON-RPC message, one per line. */
export function createDebugLog(path: string): DebugLog {
  let ready = false;
  return {
    path,
    write(kind: string, text: string): void {
      try {
        if (!ready) {
          mkdirSync(dirname(path), { recursive: true });
          ready = true;
        }
        appendFileSync(path, `${new Date().toISOString()} ${kind} ${text}\n`, { mode: 0o600 });
      } catch {
        // Logging is best effort.
      }
    },
  };
}
