// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * Whether this machine has a font that draws a character. A terminal borrows
 * a character its own font lacks from any installed font, so one font with
 * it is enough; a colour emoji font does not count, since it draws the
 * character as a picture two cells wide. Only fontconfig is asked, and only where the terminal is on
 * this machine: over SSH and under WSL the fonts are somewhere else.
 */

import { spawnSync } from "node:child_process";

/** Milliseconds fontconfig may take to answer about one character. */
const PATIENCE = 400;

export type ListFonts = (pattern: string) => string | null;

function fcList(pattern: string): string | null {
  try {
    const ran = spawnSync("fc-list", [pattern, "family"], {
      encoding: "utf8",
      timeout: PATIENCE,
      stdio: ["ignore", "pipe", "ignore"],
    });
    return ran.status === 0 && !ran.error ? ran.stdout : null;
  } catch {
    return null;
  }
}

/** True or false where fontconfig answers for this terminal; null where nothing is known. */
export function fontDraws(
  glyph: string,
  env: Record<string, string | undefined> = process.env,
  platform: string = process.platform,
  list: ListFonts = fcList,
): boolean | null {
  if (platform !== "linux" && platform !== "freebsd" && platform !== "openbsd") return null;
  if (env["SSH_CONNECTION"] || env["SSH_TTY"] || env["WSL_DISTRO_NAME"]) return null;
  const code = glyph.codePointAt(0);
  if (code === undefined) return null;
  const found = list(`:charset=${code.toString(16)}`);
  if (found === null) return null;
  return found.split("\n").some((family) => family.trim() !== "" && !/emoji/i.test(family));
}
