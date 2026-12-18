// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

import { describe, expect, it } from "vitest";
import { renderMarkdown } from "../src/render/markdown";
import { EMPTY_STREAM, feedStream, finishStream, renderStream } from "../src/render/stream";
import { lineText, lineWidth, type Line } from "../src/render/text";

const text = (lines: Line[]): string => lines.map(lineText).join("\n");
const styleOf = (lines: Line[], needle: string) => {
  for (const ln of lines)
    for (const segment of ln) if (segment.text.includes(needle)) return segment.style ?? {};
  throw new Error(`no segment contains ${needle}`);
};

const SAMPLE = `# Title

Some **bold**, *italic*, ~~gone~~ and \`code\` with a [link](https://example.com/x).

## Lists

- one
- two
  - nested **item** that is quite long and has to wrap at some point for sure
  - second
1. first
2. second

- [ ] open task
- [x] done task

> A quote that goes on for a while so that it wraps onto the next line of the terminal.

---

| Name | Description | Count |
|:-----|:-----------:|------:|
| alpha | the first one | 1 |
| beta | a much longer description that will not fit in a narrow terminal | 20000 |

\`\`\`python
def f(x):
    return "a string that is rather long, long enough to run past a narrow terminal width" + str(x)
\`\`\`

Final paragraph with a URL https://example.com/a/very/long/path/that/does/not/break/anywhere/at/all/really.
`;

describe("renderMarkdown", () => {
  it("renders headings, emphasis and inline code", () => {
    const lines = renderMarkdown("# Top\n\n## Sub\n\nplain **bold** *it* `code` ~~gone~~", 60);
    expect(text(lines)).toBe("Top\n\nSub\n\nplain bold it code gone");
    expect(styleOf(lines, "Top")).toMatchObject({ bold: true, underline: true });
    expect(styleOf(lines, "Sub")).toMatchObject({ bold: true });
    expect(styleOf(lines, "Sub").underline).toBeFalsy();
    expect(styleOf(lines, "bold")).toMatchObject({ bold: true });
    expect(styleOf(lines, "it")).toMatchObject({ italic: true });
    expect(styleOf(lines, "code").fg).toBeTruthy();
    expect(styleOf(lines, "gone")).toMatchObject({ strike: true });
  });

  it("writes links as text (url)", () => {
    expect(text(renderMarkdown("See [the docs](https://example.com/docs).", 80))).toBe(
      "See the docs (https://example.com/docs).",
    );
    // A bare URL is not repeated.
    expect(text(renderMarkdown("Go to https://example.com now", 80))).toBe(
      "Go to https://example.com now",
    );
  });

  it("joins soft line breaks and keeps hard ones", () => {
    expect(text(renderMarkdown("one\ntwo", 80))).toBe("one two");
    expect(text(renderMarkdown("one  \ntwo", 80))).toBe("one\ntwo");
  });

  it("renders nested bullet and numbered lists", () => {
    const out = text(renderMarkdown("- a\n- b\n  - c\n    - d\n\n1. x\n2. y\n   1. z", 60));
    expect(out).toContain("• a");
    expect(out).toContain("  ◦ c");
    expect(out).toContain("    ▪ d");
    expect(out).toContain("1. x");
    expect(out).toContain("2. y");
    expect(out).toMatch(/ {3}1\. z/);
  });

  it("indents the continuation of a wrapped list item", () => {
    const lines = renderMarkdown("- alpha beta gamma delta epsilon zeta eta theta", 20).map(
      lineText,
    );
    expect(lines.length).toBeGreaterThan(1);
    expect(lines[0]!.startsWith("• ")).toBe(true);
    for (const ln of lines.slice(1)) expect(ln.startsWith("  ")).toBe(true);
  });

  it("renders task lists, quotes and rules", () => {
    const out = text(renderMarkdown("- [ ] todo\n- [x] done\n\n> quoted\n\n---\n", 40));
    expect(out).toContain("☐ todo");
    expect(out).toContain("☒ done");
    expect(out).toContain("│ quoted");
    expect(out).toContain("─".repeat(10));
  });

  it("draws tables with aligned columns", () => {
    const lines = renderMarkdown("| a | bb |\n|---|---:|\n| 1 | 2 |\n| 333 | 4 |", 60).map(
      lineText,
    );
    expect(lines).toEqual([
      "┌─────┬────┐",
      "│ a   │ bb │",
      "├─────┼────┤",
      "│ 1   │  2 │",
      "│ 333 │  4 │",
      "└─────┴────┘",
    ]);
  });

  it("fits a wide table into a narrow terminal", () => {
    const table =
      "| Name | Description |\n|---|---|\n| alpha | a description that is far too long for the terminal |\n| b | short |";
    for (const width of [20, 30, 44, 60]) {
      const lines = renderMarkdown(table, width);
      for (const ln of lines) expect(lineWidth(ln)).toBeLessThanOrEqual(width);
      const flat = text(lines).replace(/[│\s]+/g, " ");
      expect(flat).toContain("alpha");
      expect(flat).toContain("terminal");
    }
  });

  it("renders fenced code with a language label and keeps its indentation", () => {
    const lines = renderMarkdown("```python\ndef f():\n    return 1\n```", 40).map(lineText);
    expect(lines).toEqual(["  python", "  def f():", "      return 1"]);
  });

  it("decodes entities and survives raw HTML", () => {
    expect(text(renderMarkdown("a &amp; b &lt;c&gt; &quot;d&quot;", 40))).toBe('a & b <c> "d"');
    expect(() => renderMarkdown("<div>hi</div>\n\n<b>x</b>", 40)).not.toThrow();
  });

  it("returns nothing for empty input", () => {
    expect(renderMarkdown("", 40)).toEqual([]);
    expect(renderMarkdown("   \n\n", 40)).toEqual([]);
  });

  it("never emits a line wider than the terminal", () => {
    for (let width = 12; width <= 200; width += width < 80 ? 1 : 7) {
      for (const ln of renderMarkdown(SAMPLE, width)) {
        expect(lineWidth(ln), `width ${width}: ${lineText(ln)}`).toBeLessThanOrEqual(width);
      }
    }
  });

  it("does not throw on malformed Markdown", () => {
    const broken = [
      "**unclosed",
      "`unclosed",
      "[link](",
      "| a | b\n|--",
      "```",
      "```js\nopen",
      "> ",
      "- ",
      "1.",
      "#",
      "* * *",
      "\\",
      "<",
      "![img](x)",
      "|||\n|-|-|\n|",
    ];
    for (const source of broken) {
      for (const width of [10, 40]) {
        expect(() => renderMarkdown(source, width)).not.toThrow();
        for (const ln of renderMarkdown(source, width))
          expect(lineWidth(ln)).toBeLessThanOrEqual(width);
      }
    }
  });
});

