// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

import { afterEach, describe, expect, it } from "vitest";
import {
  MARK_MIN_COLUMNS,
  MARK_MIN_ROWS,
  MARK_ROWS,
  MARK_WIDTH,
  markLines,
  markSupported,
  showsMark,
} from "../src/render/mark";
import { graphemes, lineText, lineWidth, textWidth } from "../src/render/text";
import { colors } from "../src/render/theme";
import { initialState, reduce } from "../src/state/reducer";
import type { AppState } from "../src/state/types";
import { BANNER_HINT, OFFICIAL_NAME, renderBanner } from "../src/ui/banner";
import type { RenderContext } from "../src/ui/itemParts";
import { closeSessions, startSession } from "./harness";

afterEach(async () => {
  await closeSessions();
});

const UTF8 = { LANG: "en_US.UTF-8", TERM: "xterm-256color" };
const BRAILLE = /[\u2800-\u28ff]/;

function ctx(width: number, mark: boolean): RenderContext {
  return {
    width,
    detail: false,
    color: true,
    tint: true,
    background: "dark",
    home: "/home/dev",
    frame: -1,
    now: 0,
    awaiting: new Set(),
    mark,
  };
}

function opened(cwd = "/home/dev/project"): AppState {
  return reduce(initialState({ cwd, clientVersion: "0.1.0" }), {
    type: "session_opened",
    sessionId: "s1",
    modes: {
      currentModeId: "default",
      availableModes: [{ id: "default", name: "Ask before changes" }],
    },
    configOptions: [
      {
        id: "model",
        category: "model",
        currentValue: "oci:openai.gpt-4.1",
        options: [{ value: "oci:openai.gpt-4.1", name: "GPT-4.1" }],
      },
    ],
    meta: {},
    resumed: false,
    now: 1000,
  });
}

describe("the Locus mark", () => {
  it("is six rows of twelve cells, each cell with a colour class", () => {
    expect(MARK_ROWS).toHaveLength(6);
    for (const { text, colour } of MARK_ROWS) {
      const cells = graphemes(text);
      expect(cells).toHaveLength(MARK_WIDTH);
      expect(textWidth(text)).toBe(MARK_WIDTH);
      expect(colour).toHaveLength(MARK_WIDTH);
      cells.forEach((cell, index) => {
        // An empty cell has no class; a drawn one is outline or red.
        expect(colour[index] === " ").toBe(cell === " ");
        if (cell !== " ") {
          expect(cell).toMatch(BRAILLE);
          expect(colour[index]).toMatch(/[or]/);
        }
      });
    }
  });

  it("paints red cells Oracle red and leaves the outline to the terminal's foreground", () => {
    const lines = markLines();
    expect(lines.map(lineText)).toEqual(MARK_ROWS.map((row) => row.text));
    for (const [row, line] of lines.entries()) {
      expect(lineWidth(line)).toBe(MARK_WIDTH);
      let column = 0;
      for (const segment of line) {
        const classes = new Set(MARK_ROWS[row]!.colour.slice(column, column + segment.text.length));
        expect(classes.size).toBe(1);
        if (classes.has("r")) expect(segment.style).toEqual({ fg: colors.accent });
        else expect(segment.style).toBeUndefined();
        column += segment.text.length;
      }
    }
    expect(colors.accent).toBe("#C74634");
  });

  it("is shown only where the terminal is large enough and can draw it", () => {
    expect(showsMark(UTF8, 80, 24, "linux")).toBe(true);
    expect(showsMark(UTF8, 120, 40, "linux")).toBe(true);
    expect(showsMark(UTF8, MARK_MIN_COLUMNS, MARK_MIN_ROWS, "linux")).toBe(true);
    expect(showsMark(UTF8, 50, 40, "linux")).toBe(false);
    expect(showsMark(UTF8, MARK_MIN_COLUMNS - 1, 40, "linux")).toBe(false);
    expect(showsMark(UTF8, 120, MARK_MIN_ROWS - 1, "linux")).toBe(false);
    expect(showsMark({ ...UTF8, TERM: "dumb" }, 120, 40, "linux")).toBe(false);
    // The locale in effect decides: LC_ALL, else LC_CTYPE, else LANG.
    expect(markSupported({ LANG: "C" }, "linux")).toBe(false);
    expect(markSupported({}, "darwin")).toBe(false);
    expect(markSupported({ LANG: "en_US.ISO8859-1" }, "linux")).toBe(false);
    expect(markSupported({ LANG: "en_US.UTF-8", LC_ALL: "C" }, "linux")).toBe(false);
    expect(markSupported({ LANG: "C", LC_CTYPE: "UTF-8" }, "linux")).toBe(true);
    expect(markSupported({ LC_ALL: "de_DE.utf8" }, "linux")).toBe(true);
  });

  it("is drawn on Windows by a terminal that names itself, whatever the locale", () => {
    const terminal = { WT_SESSION: "0c1f4a2e-5b7d-4e8f-9a3b-6d2c1e0f9a8b" };
    expect(markSupported(terminal, "win32")).toBe(true);
    expect(markSupported({ ...terminal, LANG: "C" }, "win32")).toBe(true);
    expect(markSupported({ TERM_PROGRAM: "vscode" }, "win32")).toBe(true);
    expect(markSupported({ TERMINAL_EMULATOR: "JetBrains-JediTerm" }, "win32")).toBe(true);
    expect(markSupported({ TERM: "xterm-256color" }, "win32")).toBe(true);
    expect(markSupported({ ...terminal, TERM: "dumb" }, "win32")).toBe(false);
    expect(showsMark(terminal, 80, 24, "win32")).toBe(true);
    expect(showsMark(terminal, 80, 24, "linux")).toBe(false);
    expect(showsMark(terminal, MARK_MIN_COLUMNS - 1, 40, "win32")).toBe(false);
    // The console window of old names nothing, and its font has no braille.
    expect(markSupported({}, "win32")).toBe(false);
    expect(markSupported({ LANG: "en_US.UTF-8" }, "win32")).toBe(false);
    expect(showsMark({}, 120, 40, "win32")).toBe(false);
  });
});

