// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

import { describe, expect, it } from "vitest";
import { diffHeadline, diffStats, renderDiff } from "../src/render/diff";
import { lineText, lineWidth, type Line } from "../src/render/text";

const text = (lines: Line[]): string[] => lines.map(lineText);
const numbered = (count: number, change?: (n: number) => string | null): string =>
  Array.from({ length: count }, (_, i) => (change ? change(i + 1) : `line ${i + 1}`))
    .filter((ln): ln is string => ln !== null)
    .map((ln) => `${ln}\n`)
    .join("");

describe("diffStats and headline", () => {
  it("counts added and removed lines", () => {
    const stats = diffStats({ path: "/w/a.py", oldText: "a\nb\nc\n", newText: "a\nB\nc\nd\n" });
    expect(stats).toEqual({ created: false, additions: 2, removals: 1 });
  });

  it("treats a null old text as a new file", () => {
    const stats = diffStats({ path: "/w/a.py", oldText: null, newText: "one\ntwo\n" });
    expect(stats).toEqual({ created: true, additions: 2, removals: 0 });
  });

  it("words a finished change in the past tense", () => {
    expect(lineText(diffHeadline({ created: false, additions: 2, removals: 1 }, "src/a.py"))).toBe(
      "Updated src/a.py with 2 additions and 1 removal",
    );
    expect(lineText(diffHeadline({ created: false, additions: 1, removals: 0 }, "src/a.py"))).toBe(
      "Updated src/a.py with 1 addition",
    );
    expect(lineText(diffHeadline({ created: false, additions: 0, removals: 3 }, "src/a.py"))).toBe(
      "Updated src/a.py with 3 removals",
    );
    expect(lineText(diffHeadline({ created: true, additions: 4, removals: 0 }, "notes.md"))).toBe(
      "Created notes.md with 4 lines",
    );
  });

  it("words a proposed change as what would happen", () => {
    expect(
      lineText(diffHeadline({ created: false, additions: 2, removals: 1 }, "src/a.py", true)),
    ).toBe("Update src/a.py (2 additions, 1 removal)");
    expect(
      lineText(diffHeadline({ created: false, additions: 1, removals: 0 }, "src/a.py", true)),
    ).toBe("Update src/a.py (1 addition)");
    expect(
      lineText(diffHeadline({ created: true, additions: 1, removals: 0 }, "notes.txt", true)),
    ).toBe("Create notes.txt (1 line)");
  });
});

describe("renderDiff", () => {
  it("shows line numbers, markers and three lines of context", () => {
    const oldText = numbered(12);
    const newText = numbered(12, (n) => (n === 6 ? "line six" : `line ${n}`));
    const lines = text(
      renderDiff({ path: "/w/a.txt", oldText, newText }, 60, { displayPath: "a.txt" }),
    );
    expect(lines).toEqual([
      "Updated a.txt with 1 addition and 1 removal",
      "3   line 3",
      "4   line 4",
      "5   line 5",
      "6 - line 6",
      "6 + line six",
      "7   line 7",
      "8   line 8",
      "9   line 9",
    ]);
  });

  it("right-aligns line numbers of different lengths", () => {
    const oldText = numbered(12);
    const newText = numbered(12, (n) => (n === 9 ? "nine" : `line ${n}`));
    const lines = text(renderDiff({ path: "a", oldText, newText }, 60, { header: false }));
    expect(lines).toEqual([
      " 6   line 6",
      " 7   line 7",
      " 8   line 8",
      " 9 - line 9",
      " 9 + nine",
      "10   line 10",
      "11   line 11",
      "12   line 12",
    ]);
  });

  it("separates hunks with an ellipsis row", () => {
    const oldText = numbered(40);
    const newText = numbered(40, (n) => (n === 5 ? "five" : n === 30 ? "thirty" : `line ${n}`));
    const lines = text(renderDiff({ path: "a", oldText, newText }, 60));
    const gaps = lines.filter((ln) => ln.trim() === "…");
    expect(gaps).toHaveLength(1);
    expect(lines.some((ln) => ln.includes("- line 5"))).toBe(true);
    expect(lines.some((ln) => ln.includes("+ thirty"))).toBe(true);
    // Nothing between the hunks is shown.
    expect(lines.some((ln) => ln.includes("line 17"))).toBe(false);
  });

  it("numbers removed lines by the old file and added lines by the new one", () => {
    const lines = text(
      renderDiff({ path: "a", oldText: "a\nb\nc\n", newText: "a\nx\ny\nc\n" }, 40, {
        header: false,
      }),
    );
    expect(lines).toEqual(["1   a", "2 - b", "2 + x", "3 + y", "4   c"]);
  });

  it("renders a new file as additions only", () => {
    const lines = text(
      renderDiff({ path: "/w/new.md", oldText: null, newText: "# Title\n\nbody\n" }, 40, {
        displayPath: "new.md",
        proposed: true,
      }),
    );
    expect(lines.map((ln) => ln.trimEnd())).toEqual([
      "Create new.md (3 lines)",
      "1 + # Title",
      "2 +",
      "3 + body",
    ]);
  });

  it("caps a long diff and says how much is hidden", () => {
    const newText = numbered(100);
    const lines = text(renderDiff({ path: "big", oldText: null, newText }, 60, { maxLines: 40 }));
    expect(lines).toHaveLength(42);
    expect(lines[41]).toBe("… +60 lines (ctrl+o to expand)");
    const all = renderDiff({ path: "big", oldText: null, newText }, 60, { maxLines: null });
    expect(all).toHaveLength(101);
  });

  it("only prints the header when nothing changed", () => {
    expect(text(renderDiff({ path: "same", oldText: "a\n", newText: "a\n" }, 40))).toEqual([
      "Updated same with 0 additions",
    ]);
  });

  it("tints changed rows across the full width when colour allows", () => {
    const lines = renderDiff({ path: "a", oldText: "a\n", newText: "b\n" }, 30, {
      tint: true,
      header: false,
    });
    expect(lines).toHaveLength(2);
    for (const ln of lines) {
      expect(lineWidth(ln)).toBe(30);
      expect(ln.every((segment) => segment.style?.bg)).toBe(true);
    }
    // Without tints the meaning is still carried by the marker.
    const plain = renderDiff({ path: "a", oldText: "a\n", newText: "b\n" }, 30, { header: false });
    expect(text(plain)).toEqual(["1 - a", "1 + b"]);
    expect(plain.every((ln) => ln.every((segment) => !segment.style?.bg))).toBe(true);
  });

  it("wraps long lines and never exceeds the width", () => {
    const long = `${"x".repeat(150)} 日本語のテキスト ${"y".repeat(60)}\n\tindented with a tab\n`;
    for (const tint of [false, true]) {
      for (let width = 20; width <= 200; width += 9) {
        const lines = renderDiff(
          {
            path: "/a/very/long/path/that/goes/on/and/on/file.py",
            oldText: "short\n",
            newText: long,
          },
          width,
          { tint },
        );
        for (const ln of lines) expect(lineWidth(ln), `width ${width}`).toBeLessThanOrEqual(width);
      }
    }
  });

  it("shows the escape sequences of file content, and obeys none", () => {
    const lines = text(
      renderDiff({ path: "a", oldText: null, newText: "\u001b[31mred\u001b[0m\n" }, 40, {
        header: false,
      }),
    );
    // A change is approved as it is drawn: the sequence is part of the file.
    expect(lines).toEqual(["1 + ␛[31mred␛[0m"]);
  });
});