describe("streaming Markdown", () => {
  function stream(source: string, chunk: number) {
    let state = EMPTY_STREAM;
    const partsSeen: number[] = [];
    for (let i = 0; i < source.length; i += chunk) {
      const before = state.parts;
      state = feedStream(state, source.slice(i, i + chunk));
      // Committed parts are append-only: what was printed never changes.
      expect(state.parts.slice(0, before.length)).toEqual(before);
      partsSeen.push(state.parts.length);
    }
    return { state, partsSeen };
  }

  it("ends with the same output as rendering the whole text at once", () => {
    const whole = text(renderMarkdown(SAMPLE, 72));
    for (const chunk of [1, 2, 3, 7, 16, 64, 1000]) {
      const { state } = stream(SAMPLE, chunk);
      expect(text(renderStream(finishStream(state), 72)), `chunk ${chunk}`).toBe(whole);
    }
  });

  it("commits finished blocks while the message is still arriving", () => {
    const { state, partsSeen } = stream(SAMPLE, 5);
    expect(state.parts.length).toBeGreaterThan(5);
    // Parts only ever grow.
    for (let i = 1; i < partsSeen.length; i += 1)
      expect(partsSeen[i]!).toBeGreaterThanOrEqual(partsSeen[i - 1]!);
  });

  it("renders every intermediate state within the width", () => {
    for (const width of [24, 60, 100]) {
      let state = EMPTY_STREAM;
      for (let i = 0; i < SAMPLE.length; i += 3) {
        state = feedStream(state, SAMPLE.slice(i, i + 3));
        for (const ln of renderStream(state, width))
          expect(lineWidth(ln)).toBeLessThanOrEqual(width);
      }
    }
  });

  it("commits an open code block line by line", () => {
    let state = feedStream(EMPTY_STREAM, "Intro\n\n```js\nconst a = 1;\nconst b");
    expect(state.fence).not.toBeNull();
    expect(state.parts.map((part) => part.kind)).toEqual(["md", "code"]);
    expect(state.tail).toBe("const b");
    state = feedStream(state, " = 2;\n```\n\nAfter");
    expect(state.fence).toBeNull();
    expect(text(renderStream(finishStream(state), 40))).toBe(
      "Intro\n\n  js\n  const a = 1;\n  const b = 2;\n\nAfter",
    );
  });

  it("holds back a code fence whose first line is still arriving", () => {
    const partial = feedStream(EMPTY_STREAM, "Text\n\n```pyt");
    expect(text(renderStream(partial, 40))).toBe("Text");
    const backticks = feedStream(EMPTY_STREAM, "Text\n\n``");
    expect(text(renderStream(backticks, 40))).toBe("Text");
  });

  it("does not close a fence on backticks inside the code", () => {
    const source = "````md\n```js\ninner\n```\n````\n\nDone";
    const { state } = stream(source, 2);
    const out = text(renderStream(finishStream(state), 40));
    expect(out).toContain("```js");
    expect(out).toContain("inner");
    expect(out.trimEnd().endsWith("Done")).toBe(true);
  });

  it("handles an unterminated fence at the end of the message", () => {
    const { state } = stream("```sh\necho hi", 4);
    expect(text(renderStream(finishStream(state), 40))).toBe("  sh\n  echo hi");
  });

  it("tolerates CRLF and empty chunks", () => {
    let state = feedStream(EMPTY_STREAM, "");
    expect(state).toBe(EMPTY_STREAM);
    state = feedStream(state, "a\r\n\r\nb\r\n");
    expect(text(renderStream(finishStream(state), 40))).toBe("a\n\nb");
  });
});
