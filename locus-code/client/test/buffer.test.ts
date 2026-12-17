// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

import { describe, expect, it } from "vitest";
import {
  backspace,
  deleteForward,
  deleteWordBackward,
  deleteWordBackwardAlnum,
  deleteWordForward,
  editorFromText,
  EMPTY_EDITOR,
  expandPastes,
  insertText,
  isEmpty,
  killToEnd,
  killToStart,
  layoutEditor,
  moveDown,
  moveLeft,
  moveLineEnd,
  moveLineStart,
  moveRight,
  moveUp,
  moveWordLeft,
  moveWordRight,
  pasteText,
  yank,
  type EditorState,
} from "../src/input/buffer";

const at = (text: string, cursor: number): EditorState => ({ ...editorFromText(text), cursor });
/** Shows the cursor as `|` inside the text. */
const show = (state: EditorState): string => `${state.text.slice(0, state.cursor)}|${state.text.slice(state.cursor)}`;
const times = <T>(count: number, fn: (value: T) => T, start: T): T => {
  let value = start;
  for (let i = 0; i < count; i += 1) value = fn(value);
  return value;
};

describe("typing", () => {
  it("inserts at the cursor", () => {
    expect(show(insertText(EMPTY_EDITOR, "hi"))).toBe("hi|");
    expect(show(insertText(at("held", 2), "y, wor"))).toBe("hey, wor|ld");
    expect(isEmpty(EMPTY_EDITOR)).toBe(true);
    expect(isEmpty(insertText(EMPTY_EDITOR, "x"))).toBe(false);
  });

  it("drops control characters and turns tabs into spaces", () => {
    expect(insertText(EMPTY_EDITOR, "a\u0007b\u001bc").text).toBe("abc");
    expect(insertText(EMPTY_EDITOR, "a\tb").text).toBe("a    b");
    expect(insertText(EMPTY_EDITOR, "a\r\nb").text).toBe("a\nb");
  });
});

describe("movement", () => {
  it("moves by character and stops at the ends", () => {
    expect(show(moveLeft(at("abc", 2)))).toBe("a|bc");
    expect(show(moveRight(at("abc", 2)))).toBe("abc|");
    expect(show(moveLeft(at("abc", 0)))).toBe("|abc");
    expect(show(moveRight(at("abc", 3)))).toBe("abc|");
  });

  it("treats a grapheme cluster as one character", () => {
    const family = "👨‍👩‍👧";
    const accent = "e\u0301";
    const text = `a${family}${accent}b`;
    let state = at(text, 0);
    const stops: number[] = [];
    for (let i = 0; i < 4; i += 1) {
      state = moveRight(state);
      stops.push(state.cursor);
    }
    expect(stops).toEqual([1, 1 + family.length, 1 + family.length + accent.length, text.length]);
    expect(backspace(at(text, 1 + family.length)).text).toBe(`a${accent}b`);
    expect(deleteForward(at(text, 1 + family.length)).text).toBe(`a${family}b`);
  });

  it("moves by word", () => {
    const text = "foo bar-baz  qux";
    expect(show(moveWordLeft(at(text, text.length)))).toBe("foo bar-baz  |qux");
    expect(show(times(2, moveWordLeft, at(text, text.length)))).toBe("foo bar-|baz  qux");
    expect(show(times(3, moveWordLeft, at(text, text.length)))).toBe("foo |bar-baz  qux");
    expect(show(moveWordRight(at(text, 0)))).toBe("foo| bar-baz  qux");
    expect(show(times(2, moveWordRight, at(text, 0)))).toBe("foo bar|-baz  qux");
    expect(show(moveWordLeft(at(text, 0)))).toBe("|foo bar-baz  qux");
    expect(show(moveWordRight(at(text, text.length)))).toBe("foo bar-baz  qux|");
  });

  it("moves to the start and end of the logical line", () => {
    const text = "first\nsecond line\nthird";
    expect(show(moveLineStart(at(text, 10)))).toBe("first\n|second line\nthird");
    expect(show(moveLineEnd(at(text, 10)))).toBe("first\nsecond line|\nthird");
    expect(show(moveLineStart(at(text, 0)))).toBe("|first\nsecond line\nthird");
    expect(show(moveLineEnd(at(text, text.length)))).toBe("first\nsecond line\nthird|");
  });
});

