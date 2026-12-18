// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * File mentions in the composer: how a name is written after `@`, how the
 * mention under the cursor is found, and how mentions are read back out of a
 * prompt. Writing and reading agree, so a completed name always resolves to
 * the file it was completed from.
 */

/**
 * A file name as it is written after `@`. A plain name goes in as it is; one
 * with a space, a quote or a backslash is wrapped in double quotes, with `\`
 * before a quote or a backslash, so the whole name reads back as one mention.
 */
export function quoteMention(name: string): string {
  if (!/[\s"\\]/.test(name)) return name;
  return `"${name.replace(/[\\"]/g, "\\$&")}"`;
}

/** Reads a quoted mention body back: the inverse of the escaping in `quoteMention`. */
export function unquoteMention(body: string): string {
  return body.replace(/\\(.)/gs, "$1");
}

/**
 * Mentions in a prompt: `@name` up to the next space, or `@"a name"` in
 * quotes. Group 2 is the quoted body (still escaped), group 3 the plain name.
 */
export const MENTION_PATTERN = /(^|\s)@(?:"((?:[^"\\]|\\.)*)"|([^\s"][^\s]*))/gs;

/**
 * The mention under the cursor: its start (at the `@`) and the text typed
 * after it. Inside `@"…` that has not been closed, the text may hold spaces.
 */
export function mentionAt(text: string, cursor: number): { from: number; query: string } | null {
  // An open quoted mention: the last `@"` before the cursor with no closing quote yet.
  const head = text.slice(0, cursor);
  for (
    let at = head.lastIndexOf('@"');
    at !== -1;
    at = at === 0 ? -1 : head.lastIndexOf('@"', at - 1)
  ) {
    if (at > 0 && !/\s/.test(head[at - 1]!)) continue;
    const body = head.slice(at + 2);
    if (/^(?:[^"\\]|\\.)*$/s.test(body) && !body.includes("\n"))
      return { from: at, query: unquoteMention(body) };
    break;
  }
  let index = cursor;
  while (index > 0 && !/\s/.test(text[index - 1]!)) index -= 1;
  if (text[index] !== "@") return null;
  return { from: index, query: text.slice(index + 1, cursor) };
}
