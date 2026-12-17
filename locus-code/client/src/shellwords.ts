// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * Splits a command line into argv the way a POSIX shell tokenises words,
 * without expansion: whitespace separates words, single quotes are literal,
 * double quotes allow backslash escapes of `"`, `\`, `$` and `` ` ``, and a
 * backslash outside quotes escapes the next character.
 */
export class ShellWordsError extends Error {}

const DOUBLE_QUOTE_ESCAPABLE = new Set(['"', "\\", "$", "`", "\n"]);

export function splitCommandLine(input: string): string[] {
  const words: string[] = [];
  let current = "";
  let inWord = false;
  let i = 0;
  const n = input.length;

  while (i < n) {
    const ch = input[i]!;
    if (ch === "'") {
      const end = input.indexOf("'", i + 1);
      if (end === -1) throw new ShellWordsError("unterminated single quote");
      current += input.slice(i + 1, end);
      inWord = true;
      i = end + 1;
    } else if (ch === '"') {
      i += 1;
      let closed = false;
      while (i < n) {
        const c = input[i]!;
        if (c === '"') {
          closed = true;
          i += 1;
          break;
        }
        if (c === "\\" && i + 1 < n && DOUBLE_QUOTE_ESCAPABLE.has(input[i + 1]!)) {
          if (input[i + 1] !== "\n") current += input[i + 1];
          i += 2;
        } else {
          current += c;
          i += 1;
        }
      }
      if (!closed) throw new ShellWordsError("unterminated double quote");
      inWord = true;
    } else if (ch === "\\") {
      if (i + 1 >= n) throw new ShellWordsError("trailing backslash");
      if (input[i + 1] !== "\n") {
        current += input[i + 1];
        inWord = true;
      }
      i += 2;
    } else if (ch === " " || ch === "\t" || ch === "\n" || ch === "\r") {
      if (inWord) {
        words.push(current);
        current = "";
        inWord = false;
      }
      i += 1;
    } else {
      current += ch;
      inWord = true;
      i += 1;
    }
  }
  if (inWord) words.push(current);
  return words;
}
