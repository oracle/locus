// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

import chalk from "chalk";
import { afterEach, describe, expect, it } from "vitest";
import {
  applyColorEnvironment,
  colorLevel,
  lineToAnsi,
  noColorRequested,
} from "../src/render/ansi";
import { renderDiff } from "../src/render/diff";
import { capOutput, OUTPUT_LIMIT } from "../src/render/format";
import { lineText, type Line } from "../src/render/text";
import type { Action } from "../src/state/actions";
import { initialState, reduce } from "../src/state/reducer";
import { partition } from "../src/state/selectors";
import type { AppState } from "../src/state/types";
import type { RenderContext } from "../src/ui/itemParts";
import { renderBlock } from "../src/ui/items";

function ctx(width: number, extra: Partial<RenderContext> = {}): RenderContext {
  return {
    width,
    detail: false,
    color: false,
    tint: false,
    background: "dark",
    home: "/home/dev",
    frame: -1,
    now: 60_000,
    awaiting: new Set(),
    ...extra,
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

/** Renders the last item of a state the way the transcript prints it. */
function lastRows(state: AppState, context: RenderContext): string[] {
  const { fixed, live } = partition(state);
  const blocks = [...fixed, ...live];
  return renderBlock(blocks[blocks.length - 1]!, state, context).map(lineText);
}

function shell(output: string): AppState {
  const actions: Action[] = [
    { type: "shell_started", key: "sh1", command: "make" },
    { type: "shell_finished", key: "sh1", output, exitCode: 0, error: null },
  ];
  return actions.reduce(reduce, opened());
}

function tool(kind: string, text: string): AppState {
  const update = (payload: Record<string, unknown>): Action => ({
    type: "session_update",
    update: payload,
    now: 2000,
  });
  const actions: Action[] = [
    update({
      sessionUpdate: "tool_call",
      toolCallId: "c1",
      title: "Tool(x)",
      kind,
      status: "pending",
    }),
    update({
      sessionUpdate: "tool_call_update",
      toolCallId: "c1",
      status: "completed",
      content: [{ type: "content", content: { type: "text", text } }],
    }),
  ];
  return actions.reduce(reduce, opened());
}

describe("the output of a ! command", () => {
  it("keeps one very long line to a few rows and says what is missing", () => {
    const rows = lastRows(shell(`${"x".repeat(100_000)}\n`), ctx(80));
    expect(rows.length).toBeLessThanOrEqual(6);
    expect(rows.join("\n")).toMatch(/… 99,\d{3} characters not shown \(ctrl\+o to expand\)/);
    for (const row of rows) expect(row.length).toBeLessThanOrEqual(80);
  });

  it("budgets rows, not lines: long lines at the end do not push a screenful", () => {
    const output = `${Array.from({ length: 40 }, (_, i) => `line ${i + 1}`).join("\n")}\n${"y".repeat(5000)}\n${"z".repeat(5000)}\n`;
    const rows = lastRows(shell(output), ctx(80));
    // A blank row, the command row, the count of earlier lines, and at most thirty rows of output.
    expect(rows.length).toBeLessThanOrEqual(1 + 1 + 1 + 30);
    expect(rows.join("\n")).toContain("lines (ctrl+o to expand)");
    expect(rows.join("\n")).toContain("line 40");
    expect(rows.some((row) => row.endsWith("line 1"))).toBe(false);
    expect(rows.filter((row) => row.includes("characters not shown"))).toHaveLength(2);
  });

  it("shows thirty short lines and counts the earlier ones, as before", () => {
    const rows = lastRows(
      shell(Array.from({ length: 100 }, (_, i) => `row ${i + 1}`).join("\n")),
      ctx(80),
    );
    expect(rows.join("\n")).toContain("… +70 lines (ctrl+o to expand)");
    expect(rows.filter((row) => /row \d+$/.test(row))).toHaveLength(30);
    expect(rows[rows.length - 1]).toContain("row 100");
  });

  it("shows everything in detail mode", () => {
    const rows = lastRows(shell(`${"x".repeat(5000)}\n`), ctx(80, { detail: true }));
    expect(rows.join("").split("x").length - 1).toBe(5000);
    expect(rows.join("\n")).not.toContain("not shown");
  });

  it("cuts what an engine did not bound, in the middle", () => {
    expect(capOutput("short")).toBe("short");
    const capped = capOutput(`START${"x".repeat(100_000)}END`);
    expect(capped.length).toBeLessThan(OUTPUT_LIMIT + 60);
    expect(capped.startsWith("START")).toBe(true);
    expect(capped.endsWith("END")).toBe(true);
    expect(capped).toContain("\n… 70,008 characters not shown …\n");
  });
});

describe("carriage returns", () => {
  it("are shown in file content, so a numbered line keeps its number", () => {
    const rows = lastRows(tool("read", "     1\tover\rwrite\n     2\tsecond line\n"), ctx(80));
    expect(rows.some((row) => /1\s+over␍write/.test(row))).toBe(true);
    expect(rows.some((row) => /2\s+second line/.test(row))).toBe(true);
    expect(rows.join("\n")).not.toContain("\r");
  });

  it("leave CRLF files as they look", () => {
    const rows = lastRows(tool("read", "     1\tfirst\r\n     2\tsecond\r\n"), ctx(80));
    expect(rows.join("\n")).not.toContain("␍");
    expect(rows.some((row) => /1\s+first$/.test(row))).toBe(true);
  });

  it("still overwrite in the output of a command", () => {
    const rows = lastRows(tool("execute", "10%\r50%\r100%\ndone\n"), ctx(80));
    expect(rows.join("\n")).toContain("100%");
    expect(rows.join("\n")).not.toContain("␍");
    expect(rows.join("\n")).not.toContain("50%");
  });

  it("are shown in a diff, and CRLF line ends are not", () => {
    const rows = renderDiff(
      { path: "/w/a.txt", oldText: "a\r\nb\r\n", newText: "a\r\nB\rX\r\n" },
      80,
      { maxLines: null, tint: false, background: "dark" },
    ).map((ln: Line) => lineText(ln));
    expect(rows.some((row) => row.includes("B␍X"))).toBe(true);
    expect(rows.filter((row) => row.includes("␍"))).toHaveLength(1);
    expect(rows.join("\n")).not.toContain("\r");
  });
});

describe("NO_COLOR", () => {
  const level = chalk.level;
  afterEach(() => {
    chalk.level = level;
  });

  it("is honoured for any value but the empty string", () => {
    expect(noColorRequested({ NO_COLOR: "1" })).toBe(true);
    expect(noColorRequested({ NO_COLOR: "true" })).toBe(true);
    expect(noColorRequested({ NO_COLOR: "0" })).toBe(true);
    expect(noColorRequested({ NO_COLOR: "" })).toBe(false);
    expect(noColorRequested({})).toBe(false);
    // An explicit request for colour wins, as it does in Node.
    expect(noColorRequested({ NO_COLOR: "1", FORCE_COLOR: "3" })).toBe(false);
  });

  it("leaves no escape sequence in what is written", () => {
    const line: Line = [
      { text: "warn", style: { fg: "#ff8800", bold: true } },
      { text: " plain" },
      { text: " dim", style: { dim: true, underline: true } },
    ];
    chalk.level = 3;
    expect(lineToAnsi(line)).toContain("\u001b[");
    applyColorEnvironment({ NO_COLOR: "1" });
    expect(colorLevel()).toBe(0);
    expect(lineToAnsi(line)).toBe("warn plain dim");
    chalk.level = 3;
    applyColorEnvironment({ NO_COLOR: "" });
    expect(colorLevel()).toBe(3);
  });
});
