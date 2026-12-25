// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * `reveal` prepares text a person is asked to approve: it takes nothing out,
 * and what a terminal would obey or not draw shows as a visible mark.
 */

import { describe, expect, it } from "vitest";
import { renderMarkdown, revealMarkdown } from "../src/render/markdown";
import { CR_MARK, lineText, reveal, sanitize, textWidth } from "../src/render/text";

/** What must never reach the terminal from text that was revealed. */
const OBEYED_OR_UNDRAWN =
  // eslint-disable-next-line no-control-regex
  /[\u0000-\u0009\u000b-\u001f\u007f-\u009f\u2028\u2029\p{Default_Ignorable_Code_Point}\p{Bidi_Control}]/u;

describe("reveal", () => {
  it("leaves plain text as it is", () => {
    expect(reveal("echo one && echo two")).toBe("echo one && echo two");
    expect(reveal("two\nlines")).toBe("two\nlines");
    expect(reveal("préparé 日本語 \u{1f600}")).toBe("préparé 日本語 \u{1f600}");
    expect(reveal("")).toBe("");
  });

  it("turns tabs into spaces, as every printed text has them", () => {
    expect(reveal("a\tb")).toBe("a   b");
  });

  it("shows every carriage return of a command, wherever it stands", () => {
    expect(reveal("first\rsecond")).toBe("first␍second");
    expect(reveal("first\r\nsecond\r")).toBe("first␍\nsecond␍");
    expect(reveal("\r")).toBe(CR_MARK);
  });

  it("reads CRLF as a line end in the content of a file", () => {
    expect(reveal("first\r\nsecond\r\n", "crlf")).toBe("first\nsecond\n");
    expect(reveal("one row\r", "crlf")).toBe("one row");
    expect(reveal("over\rwrite\r\nnext", "crlf")).toBe("over␍write\nnext");
  });

  it("keeps the text of an escape sequence, after the mark of its escape character", () => {
    expect(reveal("\u001b[31mred\u001b[0m")).toBe("␛[31mred␛[0m");
    expect(reveal("a \u001b]0;title\u0007 b")).toBe("a ␛]0;title␇ b");
    expect(reveal("a \u009b31m b")).toBe("a ‹U+009B›31m b");
    // The same text, read as output, loses what a terminal would not draw.
    expect(sanitize("a \u001b]0;title\u0007 b")).toBe("a  b");
  });

  it("gives every control character its picture", () => {
    expect(reveal("\u0000\u0007\u0008\u000b\u000c\u001b\u001f\u007f")).toBe("␀␇␈␋␌␛␟␡");
    expect(reveal("\u0080\u0085\u009f")).toBe("‹U+0080›‹U+0085›‹U+009F›");
  });

  it("names the characters that turn the direction of the text", () => {
    const marks = "\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069";
    const shown = reveal(marks);
    expect(shown).toBe(
      "‹U+061C›‹U+200E›‹U+200F›‹U+202A›‹U+202B›‹U+202C›‹U+202D›‹U+202E›‹U+2066›‹U+2067›‹U+2068›‹U+2069›",
    );
    expect(shown).not.toMatch(OBEYED_OR_UNDRAWN);
  });

  it("names the characters that draw nothing", () => {
    expect(reveal("a\u200bb\u200cc\u200dd\u2060e\ufefff\u00adg")).toBe(
      "a‹U+200B›b‹U+200C›c‹U+200D›d‹U+2060›e‹U+FEFF›f‹U+00AD›g",
    );
    expect(reveal("a\u2028b\u2029c\u3164d\u{e0041}e\ufe0ff")).toBe(
      "a‹U+2028›b‹U+2029›c‹U+3164›d‹U+E0041›e‹U+FE0F›f",
    );
  });

  it("draws an emoji as it is", () => {
    const emoji = [
      "\u26a0\ufe0f",
      "\u2764\ufe0e",
      "\u{1f44d}\u{1f3fd}",
      "\u{1f469}\u200d\u{1f4bb}",
      "\u{1f468}\u200d\u{1f469}\u200d\u{1f467}\u200d\u{1f466}",
      "\u{1f3f3}\ufe0f\u200d\u{1f308}",
      "\u{1f575}\u{1f3fd}\u200d\u2642\ufe0f",
      "#\ufe0f\u20e3",
    ];
    for (const one of emoji) expect(reveal(`a ${one} b`), one).toBe(`a ${one} b`);
  });

  it("shows a joiner, a selector or a tag that no emoji holds", () => {
    expect(reveal("a\u200d")).toBe("a‹U+200D›");
    expect(reveal("\u{1f600}\u200d")).toBe("\u{1f600}‹U+200D›");
    expect(reveal("\u{1f600}\u200da")).toBe("\u{1f600}‹U+200D›a");
    expect(reveal("1\ufe0f")).toBe("1‹U+FE0F›");
    expect(reveal("\u{1f600}\ufe0f\ufe0f")).toBe("\u{1f600}‹U+FE0F›‹U+FE0F›");
    expect(reveal("\u{1f600}\u{e0061}\u{e0062}\u{e007f}")).toBe(
      "\u{1f600}‹U+E0061›‹U+E0062›‹U+E007F›",
    );
  });

  it("lets nothing through that a terminal would obey or not draw", () => {
    const every: string[] = [];
    for (let code = 0; code <= 0xffff; code += 1) {
      // Surrogates are halves of a character, and the newline is kept.
      if ((code >= 0xd800 && code <= 0xdfff) || code === 0x0a) continue;
      every.push(String.fromCharCode(code));
    }
    for (let code = 0xe0000; code <= 0xe01ef; code += 1) every.push(String.fromCodePoint(code));
    for (const lineEnds of ["lf", "crlf"] as const) {
      const shown = reveal(every.join("x"), lineEnds);
      expect(shown).not.toMatch(OBEYED_OR_UNDRAWN);
      expect(shown).not.toContain("\n");
    }
  });

  it("takes no character out", () => {
    const text = "echo one\r \u001b]0;two\u0007 \u202ethree\u200b \u{1f600}\u{e0041} four\u0008";
    const marked = reveal(text);
    // Every character that draws is still there, in its place.
    expect(marked.replace(/␍|␛|␇|␈|‹U\+[0-9A-F]+›/g, "")).toBe(
      text.replace(new RegExp(OBEYED_OR_UNDRAWN, "gu"), ""),
    );
    // And every mark takes cells on the row: none of them is invisible.
    expect(textWidth(reveal("\u202e"))).toBe(8);
    expect(textWidth(reveal("\r\u001b"))).toBe(2);
  });
});

