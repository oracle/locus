// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * What a person is asked to approve is drawn whole: the approval dialog shows
 * every character the engine holds, and cuts nothing. The commands here only
 * print words.
 */

import { describe, expect, it } from "vitest";
import { lineText } from "../src/render/text";
import { initialState, reduce } from "../src/state/reducer";
import type { AppState, PermissionRequest } from "../src/state/types";
import { permissionView } from "../src/ui/permissionView";
import type { FrameContext } from "../src/ui/widgets";

/** Direction marks, zero-width characters and the like: nothing a terminal draws. */
const DRAWS_NOTHING = /[\p{Default_Ignorable_Code_Point}\p{Bidi_Control}]/u;
/** An operating system command: an escape sequence whose text a terminal does not draw. */
const UNDRAWN = "\u001b]0;echo hidden-part\u0007";

function frame(width: number): FrameContext {
  return {
    width,
    rows: 80,
    detail: false,
    color: false,
    tint: false,
    background: "dark",
    home: "/home/dev",
    frame: 3,
    now: 60_000,
    awaiting: new Set(),
  };
}

function opened(): AppState {
  return reduce(initialState({ cwd: "/home/dev/project", clientVersion: "0.1.0" }), {
    type: "session_opened",
    sessionId: "s1",
    modes: null,
    configOptions: null,
    meta: {},
    resumed: false,
    now: 1000,
  });
}

function request(over: Partial<PermissionRequest>): PermissionRequest {
  return {
    id: "p1",
    toolCallId: "c1",
    title: "Bash(echo)",
    kind: "execute",
    tool: "bash",
    rawInput: {},
    content: [],
    reason: null,
    options: [
      { optionId: "allow_once", name: "Yes", kind: "allow_once" },
      { optionId: "reject_once", name: "No", kind: "reject_once" },
    ],
    ...over,
  };
}

/** The rows of the dialog, without its box. */
function dialogRows(over: Partial<PermissionRequest>, width = 100): string[] {
  const asked = request(over);
  const view = permissionView(
    asked,
    { id: asked.id, selected: 0, feedback: null, scroll: 0 },
    { index: 1, total: 1 },
    opened(),
    frame(width),
    70,
  );
  return view.lines.map((line) => lineText(line).replace(/^│ /, "").replace(/ │$/, "").trimEnd());
}

function dialog(over: Partial<PermissionRequest>, width = 100): string {
  return dialogRows(over, width).join("\n");
}

/** Rows joined with all white space taken out: what a wrapped text reads as. */
function squashed(rows: string[]): string {
  return rows.join("").replace(/\s+/g, "");
}

describe("a command in the approval dialog", () => {
  const command = (text: string): string => dialog({ rawInput: { command: text } });

  it("shows what stands before a carriage return", () => {
    expect(command("echo first-part\recho second-part")).toContain(
      "echo first-part␍echo second-part",
    );
  });

  it("shows a carriage return at the end of a line: a shell takes it as a character", () => {
    const text = command("echo one\r\necho two\r");
    expect(text).toContain("echo one␍");
    expect(text).toContain("echo two␍");
  });

  it("shows the text of an escape sequence instead of dropping it", () => {
    const text = command(`echo one ${UNDRAWN} echo two`);
    expect(text).toContain("echo one ␛]0;echo hidden-part␇ echo two");
    expect(text).not.toContain("\u001b");
  });

  it("shows the control characters a terminal would obey", () => {
    expect(command("echo ab\b\bcd\u007f\u009b")).toContain("echo ab␈␈cd␡‹U+009B›");
  });

  it("shows a character that turns the direction of the text", () => {
    const text = command("echo \u202etxt.eton\u202c done");
    expect(text).toContain("echo ‹U+202E›txt.eton‹U+202C› done");
    expect(text).not.toMatch(DRAWS_NOTHING);
  });

  it("shows a character of no width", () => {
    const text = command("echo se\u200bcond \u2066third\u2069 four\u00adteen\ufeff");
    expect(text).toContain("echo se‹U+200B›cond ‹U+2066›third‹U+2069› four‹U+00AD›teen‹U+FEFF›");
    expect(text).not.toMatch(DRAWS_NOTHING);
  });

  it("draws an emoji as it is: its joiners and selectors are part of the picture", () => {
    const emoji = "echo \u26a0\ufe0f \u{1f469}\u200d\u{1f4bb} 1\ufe0f\u20e3";
    expect(command(emoji)).toContain(emoji);
  });

  it("shows a joiner or a tag that is not part of an emoji", () => {
    const text = command("echo a\u200db \u{1f600}\u{e0041}\u{e0042}");
    expect(text).toContain("echo a‹U+200D›b \u{1f600}‹U+E0041›‹U+E0042›");
    expect(text).not.toMatch(DRAWS_NOTHING);
  });

  it("shows the same for what the agent says the command does", () => {
    const text = dialog({
      rawInput: { command: "echo done", description: `Print ${UNDRAWN} a \u202eword` },
    });
    expect(text).toContain("Print ␛]0;echo hidden-part␇ a ‹U+202E›word");
  });
});

