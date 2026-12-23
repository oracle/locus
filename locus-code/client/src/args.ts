// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/** Command-line options of the client. Parsing is pure: no I/O, no exit. */
export interface CliOptions {
  /** Positional words joined with spaces: the first prompt, if any. */
  prompt: string;
  /** Engine command line (from `--engine` or `LOCUS_CODE_ENGINE`). */
  engine: string | null;
  cwd: string | null;
  model: string | null;
  mode: string | null;
  /** `true` opens the picker, a string loads that session. */
  resume: boolean | string;
  continueLast: boolean;
  /** A command line to run once the session and the engine are closed. */
  atExit: string | null;
  /** A line shown when the session opens: a newer release, say. */
  notice: string | null;
  debug: boolean;
  version: boolean;
  help: boolean;
}

export class UsageError extends Error {}

export const USAGE = `Usage: locus [prompt...] --engine "<command line>" [options]

Options:
  --engine <cmd>        Engine command line (or env LOCUS_CODE_ENGINE)
  --cwd <dir>           Workspace directory (default: current directory)
  --model <id>          Model to select when the session opens
  --mode <id>           Mode to select: default, accept-edits, plan, auto, bypass
  --resume [id]         Resume a session: pick from a list, or load <id>
  --continue            Resume the newest session of this directory
  --at-exit <cmd>       Command line to run after the session has closed
  --notice <text>       A line to show when the session opens
  --debug               Log engine stderr and JSON-RPC to ~/.locus/logs
  --version             Print the client version
  --help                Show this help
`;

/** The options that take a value, and the field each one sets. */
const VALUE_OPTIONS = new Map<string, "engine" | "cwd" | "model" | "mode" | "atExit" | "notice">([
  ["--engine", "engine"],
  ["--cwd", "cwd"],
  ["--model", "model"],
  ["--mode", "mode"],
  ["--at-exit", "atExit"],
  ["--notice", "notice"],
]);

/** The options that are on or off, and the field each one sets. */
const FLAGS = new Map<string, "continueLast" | "debug" | "version" | "help">([
  ["--continue", "continueLast"],
  ["-c", "continueLast"],
  ["--debug", "debug"],
  ["--version", "version"],
  ["-v", "version"],
  ["--help", "help"],
  ["-h", "help"],
]);

/** The value of an option that needs one: what follows `=`, or the next argument. */
function valueOf(
  name: string,
  inline: string | null,
  argv: readonly string[],
  next: number,
): { value: string; next: number } {
  let value = inline;
  let after = next;
  if (value === null) {
    if (next >= argv.length) throw new UsageError(`${name} needs a value`);
    value = argv[next]!;
    after = next + 1;
  }
  if (value === "") throw new UsageError(`${name} needs a value`);
  return { value, next: after };
}

/** `--resume`, `--resume=<id>`, or `--resume <id>` when the next argument is not an option. */
function resumeOf(
  inline: string | null,
  argv: readonly string[],
  next: number,
): { resume: boolean | string; next: number } {
  if (inline !== null) return { resume: inline === "" ? true : inline, next };
  const following = argv[next];
  if (following !== undefined && !following.startsWith("-"))
    return { resume: following, next: next + 1 };
  return { resume: true, next };
}

/** Reads the option `arg` into `options`. Returns the index of the argument to read next. */
function applyOption(
  options: CliOptions,
  arg: string,
  argv: readonly string[],
  next: number,
): number {
  const eq = arg.startsWith("--") ? arg.indexOf("=") : -1;
  const name = eq === -1 ? arg : arg.slice(0, eq);
  const inline = eq === -1 ? null : arg.slice(eq + 1);

  const field = VALUE_OPTIONS.get(name);
  if (field) {
    const taken = valueOf(name, inline, argv, next);
    options[field] = taken.value;
    return taken.next;
  }
  if (name === "--resume" || name === "-r") {
    const taken = resumeOf(inline, argv, next);
    options.resume = taken.resume;
    return taken.next;
  }
  if (inline !== null) throw new UsageError(`${name} does not take a value`);
  const flag = FLAGS.get(name);
  if (!flag) throw new UsageError(`unknown option: ${arg}`);
  options[flag] = true;
  return next;
}

export function parseArgs(
  argv: readonly string[],
  env: Record<string, string | undefined> = {},
): CliOptions {
  const options: CliOptions = {
    prompt: "",
    engine: null,
    cwd: null,
    model: null,
    mode: null,
    resume: false,
    continueLast: false,
    atExit: null,
    notice: null,
    debug: false,
    version: false,
    help: false,
  };
  const words: string[] = [];
  let i = 0;
  let positionalOnly = false;

  while (i < argv.length) {
    const arg = argv[i]!;
    i += 1;
    if (positionalOnly || !arg.startsWith("-") || arg === "-") {
      words.push(arg);
      continue;
    }
    if (arg === "--") {
      positionalOnly = true;
      continue;
    }
    i = applyOption(options, arg, argv, i);
  }

  if (options.engine === null) {
    const fromEnv = env["LOCUS_CODE_ENGINE"];
    if (fromEnv && fromEnv.trim() !== "") options.engine = fromEnv;
  }
  if (options.resume !== false && options.continueLast) {
    throw new UsageError("--resume and --continue cannot be combined");
  }
  options.prompt = words.join(" ").trim();
  return options;
}