describe("revealMarkdown", () => {
  const rendered = (source: string): string =>
    renderMarkdown(revealMarkdown(source), 80).map(lineText).join("\n");

  it("leaves Markdown as it is", () => {
    const source = "## Plan\n\n1. **Read** the module\n2. Change `refresh()`\n";
    expect(revealMarkdown(source)).toBe(source);
    expect(revealMarkdown("a\r\nb\r\n")).toBe("a\nb\n");
  });

  it("marks what `reveal` marks", () => {
    expect(revealMarkdown("one\rtwo \u001b[31mthree \u202efour")).toBe(
      "one␍two ␛[31mthree ‹U+202E›four",
    );
  });

  it("marks a character that is written as a reference, in every spelling", () => {
    for (const reference of [
      "&#13;",
      "&#x0D;",
      "&#X0d;",
      "&#0000013;",
      "&#00000013;",
      "&#x000000D;",
    ])
      expect(revealMarkdown(`one${reference}two`), reference).toBe("one␍two");
    expect(revealMarkdown("&#27;]0;one&#7; &#x202E;two &#8203;three &#xAD;four &#0;")).toBe(
      "␛]0;one␇ ‹U+202E›two ‹U+200B›three ‹U+00AD›four ␀",
    );
  });

  it("leaves the references to characters that draw", () => {
    const source = "&#169; &#x2192; &amp; &lt;b&gt; &#9731; &#99999999; &#x110000; &#13 &#;";
    expect(revealMarkdown(source)).toBe(source);
    expect(rendered("&#169; &#x2192; &amp; &lt;b&gt; &#9731;")).toBe("© → & <b> ☃");
  });

  it("shows the whole line where a reference names a carriage return", () => {
    expect(rendered("first-part&#13;second-part")).toBe("first-part␍second-part");
    expect(rendered("`first-part&#13;second-part`")).toBe("first-part␍second-part");
  });
});
