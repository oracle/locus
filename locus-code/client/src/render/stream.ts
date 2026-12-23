// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * Splits a Markdown message that is still streaming into parts that will not
 * change any more and a tail that may. Finished parts can be printed once and
 * left in the terminal's scrollback; only the tail is redrawn. The split is
 * monotonic by construction: committed text is never tokenised again.
 *
 * A fenced code block is committed line by line while it is open, because a
 * long block is the usual way for the tail to outgrow the screen.
 */
import { HL_START, type HlState } from "./highlight";
import { codeStateAfter, renderCode, renderMarkdown, tokenize } from "./markdown";
import { BLANK, type Line } from "./text";

export type Part =
  | { kind: "md"; text: string }
  /** A run of code lines; `first` marks the piece that opens the block. */
  | { kind: "code"; lang: string; text: string; first: boolean; state: HlState };

export interface Fence {
  lang: string;
  /** The fence character repeated as often as in the opening line. */
  marker: string;
  indent: number;
  /** Highlighter state at the start of the uncommitted code. */
  hl: HlState;
  /** True once a piece of this block has been committed. */
  started: boolean;
}

export interface StreamState {
  parts: Part[];
  tail: string;
  fence: Fence | null;
}

export const EMPTY_STREAM: StreamState = { parts: [], tail: "", fence: null };

const OPENING_FENCE = /^( {0,3})(`{3,}|~{3,})[ \t]*([^\n]*)$/;

function isClosingFence(text: string, fence: Fence): boolean {
  const run = /^ {0,3}(`{3,}|~{3,})[ \t]*$/.exec(text)?.[1];
  return run !== undefined && run.startsWith(fence.marker[0]!) && run.length >= fence.marker.length;
}

function stripIndent(text: string, indent: number): string {
  let i = 0;
  while (i < indent && text[i] === " ") i += 1;
  return text.slice(i);
}

function commit(state: StreamState): StreamState {
  const parts = state.parts.slice();
  let tail = state.tail;
  let fence = state.fence;

  for (let guard = 0; guard < 1000; guard += 1) {
    if (fence) {
      const lastNewline = tail.lastIndexOf("\n");
      if (lastNewline === -1) break;
      const lines = tail.slice(0, lastNewline).split("\n");
      const block = fence;
      const closing = lines.findIndex((text) => isClosingFence(text, block));
      const codeLines = (closing === -1 ? lines : lines.slice(0, closing)).map((text) =>
        stripIndent(text, block.indent),
      );
      if (codeLines.length > 0 || (closing !== -1 && !fence.started)) {
        const text = codeLines.length > 0 ? codeLines.join("\n") + "\n" : "";
        parts.push({
          kind: "code",
          lang: fence.lang,
          text,
          first: !fence.started,
          state: fence.hl,
        });
        fence = { ...fence, started: true, hl: codeStateAfter(text, fence.lang, fence.hl) };
      }
      if (closing === -1) {
        tail = tail.slice(lastNewline + 1);
        break;
      }
      let consumed = 0;
      for (let i = 0; i <= closing; i += 1) consumed += lines[i]!.length + 1;
      tail = tail.slice(consumed);
      fence = null;
      continue;
    }

    const tokens = tokenize(tail);
    // The last block that is not blank space is still open: more text can
    // extend it (a list item continues after a blank line, a table gains a
    // row). Everything before it is final.
    let lastSolid = tokens.length - 1;
    while (lastSolid >= 0 && tokens[lastSolid]!.type === "space") lastSolid -= 1;
    if (lastSolid < 0) break;
    const last = tokens[lastSolid]!;
    const stableRaw = tokens
      .slice(0, lastSolid)
      .map((token) => token.raw)
      .join("");
    if (!tail.startsWith(stableRaw)) break;
    if (stableRaw.trim() !== "") parts.push({ kind: "md", text: stableRaw });
    tail = tail.slice(stableRaw.length);

    if (last.type !== "code" || !OPENING_FENCE.test(tail.split("\n", 1)[0] ?? "")) break;
    const firstNewline = tail.indexOf("\n");
    if (firstNewline === -1) break; // the language label may still be arriving
    const open = OPENING_FENCE.exec(tail.slice(0, firstNewline));
    if (!open) break;
    fence = {
      lang: open[3]!.trim(),
      marker: open[2]!,
      indent: open[1]!.length,
      hl: HL_START,
      started: false,
    };
    tail = tail.slice(firstNewline + 1);
  }
  return { parts, tail, fence };
}

/** Appends streamed text and commits whatever has become stable. */
export function feedStream(state: StreamState, chunk: string): StreamState {
  if (chunk === "") return state;
  const normalised = chunk.replace(/\r\n?/g, "\n");
  return commit({ parts: state.parts, tail: state.tail + normalised, fence: state.fence });
}

/** Ends the message: the tail becomes the last part. */
export function finishStream(state: StreamState): StreamState {
  const parts = state.parts.slice();
  let tail = state.tail;
  const fence = state.fence;
  if (fence) {
    if (isClosingFence(tail, fence)) tail = "";
    const text = stripIndent(tail, fence.indent);
    if (text !== "" || !fence.started) {
      parts.push({ kind: "code", lang: fence.lang, text, first: !fence.started, state: fence.hl });
    }
  } else if (tail.trim() !== "") {
    parts.push({ kind: "md", text: tail });
  }
  return { parts, tail: "", fence: null };
}

/** Renders one committed part. No blank line first or last. */
export function renderPart(part: Part, width: number): Line[] {
  if (part.kind === "md") return renderMarkdown(part.text, width);
  return renderCode(part.text, part.lang, width, { label: part.first, state: part.state });
}

/** True when the part continues the previous one with no blank line between. */
export function continuesPrevious(part: Part): boolean {
  return part.kind === "code" && !part.first;
}

/** Renders the unstable tail. */
export function renderTail(state: StreamState, width: number): Line[] {
  if (state.fence) {
    if (state.tail === "" && state.fence.started) return [];
    return renderCode(stripIndent(state.tail, state.fence.indent), state.fence.lang, width, {
      label: !state.fence.started,
      state: state.fence.hl,
    });
  }
  // A fence whose opening line is still arriving ("``", "```pyt") is held
  // back: shown now, it would flash as text or as a half-typed language label.
  const lastNewline = state.tail.lastIndexOf("\n");
  const lastLine = state.tail.slice(lastNewline + 1);
  const opening = OPENING_FENCE.test(lastLine) || /^ {0,3}`{1,2}$/.test(lastLine);
  return renderMarkdown(opening ? state.tail.slice(0, lastNewline + 1) : state.tail, width);
}

/** Renders a whole message state: parts, then the tail, with block spacing. */
export function renderStream(state: StreamState, width: number): Line[] {
  const out: Line[] = [];
  for (const part of state.parts) {
    const lines = renderPart(part, width);
    if (lines.length === 0) continue;
    if (out.length > 0 && !continuesPrevious(part)) out.push(BLANK);
    out.push(...lines);
  }
  const tail = renderTail(state, width);
  if (tail.length > 0) {
    if (out.length > 0 && !state.fence?.started) out.push(BLANK);
    out.push(...tail);
  }
  return out;
}