describe("the banner", () => {
  it("shows the mark at the left and the text beside it, inside the box, at 80 and 120 columns", () => {
    for (const width of [80, 120]) {
      const lines = renderBanner(opened(), ctx(width, true));
      const rows = lines.map(lineText);
      const box = rows.slice(0, 8);
      // Two borders around six rows, all of one width, then the hint.
      expect(rows).toHaveLength(9);
      expect(box[0]!.startsWith("╭")).toBe(true);
      expect(box[7]!.startsWith("╰")).toBe(true);
      for (const row of box) expect(textWidth(row)).toBe(68);
      for (const line of lines) expect(lineWidth(line)).toBeLessThanOrEqual(width);
      MARK_ROWS.forEach((mark, index) => {
        expect(box[index + 1]!.startsWith(`│ ${mark.text}  `)).toBe(true);
      });
      expect(box[1]).toContain(`${MARK_ROWS[0]!.text}  Locus Code  v0.1.0`);
      expect(box[2]).toContain(`${MARK_ROWS[1]!.text}  ${OFFICIAL_NAME}`);
      expect(box[3]!.slice(2 + MARK_WIDTH).trim()).toBe("│");
      expect(box[4]).toContain(`${MARK_ROWS[3]!.text}  model oci:openai.gpt-4.1`);
      expect(box[5]).toContain(`${MARK_ROWS[4]!.text}  mode  Ask before changes`);
      expect(box[6]).toContain(`${MARK_ROWS[5]!.text}  cwd   ~/project`);
      expect(rows.join("\n")).not.toContain("●");
      expect(rows[8]).toBe(`  ${BANNER_HINT}`);
    }
  });

  it("says Locus Code, and under it the official name of the SDK it is part of", () => {
    expect(OFFICIAL_NAME).toBe("Oracle Generative AI – Multi-Agent Locus SDK");
    expect(BANNER_HINT).toBe("/help for commands · @ to mention a file · ! to run a command");
    const rows = renderBanner(opened(), ctx(100, true)).map(lineText);
    const name = rows.findIndex((row) => row.includes("Locus Code  v0.1.0"));
    expect(rows[name + 1]).toContain(OFFICIAL_NAME);
  });

  it("breaks the official name at its dash where one line has no room", () => {
    const rows = renderBanner(opened(), ctx(MARK_MIN_COLUMNS, true)).map(lineText);
    expect(rows[2]).toContain(`${MARK_ROWS[1]!.text}  Oracle Generative AI –`);
    expect(rows[3]).toContain(`${MARK_ROWS[2]!.text}  Multi-Agent Locus SDK`);
    // One row more than the mark has: the last one has no mark, and the text stays in line.
    expect(rows[7]).toMatch(/^│ {15}cwd {3}~\/project +│$/);
    expect(rows[8]!.startsWith("╰")).toBe(true);
    for (const row of rows.slice(0, 9)) expect(textWidth(row)).toBe(MARK_MIN_COLUMNS);
  });

  it("keeps a long directory inside the box next to the mark", () => {
    const deep = `/home/dev/${"a-rather-long-directory-name/".repeat(6)}project`;
    const rows = renderBanner(opened(deep), ctx(80, true)).map(lineText);
    for (const row of rows.slice(0, 8)) expect(textWidth(row)).toBe(68);
    expect(rows[6]).toMatch(/cwd {3}….*project +│$/);
  });

  it("stays compact without the mark", () => {
    const rows = renderBanner(opened(), ctx(50, false)).map(lineText);
    expect(rows.join("\n")).not.toMatch(BRAILLE);
    // Two borders around six rows; the hint below wraps at this width.
    expect(rows[7]!.startsWith("╰")).toBe(true);
    expect(rows.slice(8).join(" ")).toContain("/help for commands · @ to mention a file");
    expect(rows[1]).toContain("│ ● Locus Code  v0.1.0");
    expect(rows[2]).toContain(`│   ${OFFICIAL_NAME}`);
    expect(rows[4]).toContain("│   model oci:openai.gpt-4.1");
    for (const row of rows.slice(0, 8)) expect(textWidth(row)).toBe(50);
  });

  it("adds nothing when there is nothing to say", () => {
    const told = reduce(opened(), { type: "status", status: { instructions: ["AGENTS.md"] } });
    for (const state of [opened(), told]) {
      const text = renderBanner(state, ctx(80, true)).map(lineText).join("\n");
      expect(text).not.toContain("Tips for getting started");
      expect(text).not.toContain("Recent sessions");
    }
  });

  it("says how to give the agent its notes in a project that has none", () => {
    const state = reduce(opened(), { type: "status", status: { instructions: [] } });
    const rows = renderBanner(state, ctx(80, true)).map(lineText);
    const title = rows.findIndex((row) => row.includes("Tips for getting started"));
    expect(title).toBe(8);
    expect(rows[7]!.slice(1, -1).trim()).toBe("");
    expect(rows[9]).toContain("/init writes AGENTS.md");
    expect(rows.at(-2)!.startsWith("╰")).toBe(true);
    for (const row of rows.slice(0, -1)) expect(textWidth(row)).toBe(68);
  });

  it("says so when it was started in the home folder", () => {
    const home = reduce(opened("/home/dev"), { type: "status", status: { instructions: [] } });
    const text = renderBanner(home, ctx(80, true)).map(lineText).join("\n");
    expect(text).toContain("This is your home folder.");
    expect(text).not.toContain("/init");
  });

  it("lists the sessions the folder already has, newest first, and not the open one", () => {
    const sessions = ["s1", "s2", "s3", "s4", "s5"].map((id, index) => ({
      id,
      title: `task number ${index + 1} ${"with a long title ".repeat(6)}`,
      when: `${index + 1}h ago`,
    }));
    const state = reduce(opened(), { type: "recent_sessions", sessions });
    const rows = renderBanner(state, ctx(80, true)).map(lineText);
    const title = rows.findIndex((row) => row.includes("Recent sessions"));
    // s1 is the session that is open: the three after it are listed.
    expect(rows[title + 1]).toMatch(/^│ 2h ago {4}task number 2 .*… │$/);
    expect(rows[title + 2]).toContain("3h ago    task number 3");
    expect(rows[title + 3]).toContain("4h ago    task number 4");
    expect(rows[title + 4]).toContain("/resume opens one of them");
    expect(rows[title + 5]!.startsWith("╰")).toBe(true);
    expect(rows.join("\n")).not.toContain("task number 1");
    expect(rows.join("\n")).not.toContain("task number 5");
    for (const row of rows.slice(0, -1)) expect(textWidth(row)).toBe(68);
    for (const row of rows) expect(textWidth(row)).toBeLessThanOrEqual(80);
  });

  it("is drawn with the mark on a large UTF-8 terminal and without it otherwise", async () => {
    const wide = await startSession({ columns: 80, rows: 24 });
    expect(wide.screen()).toContain(`│ ${MARK_ROWS[0]!.text}  Locus Code  v0.1.0`);
    expect(wide.screen()).toContain(MARK_ROWS[3]!.text);
    expect(wide.screen()).not.toContain("● Locus Code");

    const narrow = await startSession({ columns: 50, rows: 24 });
    expect(narrow.screen()).toContain("│ ● Locus Code  v0.1.0");
    expect(narrow.screen()).not.toMatch(BRAILLE);

    const short = await startSession({ columns: 80, rows: 15 });
    expect(short.screen()).toContain("│ ● Locus Code  v0.1.0");

    const dumb = await startSession({
      columns: 120,
      rows: 40,
      env: { LANG: "en_US.UTF-8", TERM: "dumb" },
    });
    expect(dumb.screen()).toContain("│ ● Locus Code  v0.1.0");
    expect(dumb.screen()).not.toMatch(BRAILLE);

    // A locale that is not UTF-8. Windows names none: there the terminal decides.
    const latin = await startSession({
      columns: 120,
      rows: 40,
      env: { LANG: "en_US.ISO8859-1", ...(process.platform === "win32" ? {} : { TERM: "xterm" }) },
    });
    expect(latin.screen()).not.toMatch(BRAILLE);
  });
});
