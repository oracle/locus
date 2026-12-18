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
  debug: boolean;
  version: boolean;
  help: boolean;
}

export class UsageError extends Error {}

export const USAGE = `Usage: locus-code [prompt...] --engine "<command line>" [options]

Options:
  --engine <cmd>        Engine command line (or env LOCUS_CODE_ENGINE)
  --cwd <dir>           Workspace directory (default: current directory)
  --model <id>          Model to select when the session opens
  --mode <id>           Mode to select: default, accept-edits, plan, auto
  --resume [id]         Resume a session: pick from a list, or load <id>
  --continue            Resume the newest session of this directory
  --at-exit <cmd>       Command line to run after the session has closed
  --debug               Log engine stderr and JSON-RPC to ~/.locus/logs
  --version             Print the client version
  --help                Show this help
`;

const VALUE_OPTIONS = new Set(["--engine", "--cwd", "--model", "--mode", "--at-exit"]);

export function parseArgs(argv: readonly string[], env: Record<string, string | undefined> = {}): CliOptions {
  const options: CliOptions = {
    prompt: "",
    engine: null,
    cwd: null,
    model: null,
    mode: null,
    resume: false,
    continueLast: false,
    atExit: null,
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
    const eq = arg.startsWith("--") ? arg.indexOf("=") : -1;
    const name = eq === -1 ? arg : arg.slice(0, eq);
    const inline = eq === -1 ? null : arg.slice(eq + 1);

    if (VALUE_OPTIONS.has(name)) {
      let value = inline;
      if (value === null) {
        if (i >= argv.length) throw new UsageError(`${name} needs a value`);
        value = argv[i]!;
        i += 1;
      }
      if (value === "") throw new UsageError(`${name} needs a value`);
      if (name === "--engine") options.engine = value;
      else if (name === "--cwd") options.cwd = value;
      else if (name === "--model") options.model = value;
      else if (name === "--at-exit") options.atExit = value;
      else options.mode = value;
      continue;
    }
    if (name === "--resume" || name === "-r") {
      if (inline !== null) {
        options.resume = inline === "" ? true : inline;
      } else if (i < argv.length && !argv[i]!.startsWith("-")) {
        options.resume = argv[i]!;
        i += 1;
      } else {
        options.resume = true;
      }
      continue;
    }
    if (inline !== null) throw new UsageError(`${name} does not take a value`);
    if (name === "--continue" || name === "-c") options.continueLast = true;
    else if (name === "--debug") options.debug = true;
    else if (name === "--version" || name === "-v") options.version = true;
    else if (name === "--help" || name === "-h") options.help = true;
    else throw new UsageError(`unknown option: ${arg}`);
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
