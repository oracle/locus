// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * Entry point of the Locus Code terminal client: parses the command line,
 * checks what it was given, and runs the client (`client.ts`) on it.
 */

import { spawnSync } from "node:child_process";
import { statSync } from "node:fs";
import { resolve } from "node:path";
import { parseArgs, USAGE, UsageError, type CliOptions } from "./args";
import { Client } from "./client";
import { fontDraws } from "./fonts";
import { ShellWordsError, splitCommandLine } from "./input/shellwords";
import { fitGlyphs } from "./render/theme";
import { noTerminal, restoreTerminal } from "./terminal";
import { VERSION } from "./version";

const NAME = "locus";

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
    if (error instanceof ShellWordsError)
      return fail(`cannot read the engine command line: ${error.message}`);
    throw error;
  }
  if (engineArgv.length === 0) return fail("the engine command line is empty");
  const cwd = resolve(options.cwd ?? process.cwd());
  if (!isDirectory(cwd)) return fail(`not a directory: ${cwd}`);
  if (!process.stdin.isTTY || !process.stdout.isTTY) return fail(noTerminal());
  fitGlyphs(process.env, (glyph) => fontDraws(glyph));
  return new Client(options, engineArgv, cwd).run();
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
    process.stderr.write(
      `${NAME}: ${error instanceof Error ? (error.stack ?? error.message) : String(error)}\n`,
    );
    process.exit(1);
  },
);
