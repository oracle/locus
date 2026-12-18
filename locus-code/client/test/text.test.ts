// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

import { describe, expect, it } from "vitest";
import {
  graphemes,
  hardWrapLine,
  lineText,
  lineWidth,
  padLine,
  sanitize,
  textWidth,
  truncate,
  truncateLine,
  truncateStart,
  wrapLine,
  wrapText,
  type Line,
} from "../src/render/text";

const texts = (lines: Line[]): string[] => lines.map(lineText);

describe("width", () => {
  it("counts terminal cells, not code units", () => {
    expect(textWidth("abc")).toBe(3);
    expect(textWidth("日本語")).toBe(6);
    expect(textWidth("é")).toBe(1);
    expect(textWidth("e\u0301")).toBe(1);
    expect(textWidth("👍🏽")).toBe(2);
    expect(textWidth("👨‍👩‍👧")).toBe(2);
    expect(textWidth("")).toBe(0);
  });

  it("splits into grapheme clusters", () => {
    expect(graphemes("e\u0301x")).toEqual(["e\u0301", "x"]);
    expect(graphemes("👨‍👩‍👧!")).toEqual(["👨‍👩‍👧", "!"]);
  });
});

describe("sanitize", () => {
  it("removes escape sequences and control characters", () => {
    expect(sanitize("\u001b[31mred\u001b[0m")).toBe("red");
    expect(sanitize("a\u0007b\u0000c")).toBe("abc");
    expect(sanitize("\u001b]0;title\u0007text")).toBe("text");
    expect(sanitize("keep\nlines")).toBe("keep\nlines");
  });

  it("applies carriage returns the way a terminal would", () => {
    expect(sanitize("10%\r50%\r100%")).toBe("100%");
    expect(sanitize("a\r\nb")).toBe("a\nb");
  });

  it("shows a carriage return inside file content instead of obeying it", () => {
    expect(sanitize("over\rwrite\nsecond line", "mark")).toBe("over␍write\nsecond line");
    expect(sanitize("10%\r50%\r100%", "mark")).toBe("10%␍50%␍100%");
    // CRLF line ends stay invisible, and so does one carriage return at the very end.
    expect(sanitize("a\r\nb\r\n", "mark")).toBe("a\nb\n");
    expect(sanitize("one line\r", "mark")).toBe("one line");
  });

  it("expands tabs", () => {
    expect(sanitize("a\tb")).not.toContain("\t");
  });
});

describe("truncate", () => {
  it("cuts at the cell limit with an ellipsis", () => {
    expect(truncate("hello world", 8)).toBe("hello w…");
    expect(truncate("short", 10)).toBe("short");
    expect(textWidth(truncate("日本語日本語", 5))).toBeLessThanOrEqual(5);
    expect(truncateStart("/a/very/long/path/file.py", 12)).toBe("…ath/file.py");
  });

  it("truncates and pads styled lines", () => {
    const ln: Line = [{ text: "abc", style: { bold: true } }, { text: "defgh" }];
    expect(lineText(truncateLine(ln, 5))).toBe("abcd…");
    expect(lineWidth(padLine(ln, 12))).toBe(12);
    expect(lineWidth(truncateLine(ln, 20))).toBe(8);
  });
});

describe("wrap", () => {
  it("wraps at word boundaries", () => {
    expect(texts(wrapText("the quick brown fox jumps", 10))).toEqual([
      "the quick",
      "brown fox",
      "jumps",
    ]);
  });

  it("breaks a word longer than the width", () => {
    const rows = texts(wrapText("abcdefghijklmnop", 5));
    expect(rows).toEqual(["abcde", "fghij", "klmno", "p"]);
  });

  it("keeps explicit line breaks and blank lines", () => {
    expect(texts(wrapText("a\n\nb", 10))).toEqual(["a", "", "b"]);
  });

  it("keeps styles across a wrap", () => {
    const rows = wrapLine(
      [{ text: "plain " }, { text: "bold words here", style: { bold: true } }],
      12,
    );
    expect(texts(rows)).toEqual(["plain bold", "words here"]);
    expect(rows[1]![0]!.style).toEqual({ bold: true });
  });

  it("never exceeds the width, whatever the text", () => {
    const samples = [
      "The quick brown fox jumps over the lazy dog and keeps running through the forest.",
      "日本語のテキストは単語の間に空白がありませんがそれでも折り返す必要があります",
      "mixed 日本語 and emoji 👍🏽👨‍👩‍👧 with averyveryverylongwordthatdoesnotfitanywhere at all",
      "https://example.com/a/very/long/url/that/has/no/spaces/at/all/and/keeps/going/for/a/while",
      "   leading and trailing spaces   ",
    ];
    for (const sample of samples) {
      for (let width = 2; width <= 60; width += 1) {
        for (const row of wrapText(sample, width))
          expect(lineWidth(row)).toBeLessThanOrEqual(width);
        for (const row of hardWrapLine([{ text: sample }], width))
          expect(lineWidth(row)).toBeLessThanOrEqual(width);
      }
    }
  });

  it("loses no characters when it hard-wraps", () => {
    const sample = "abc 日本語 def";
    expect(texts(hardWrapLine([{ text: sample }], 4)).join("")).toBe(sample);
  });
});
