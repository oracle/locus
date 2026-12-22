// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * The terminal as the shell expects it back, and the console kept off the
 * screen while the client draws on it.
 */

import type { DebugLog } from "./engine";

/** Keeps stray `console` output (the ACP library logs there) off the screen. */
export function silenceConsole(log: DebugLog | null): void {
  const sink = (...args: unknown[]): void => {
    log?.write(
      "console",
      args
        .map((arg) =>
          arg instanceof Error
            ? (arg.stack ?? arg.message)
            : typeof arg === "string"
              ? arg
              : safeJson(arg),
        )
        .join(" "),
    );
  };
  /* eslint-disable no-console -- the one place that owns the console: it is taken off the screen */
  console.log = sink;
  console.info = sink;
  console.warn = sink;
  console.error = sink;
  console.debug = sink;
  /* eslint-enable no-console */
}

export function safeJson(value: unknown): string {
  try {
    // Undefined for a value JSON has no form for, whatever the declared type says.
    const json = JSON.stringify(value) as string | undefined;
    return json ?? String(value);
  } catch {
    return String(value);
  }
}

/**
 * Why the interface cannot start here. The window of Git Bash on Windows
 * (mintty) hands a program pipes where a console is expected, so the answer
 * names what works there.
 */
export function noTerminal(platform: NodeJS.Platform = process.platform): string {
  const needed = "an interactive terminal is needed: standard input and output must be a TTY";
  if (platform !== "win32") return needed;
  return `${needed}. On Windows, start it in Windows Terminal, PowerShell or cmd; in the Git Bash window, as \`winpty locus\``;
}

let terminalRestored = false;

export function restoreTerminal(): void {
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