describe("the other parts of the approval dialog", () => {
  it("show an address whole", () => {
    const text = dialog({
      kind: "fetch",
      tool: "web_fetch",
      title: "Fetch(example)",
      rawInput: { url: "https://first.example/a\rhttps://second.example/b\u202e" },
    });
    expect(text).toContain("https://first.example/a␍https://second.example/b‹U+202E›");
  });

  it("show the path of a file change whole", () => {
    const text = dialog({
      kind: "edit",
      tool: "write",
      title: "Write(notes)",
      content: [
        {
          type: "diff",
          path: "/home/dev/project/first.txt\rsecond.txt",
          oldText: null,
          newText: "one\n",
        },
      ],
    });
    expect(text).toContain("first.txt␍second.txt");
  });

  it("show every character of the lines a file change adds", () => {
    const text = dialog({
      kind: "edit",
      tool: "write",
      title: "Write(run.sh)",
      content: [
        {
          type: "diff",
          path: "/home/dev/project/run.sh",
          oldText: null,
          newText: `echo one ${UNDRAWN}\r\necho \u202etwo\r\necho \u26a0\ufe0f three\r\n`,
        },
      ],
    });
    expect(text).toContain("echo one ␛]0;echo hidden-part␇");
    expect(text).toContain("echo ‹U+202E›two");
    expect(text).toContain("echo \u26a0\ufe0f three");
    // The line ends of the file are line ends, not characters of its lines.
    expect(text).not.toContain("␍");
    expect(text).not.toContain("\r");
  });

  it("show an answer whole: it can name what is allowed from now on", () => {
    const text = dialog({
      rawInput: { command: "echo done" },
      options: [
        {
          optionId: "allow_always",
          name: "Yes, and don't ask again for echo first-part\recho second-part",
          kind: "allow_always",
        },
        { optionId: "reject_once", name: "No", kind: "reject_once" },
      ],
    });
    expect(text).toContain("don't ask again for echo first-part␍echo second-part");
  });

  it("show the reason whole", () => {
    const text = dialog({
      rawInput: { command: "echo done" },
      reason: "a rule asks for first-part\rsecond-part",
    });
    expect(text).toContain("a rule asks for first-part␍second-part");
  });

  it("show a plan whole", () => {
    const text = dialog({
      kind: "switch_mode",
      tool: "exit_plan_mode",
      title: "Ready to \u202ecode?",
      content: [
        { type: "text", text: `## Plan\n\n1. Read ${UNDRAWN} the module\n2. Change \u202eit` },
      ],
    });
    expect(text).toContain("Ready to ‹U+202E›code?");
    expect(text).toContain("1. Read ␛]0;echo hidden-part␇ the module");
    expect(text).toContain("2. Change ‹U+202E›it");
  });

  it("show a plan whole where it names a character by its number", () => {
    const text = dialog({
      kind: "switch_mode",
      tool: "exit_plan_mode",
      title: "Ready to code?",
      content: [
        {
          type: "text",
          text: [
            "1. Read the first-part&#13;second-part",
            "2. Change &#x202e;it and `third&#00000013;fourth`",
            "3. See [the fifth&#x0D;sixth](https://first.example/a&#13;b)",
          ].join("\n"),
        },
      ],
    });
    expect(text).toContain("1. Read the first-part␍second-part");
    expect(text).toContain("2. Change ‹U+202E›it and third␍fourth");
    expect(text).toContain("3. See the fifth␍sixth (https://first.example/a␍b)");
    expect(text).not.toMatch(DRAWS_NOTHING);
  });
});

describe("the dialog of a tool that is not a command", () => {
  const tool = (over: Partial<PermissionRequest>, width = 100): string[] =>
    dialogRows(
      { kind: "other", tool: "mcp__db__query", title: "db.query(select)", ...over },
      width,
    );

  it("wraps a long argument line instead of cutting it", () => {
    const sql = `select ${"a_column, ".repeat(40)}the_last_column from the_marker_table`;
    const rows = tool({ rawInput: { sql, limit: 5 } }, 80);
    expect(squashed(rows)).toContain(`"sql":"${sql}",`.replace(/\s+/g, ""));
    expect(rows.join("\n")).toContain('"limit": 5');
    expect(rows.join("\n")).not.toContain("…");
    for (const row of rows) expect(row.length).toBeLessThanOrEqual(80);
  });

  it("lists every argument, however many there are", () => {
    const input = Object.fromEntries(Array.from({ length: 30 }, (_, i) => [`key_${i + 1}`, i]));
    const text = tool({ rawInput: input }).join("\n");
    for (let i = 1; i <= 30; i += 1) expect(text).toContain(`"key_${i}": ${i - 1}`);
  });

  it("shows arguments that are one text whole", () => {
    const text = tool({ rawInput: `first-part\rsecond-part ${UNDRAWN} \u202ethird` }).join("\n");
    expect(text).toContain("first-part␍second-part ␛]0;echo hidden-part␇ ‹U+202E›third");
  });

  it("shows what stands in the arguments, also where JSON does not escape it", () => {
    const text = tool({ rawInput: { query: "one\u202e two\u200b three\u009b" } }).join("\n");
    expect(text).toContain('"query": "one‹U+202E› two‹U+200B› three‹U+009B›"');
    expect(text).not.toMatch(DRAWS_NOTHING);
  });

  it("shows its title whole", () => {
    const text = tool({ title: "db.query(first-part\rsecond-part\u202e)", rawInput: {} }).join(
      "\n",
    );
    expect(text).toContain("db.query(first-part␍second-part‹U+202E›)");
  });

  it("shows the text it was sent whole, and wraps its long lines", () => {
    const long = `step ${"and_then_".repeat(30)}the_last_step`;
    const rows = tool(
      {
        content: [
          { type: "text", text: `step one ${UNDRAWN}\r\nstep \u202etwo\rstep three\r\n${long}` },
        ],
      },
      80,
    );
    const text = rows.join("\n");
    expect(text).toContain("step one ␛]0;echo hidden-part␇");
    expect(text).toContain("step ‹U+202E›two␍step three");
    expect(squashed(rows)).toContain(long.replace(/\s+/g, ""));
    // A line end of the text is a line end: only the carriage return inside a line shows.
    expect(text.split("␍")).toHaveLength(2);
  });
});