describe("deleting", () => {
  it("deletes by character", () => {
    expect(show(backspace(at("abc", 2)))).toBe("a|c");
    expect(show(deleteForward(at("abc", 1)))).toBe("a|c");
    expect(backspace(at("abc", 0)).text).toBe("abc");
    expect(deleteForward(at("abc", 3)).text).toBe("abc");
  });

  it("Ctrl+W deletes back to whitespace, Alt+Backspace one word", () => {
    expect(show(deleteWordBackward(at("git commit --amend", 18)))).toBe("git commit |");
    expect(show(deleteWordBackwardAlnum(at("git commit --amend", 18)))).toBe("git commit --|");
    expect(show(deleteWordBackward(at("a  b  ", 6)))).toBe("a  |");
    expect(show(deleteWordForward(at("one two three", 3)))).toBe("one| three");
    expect(deleteWordBackward(at("abc", 0)).text).toBe("abc");
  });

  it("kills to the line end and start, and yanks it back", () => {
    const killed = killToEnd(at("hello world\nnext", 5));
    expect(show(killed)).toBe("hello|\nnext");
    expect(killed.kill).toBe(" world");
    // At the end of a line Ctrl+K joins the next line.
    expect(show(killToEnd(killed))).toBe("hello|next");
    const start = killToStart(at("hello world", 6));
    expect(show(start)).toBe("|world");
    expect(show(yank(moveLineEnd(start)))).toBe("worldhello |");
    expect(yank(EMPTY_EDITOR)).toBe(EMPTY_EDITOR);
  });

  it("keeps the last kill for the next yank", () => {
    let state = deleteWordBackward(at("alpha beta", 10));
    expect(state.kill).toBe("beta");
    state = insertText(state, "gamma ");
    expect(show(yank(state))).toBe("alpha gamma beta|");
  });
});

describe("layout and vertical movement", () => {
  it("wraps at spaces and reports the cursor cell", () => {
    const layout = layoutEditor(at("the quick brown fox", 12), 10);
    expect(layout.rows.map((row) => row.text)).toEqual(["the quick ", "brown fox"]);
    expect(layout.cursorRow).toBe(1);
    expect(layout.cursorColumn).toBe(2);
  });

  it("counts wide characters as two cells", () => {
    const layout = layoutEditor(at("日本語テキスト", 4), 8);
    expect(layout.rows.map((row) => row.text)).toEqual(["日本語テ", "キスト"]);
    expect(layout.cursorRow).toBe(1);
    expect(layout.cursorColumn).toBe(0);
    const middle = layoutEditor(at("日本語", 2), 20);
    expect(middle.cursorColumn).toBe(4);
    for (const row of layout.rows) expect(row.width).toBeLessThanOrEqual(8);
  });

  it("puts each logical line on its own row", () => {
    const layout = layoutEditor(at("a\n\nb", 3), 20);
    expect(layout.rows.map((row) => row.text)).toEqual(["a", "", "b"]);
    expect(layout.cursorRow).toBe(2);
    expect(layout.cursorColumn).toBe(0);
  });

  it("moves up and down keeping the column", () => {
    const text = "first line\nx\nthird line";
    let state = at(text, text.length);
    const up1 = moveUp(state, 40);
    expect(up1.moved).toBe(true);
    expect(show(up1.state)).toBe("first line\nx|\nthird line");
    const up2 = moveUp(up1.state, 40);
    // The goal column survives the short line in between.
    expect(show(up2.state)).toBe("first line|\nx\nthird line");
    expect(moveUp(up2.state, 40).moved).toBe(false);
    state = moveDown(moveDown(up2.state, 40).state, 40).state;
    expect(show(state)).toBe("first line\nx\nthird line|");
    expect(moveDown(state, 40).moved).toBe(false);
  });

  it("moves through the rows of a wrapped line", () => {
    const state = at("aaaa bbbb cccc dddd", 19);
    const up = moveUp(state, 10);
    expect(up.moved).toBe(true);
    expect(layoutEditor(up.state, 10).cursorRow).toBe(0);
  });
});

describe("pastes", () => {
  it("inserts a small paste verbatim", () => {
    const state = pasteText(at("say: ", 5), "two\nlines");
    expect(state.text).toBe("say: two\nlines");
    expect(state.pastes).toEqual({});
  });

  it("turns a large paste into a chip and expands it on send", () => {
    const big = Array.from({ length: 42 }, (_, i) => `row ${i}`).join("\n");
    const state = pasteText(insertText(EMPTY_EDITOR, "look: "), big);
    expect(state.text).toBe("look: [Pasted text #1 +42 lines]");
    expect(expandPastes(state)).toBe(`look: ${big}`);
    const long = pasteText(EMPTY_EDITOR, "x".repeat(2001));
    expect(long.text).toBe("[Pasted text #1 +1 lines]");
    expect(expandPastes(long)).toBe("x".repeat(2001));
    expect(pasteText(EMPTY_EDITOR, "x".repeat(2000)).text).toBe("x".repeat(2000));
  });

  it("numbers chips and treats each as one unit", () => {
    const big = "line\n".repeat(40);
    let state = pasteText(EMPTY_EDITOR, big);
    state = insertText(state, " and ");
    state = pasteText(state, big);
    expect(state.text).toBe("[Pasted text #1 +41 lines] and [Pasted text #2 +41 lines]");
    // One backspace removes a whole chip; one left arrow steps over one.
    expect(backspace(state).text).toBe("[Pasted text #1 +41 lines] and ");
    expect(moveLeft(state).cursor).toBe("[Pasted text #1 +41 lines] and ".length);
    expect(expandPastes(state)).toBe(`${big} and ${big}`);
  });

  it("leaves text that only looks like a chip alone", () => {
    const state = insertText(EMPTY_EDITOR, "[Pasted text #7 +3 lines]");
    expect(expandPastes(state)).toBe("[Pasted text #7 +3 lines]");
    expect(backspace(state).text).toBe("[Pasted text #7 +3 lines");
  });
});
