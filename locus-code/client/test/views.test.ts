// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

import { describe, expect, it } from "vitest";
import { Controller } from "../src/app/controller";
import { auditRows, costRows, statusRows } from "../src/app/report";
import { editorFromText, insertImage, insertText, EMPTY_EDITOR } from "../src/input/buffer";
import { memoryHistory } from "../src/input/history";
import { lineText, lineWidth, type Line } from "../src/render/text";
import type { Action } from "../src/state/actions";
import { initialState, reduce } from "../src/state/reducer";
import { partition, runningAgents } from "../src/state/selectors";
import type { AppState, PermissionRequest, QuestionRequest } from "../src/state/types";
import { agentTranscript } from "../src/ui/agentsView";
import { composerView } from "../src/ui/composerView";
import { Interaction } from "../src/ui/interaction";
import type { RenderContext } from "../src/ui/itemParts";
import { renderBlock } from "../src/ui/items";
import { permissionView } from "../src/ui/permissionView";
import { questionView } from "../src/ui/questionView";
import { newPermissionUi, newQuestionUi, type UiState } from "../src/ui/state";
import { statusRow, workingLine } from "../src/ui/statusView";
import { dedent } from "../src/ui/toolItems";
import { renderLive } from "../src/ui/views";
import { windowRows, type FrameContext } from "../src/ui/widgets";

const LONG = "a-very-long-token-without-any-space-".repeat(8);

function ctx(width: number, rows = 40, extra: Partial<FrameContext> = {}): FrameContext {
  return {
    width,
    rows,
    detail: false,
    color: false,
    tint: false,
    background: "dark",
    home: "/home/dev",
    frame: 3,
    now: 60_000,
    awaiting: new Set(),
    ...extra,
  };
}

function run(state: AppState, ...actions: Action[]): AppState {
  return actions.reduce(reduce, state);
}

const update = (payload: Record<string, unknown>): Action => ({
  type: "session_update",
  update: payload,
  now: 2000,
});

const CWD = "/home/dev/a/rather/deep/project/directory/name";

function baseState(): AppState {
  return run(initialState({ cwd: CWD, clientVersion: "0.1.0" }), {
    type: "session_opened",
    sessionId: "s1",
    modes: {
      currentModeId: "accept-edits",
      availableModes: [
        { id: "default", name: "Ask before changes" },
        { id: "accept-edits", name: "Accept edits" },
      ],
    },
    configOptions: [
      {
        id: "model",
        category: "model",
        currentValue: "oci:openai.gpt-4.1",
        options: [{ value: "oci:openai.gpt-4.1", name: "GPT-4.1" }],
      },
    ],
    meta: { contextUsed: 52_000, contextSize: 128_000, costUsd: 1.2345 },
    resumed: false,
    now: 1000,
  });
}

/** A transcript with one of everything, some of it very wide. */
function busyState(): AppState {
  const diff = {
    type: "diff",
    path: "/home/dev/a/rather/deep/project/directory/name/src/module/file.py",
    oldText: `x = 1\n${LONG}\n`,
    newText: `x = 2\n${LONG}!\ny = 3\n`,
  };
  return run(
    baseState(),
    {
      type: "prompt_started",
      text: `please look at ${LONG} and 日本語のテキストも含めて`,
      now: 1000,
    },
    update({
      sessionUpdate: "agent_thought_chunk",
      content: {
        type: "text",
        text: `thinking about ${LONG}\nsecond line\nthird\nfourth\nfifth\nsixth`,
      },
      messageId: "t",
    }),
    update({
      sessionUpdate: "agent_message_chunk",
      content: {
        type: "text",
        text: `# Heading ${LONG}\n\n| a | b |\n|---|---|\n| ${LONG} | 2 |\n\n\`\`\`py\nprint("${LONG}")\n\`\`\`\n\nDone.\n\n`,
      },
      messageId: "m",
    }),
    update({
      sessionUpdate: "tool_call",
      toolCallId: "c1",
      title: `Bash(${LONG})`,
      kind: "execute",
      status: "pending",
      content: [{ type: "content", content: { type: "text", text: `${LONG}\n`.repeat(12) } }],
    }),
    update({
      sessionUpdate: "tool_call_update",
      toolCallId: "c1",
      status: "completed",
      _meta: { locus: { summary: `exit 0 · ${LONG}` } },
    }),
    update({
      sessionUpdate: "tool_call",
      toolCallId: "c2",
      title: "Edit(src/module/file.py)",
      kind: "edit",
      status: "pending",
      content: [diff],
    }),
    update({
      sessionUpdate: "tool_call_update",
      toolCallId: "c2",
      status: "completed",
      content: [diff],
      _meta: { locus: { summary: "+2 −1" } },
    }),
    update({
      sessionUpdate: "tool_call",
      toolCallId: "task",
      title: `Task(${LONG})`,
      kind: "other",
      status: "pending",
    }),
    update({ sessionUpdate: "tool_call_update", toolCallId: "task", status: "in_progress" }),
    ...["k1", "k2", "k3", "k4", "k5"].map((id) =>
      update({
        sessionUpdate: "tool_call",
        toolCallId: id,
        title: `Read(${LONG}/${id})`,
        kind: "read",
        status: "in_progress",
        _meta: { locus: { parentToolCallId: "task" } },
      }),
    ),
    update({
      sessionUpdate: "plan",
      entries: [
        { content: `step one ${LONG}`, status: "completed" },
        { content: "step two", status: "in_progress" },
        { content: "step three", status: "pending" },
      ],
    }),
    update({
      sessionUpdate: "notice",
      severity: "warning",
      title: `Retrying ${LONG}`,
      description: `429 ${LONG}`,
    }),
    { type: "add_error", message: `failed: ${LONG}`, detail: `${LONG}\ntrace` },
    {
      type: "add_info",
      title: "Status",
      rows: [
        ["Model", LONG],
        ["Directory", `/home/dev/${LONG}`],
      ],
    },
    { type: "queue_push", text: `queued ${LONG}`, shell: false },
  );
}

function uiFor(app: AppState): { ui: UiState; interaction: Interaction } {
  const controller = new Controller({ cwd: app.cwd, clientVersion: "0.1.0" });
  const interaction = new Interaction(controller, { history: memoryHistory() });
  return { ui: interaction.getState(), interaction };
}

const permission: PermissionRequest = {
  id: "p1",
  toolCallId: "c9",
  title: "Edit(src/module/file.py)",
  kind: "edit",
  tool: "edit",
  rawInput: { path: "src/module/file.py" },
  content: [
    {
      type: "diff",
      path: "/home/dev/p/src/module/file.py",
      oldText: "a\n".repeat(80),
      newText: `b ${LONG}\n`.repeat(80),
    },
  ],
  reason: "a permission rule asks for it",
  options: [
    { optionId: "allow_once", name: "Yes", kind: "allow_once" },
    {
      optionId: "allow_always",
      name: `Yes, and don't ask again for ${LONG}`,
      kind: "allow_always",
    },
    {
      optionId: "reject_once",
      name: "No, and tell the agent what to do instead",
      kind: "reject_once",
    },
  ],
};

const question: QuestionRequest = {
  id: "q1",
  toolCallId: "ask",
  questions: [
    {
      question: `Which one, given ${LONG}?`,
      header: "Pick",
      multiSelect: true,
      options: [
        { label: "first", description: LONG },
        { label: LONG, description: "short" },
      ],
    },
    {
      question: "Second?",
      header: "Other",
      multiSelect: false,
      options: [{ label: "yes", description: "" }],
    },
  ],
};

function expectFits(lines: Line[], width: number, label: string): void {
  for (const ln of lines)
    expect(lineWidth(ln), `${label} at ${width}: ${lineText(ln)}`).toBeLessThanOrEqual(width);
}

describe("every line fits the terminal, from 60 to 200 columns", () => {
  const widths = [60, 61, 72, 80, 99, 100, 120, 133, 160, 200];

  it("transcript blocks", () => {
    const app = busyState();
    const { fixed, live } = partition(app);
    expect(fixed.length + live.length).toBeGreaterThan(8);
    for (const width of widths) {
      for (const detail of [false, true]) {
        for (const tint of [false, true]) {
          const context: RenderContext = ctx(width, 40, { detail, tint, color: tint });
          for (const block of [...fixed, ...live])
            expectFits(renderBlock(block, app, context), width, block.key);
        }
      }
    }
  });

  it("a notice with a listing keeps its lines, and a plain one stays on one row", () => {
    const listing = `Artifacts\n  report.md  Migration report\n\nFindings (1 finding: 1 serious)\n  1. serious  src/calc.py:2\n     ${LONG}`;
    const app = run(
      baseState(),
      update({
        sessionUpdate: "notice",
        severity: "info",
        title: "Produced: 1 artifact, 1 finding: 1 serious",
        description: listing,
      }),
      update({
        sessionUpdate: "notice",
        severity: "info",
        title: "Memory: 2 notes",
        description: "Build (project); Short answers (user).",
      }),
    );
    const { fixed, live } = partition(app);
    const rows = [...fixed, ...live]
      .flatMap((block) => renderBlock(block, app, ctx(80)))
      .map(lineText);
    const at = rows.findIndex((row) => row.includes("Produced: 1 artifact"));
    expect(rows[at]).not.toContain("Artifacts");
    expect(rows[at + 1]).toBe("  Artifacts");
    expect(rows[at + 2]).toBe("    report.md  Migration report");
    expect(rows[at + 3]?.trim()).toBe("");
    expect(rows[at + 4]).toBe("  Findings (1 finding: 1 serious)");
    expect(rows[at + 5]).toBe("    1. serious  src/calc.py:2");
    expect(
      rows.some((row) => row.includes("Memory: 2 notes  Build (project); Short answers (user).")),
    ).toBe(true);
    for (const width of widths)
      for (const block of [...fixed, ...live])
        expectFits(renderBlock(block, app, ctx(width)), width, block.key);
  });

  it("the live frame with the composer, a menu, a long draft", () => {
    const app = busyState();
    for (const width of widths) {
      const { ui } = uiFor(app);
      const withDraft: UiState = {
        ...ui,
        editor: editorFromText(`draft ${LONG} 日本語 ${"word ".repeat(60)}`),
      };
      const withMenu: UiState = {
        ...ui,
        editor: editorFromText("/"),
        menu: {
          kind: "slash",
          selected: 1,
          from: 0,
          to: 1,
          items: Array.from({ length: 12 }, (_, i) => ({
            value: `cmd${i}`,
            label: `/cmd${i} [${LONG}]`,
            detail: LONG,
          })),
        },
      };
      for (const state of [
        ui,
        withDraft,
        withMenu,
        { ...ui, shellMode: true },
        { ...ui, hint: { text: `hint ${LONG}`, until: 99_999_999 } },
      ]) {
        const frame = renderLive(app, state, partition(app).live, ctx(width, 30));
        expectFits(frame.lines, width, "live");
        // The frame stays shorter than the screen and the cursor inside it.
        expect(frame.lines.length).toBeLessThanOrEqual(29);
        expect(frame.cursor).not.toBeNull();
        expect(frame.cursor!.x).toBeLessThan(width);
        expect(frame.cursor!.y).toBeLessThan(frame.lines.length);
      }
    }
  });

  it("the permission dialog and the question dialog", () => {
    for (const width of widths) {
      for (const rows of [24, 40]) {
        const asking = run(busyState(), { type: "permission_requested", request: permission });
        const { ui } = uiFor(asking);
        for (const state of [
          ui,
          {
            ...ui,
            permission: {
              id: "p1",
              selected: 2,
              feedback: insertText(EMPTY_EDITOR, `do this instead ${LONG}`),
              scroll: 0,
            },
          },
        ]) {
          const frame = renderLive(asking, state, [], ctx(width, rows));
          expectFits(frame.lines, width, "permission");
          expect(frame.lines.length).toBeLessThanOrEqual(rows - 1);
          const text = frame.lines.map(lineText).join("\n");
          expect(text).toContain("Do you want to proceed?");
          expect(text).toContain("3. No, and tell the agent what to do instead");
        }
        const questioning = run(busyState(), { type: "question_requested", request: question });
        const frame = renderLive(questioning, uiFor(questioning).ui, [], ctx(width, rows));
        expectFits(frame.lines, width, "question");
        expect(frame.lines.length).toBeLessThanOrEqual(rows - 1);
      }
    }
  });
});

describe("tool rows", () => {
  const rowsFor = (...actions: Action[]): string[] => {
    const app = run(baseState(), { type: "prompt_started", text: "go", now: 1000 }, ...actions, {
      type: "prompt_finished",
      stopReason: "end_turn",
      error: null,
      now: 3000,
    });
    const { fixed } = partition(app);
    return fixed.flatMap((block) => renderBlock(block, app, ctx(80))).map(lineText);
  };

  it("drops the indentation numbered file content arrives with", () => {
    expect(
      dedent([
        "     1\tdef add(a, b):".replace("\t", "  "),
        "     2      return a + b",
        "",
        "    10  x",
      ]),
    ).toEqual([" 1  def add(a, b):", " 2      return a + b", "", "10  x"]);
    expect(dedent(["a", "  b"])).toEqual(["a", "  b"]);
    expect(dedent(["", "  "])).toEqual(["", "  "]);
    const rows = rowsFor(
      update({
        sessionUpdate: "tool_call",
        toolCallId: "r",
        title: "Read(src/calc.py)",
        kind: "read",
        status: "in_progress",
      }),
      update({
        sessionUpdate: "tool_call_update",
        toolCallId: "r",
        status: "completed",
        content: [
          {
            type: "content",
            content: { type: "text", text: "     1\tdef add(a, b):\n     2\t    return a + b" },
          },
        ],
        _meta: { locus: { tool: "read", summary: "2 lines" } },
      }),
    );
    expect(rows).toContain("● Read(src/calc.py)");
    expect(rows).toContain("  ⎿  2 lines");
    expect(rows.some((row) => /^ {5}1 +def add\(a, b\):$/.test(row))).toBe(true);
    expect(rows.some((row) => /^ {5}2 +return a \+ b$/.test(row))).toBe(true);
  });

  it("shows what a running command has printed under the running row", () => {
    const started = update({
      sessionUpdate: "tool_call",
      toolCallId: "b",
      title: "Bash(make test)",
      kind: "execute",
      status: "in_progress",
      _meta: { locus: { tool: "bash" } },
    });
    const printed = (text: string): Action =>
      update({
        sessionUpdate: "tool_call_update",
        toolCallId: "b",
        status: "in_progress",
        content: [{ type: "content", content: { type: "text", text } }],
        _meta: { locus: { tool: "bash", live: true } },
      });
    // While the turn runs: what is still changing, as it is drawn.
    const whileRunning = (...actions: Action[]): string[] => {
      const app = run(baseState(), { type: "prompt_started", text: "go", now: 1000 }, ...actions);
      const { fixed, live } = partition(app);
      return [...fixed, ...live].flatMap((block) => renderBlock(block, app, ctx(80))).map(lineText);
    };
    expect(whileRunning(started)).toContain("  ⎿  Running…");

    const first = whileRunning(started, printed("collected 3 items\n"));
    expect(first).toContain("  ⎿  Running…");
    expect(first).toContain("     collected 3 items");

    // The end of a long output, as a terminal would show it.
    const long = Array.from({ length: 9 }, (_, i) => `test_${i + 1} passed`).join("\n");
    const more = whileRunning(started, printed("collected 3 items\n"), printed(long));
    expect(more).not.toContain("     collected 3 items");
    expect(more).not.toContain("     test_3 passed");
    expect(more).toContain("     test_4 passed");
    expect(more).toContain("     test_9 passed");
    expect(more.some((row) => row.includes("… +3 lines"))).toBe(true);

    const ended = rowsFor(
      started,
      printed(long),
      update({
        sessionUpdate: "tool_call_update",
        toolCallId: "b",
        status: "completed",
        content: [{ type: "content", content: { type: "text", text: "9 passed" } }],
        _meta: { locus: { tool: "bash", summary: "exit 0 · 2.0s" } },
      }),
    );
    expect(ended).toContain("  ⎿  exit 0 · 2.0s");
    expect(ended).toContain("     9 passed");
    expect(ended).not.toContain("  ⎿  Running…");
    expect(ended).not.toContain("     test_9 passed");
  });

  /** A turn with `count` subagents at work, each with `calls` calls of its own, the last one running. */
  function swarm(count: number, calls = 4): AppState {
    const actions: Action[] = [{ type: "prompt_started", text: "/swarm ship it", now: 1000 }];
    for (let n = 1; n <= count; n += 1) {
      actions.push(
        update({
          sessionUpdate: "tool_call",
          toolCallId: `t${n}`,
          title: `Task(Ship part ${n})`,
          kind: "think",
          status: "in_progress",
          rawInput: { description: `Ship part ${n}` },
          _meta: { locus: { tool: "task" } },
        }),
      );
      for (let k = 1; k <= calls; k += 1)
        actions.push(
          update({
            sessionUpdate: "tool_call",
            toolCallId: `t${n}k${k}`,
            title: `Bash(step ${k} of part ${n})`,
            kind: "execute",
            status: k === calls ? "in_progress" : "completed",
            _meta: { locus: { parentToolCallId: `t${n}`, agent: "general" } },
          }),
        );
    }
    return run(baseState(), ...actions);
  }

  const frameOf = (app: AppState, context: FrameContext): string[] =>
    renderLive(app, uiFor(app).ui, partition(app).live, context).lines.map(lineText);

  it("says what each subagent at work is doing under the input, one row each", () => {
    const text = frameOf(swarm(3), ctx(100, 40));
    const status = text.findIndex((ln) => ln.includes("accept edits on"));
    expect(text.slice(status + 1)).toEqual([
      "  ● Ship part 1 · general · 58s · 4 tool uses · Bash(step 4 of part 1)",
      "  ● Ship part 2 · general · 58s · 4 tool uses · Bash(step 4 of part 2)",
      "  ● Ship part 3 · general · 58s · 4 tool uses · Bash(step 4 of part 3)",
    ]);
    // The transcript keeps one row for each: its calls are not listed above the input.
    const above = text.slice(0, status);
    expect(above.filter((ln) => ln.includes("Task(Ship part"))).toHaveLength(3);
    expect(above.some((ln) => ln.includes("Bash(step"))).toBe(false);
    expect(above.some((ln) => ln.includes("earlier tool use"))).toBe(false);
  });

  it("names a subagent that has made no call yet, and drops the rows when all have reported", () => {
    const waiting = frameOf(swarm(1, 0), ctx(100, 40));
    expect(waiting[waiting.length - 1]).toBe("  ● Ship part 1 · 58s");
    expect(waiting.some((ln) => ln.includes("Running…") && ln.includes("⎿"))).toBe(false);

    const done = run(
      swarm(1),
      update({
        sessionUpdate: "tool_call_update",
        toolCallId: "t1",
        status: "completed",
        content: [{ type: "content", content: { type: "text", text: "Part 1 is shipped." } }],
      }),
    );
    const text = frameOf(done, ctx(100, 40));
    expect(text[text.length - 1]).toContain("accept edits on");
    const printed = partition(done)
      .fixed.flatMap((block) => renderBlock(block, done, ctx(100)))
      .map(lineText);
    expect(printed.some((ln) => ln.startsWith("  ⎿  Done (4 tool uses"))).toBe(true);
    expect(printed).toContain("     Part 1 is shipped.");
  });

  it("counts the subagents it has no row for, and gives the rows up on a short screen", () => {
    const many = frameOf(swarm(9), ctx(100, 60));
    const status = many.findIndex((ln) => ln.includes("accept edits on"));
    const rows = many.slice(status + 1);
    expect(rows).toHaveLength(6);
    expect(rows[4]).toContain("Ship part 5");
    expect(rows[5]).toBe("  ↓ 4 more");

    for (const width of [20, 40, 80]) {
      for (let rows = 2; rows <= 16; rows += 1) {
        const app = swarm(9);
        const frame = renderLive(app, uiFor(app).ui, partition(app).live, ctx(width, rows));
        const label = `swarm at ${width}x${rows}`;
        expect(frame.lines.length, label).toBeLessThanOrEqual(Math.max(1, rows - 1));
        for (const ln of frame.lines) expect(lineWidth(ln), label).toBeLessThanOrEqual(width);
        if (frame.cursor) expect(frame.cursor.y, label).toBeLessThan(frame.lines.length);
      }
    }
  });

  it("moves onto the subagents with Down, opens one with Enter and goes back with Esc", () => {
    const controller = new Controller({ cwd: "/home/dev/p", clientVersion: "0.1.0" });
    const interaction = new Interaction(controller, { history: memoryHistory() });
    const app = swarm(3);
    (controller as unknown as { getState: () => AppState }).getState = () => app;
    const press = (name: string): void => {
      interaction.handleKey({ name, text: "", ctrl: false, alt: false, shift: false });
    };
    const frame = (): string[] =>
      renderLive(app, interaction.getState(), partition(app).live, ctx(100, 40)).lines.map(
        lineText,
      );

    press("down");
    expect(interaction.getState().agents).toEqual({ selected: "t1", open: false, scroll: 0 });
    press("down");
    let text = frame();
    expect(text).toContain("  ↑↓ to select · enter to view · esc to go back");
    expect(text.some((ln) => ln.startsWith("❯ ● Ship part 2 · "))).toBe(true);

    press("enter");
    text = frame();
    expect(text).toContain("● Ship part 2 · general · 58s · 4 tool uses");
    expect(text.filter((ln) => ln.startsWith("  ● Bash(step"))).toHaveLength(4);
    // The other subagents keep their one row in the panel, and are not in the view.
    expect(text.some((ln) => ln.includes("Task(Ship part 1)"))).toBe(false);

    press("escape");
    expect(interaction.getState().agents).toEqual({ selected: "t2", open: false, scroll: 0 });
    press("up");
    press("up");
    expect(interaction.getState().agents).toBeNull();
    expect(frame().some((ln) => ln.includes("accept edits on"))).toBe(true);
  });

  it("gives the list's rows to an opened subagent's calls on a short screen", () => {
    const controller = new Controller({ cwd: "/home/dev/p", clientVersion: "0.1.0" });
    const interaction = new Interaction(controller, { history: memoryHistory() });
    const app = swarm(3);
    (controller as unknown as { getState: () => AppState }).getState = () => app;
    const press = (name: string): void => {
      interaction.handleKey({ name, text: "", ctrl: false, alt: false, shift: false });
    };
    const frame = (rows: number, width = 100): string[] =>
      renderLive(app, interaction.getState(), partition(app).live, ctx(width, rows)).lines.map(
        lineText,
      );
    press("down");
    press("down");
    press("enter");
    expect(interaction.getState().agents).toEqual({ selected: "t2", open: true, scroll: 0 });

    // Thirteen rows: the calls had no row left, and Enter opened nothing.
    const short = frame(13);
    expect(short).toContain("● Ship part 2 · general · 58s · 4 tool uses");
    expect(short).toContain("  ● Bash(step 4 of part 2)");
    expect(short).toContain("  ↑↓ to scroll · esc to go back");
    // The list keeps the row of the subagent opened, and no other.
    const listed = short.filter((ln) => /^[❯ ] ● Ship part \d · /.test(ln));
    expect(listed).toHaveLength(1);
    expect(listed[0]).toMatch(/^❯ ● Ship part 2 · /);

    // A screen with rows to spare keeps the whole list under the calls.
    const tall = frame(40);
    expect(tall.filter((ln) => /^[❯ ] ● Ship part \d · /.test(ln))).toHaveLength(3);
    expect(tall.filter((ln) => ln.startsWith("  ● Bash(step"))).toHaveLength(4);

    // Whatever the size, the view names the subagent as soon as it has a row, and fits.
    for (const width of [20, 40, 80]) {
      for (let rows = 2; rows <= 16; rows += 1) {
        const lines = renderLive(
          app,
          interaction.getState(),
          partition(app).live,
          ctx(width, rows),
        ).lines;
        const label = `opened subagent at ${width}x${rows}`;
        expect(lines.length, label).toBeLessThanOrEqual(Math.max(1, rows - 1));
        for (const ln of lines) expect(lineWidth(ln), label).toBeLessThanOrEqual(width);
      }
    }
    for (let rows = 11; rows <= 16; rows += 1)
      expect(
        frame(rows).some((ln) => ln.startsWith("● Ship part 2 · ")),
        `the head at ${rows} rows`,
      ).toBe(true);
  });

  it("keeps a call among the rows wherever an opened subagent is scrolled to", () => {
    const [agent] = runningAgents(swarm(1, 8));
    if (!agent) throw new Error("no subagent at work");
    const view = (room: number, scroll: number): string[] =>
      agentTranscript(agent, ctx(100), room, { scroll }, CWD).lines.map(lineText);
    const call = (step: number): string => `  ● Bash(step ${step} of part 1)`;

    // Three rows are the head and two rows for eight calls: the blank row is
    // given up. A count above and a count below once left no call between them.
    expect(view(3, 0).slice(1)).toEqual(["  ↑ 7 lines above", call(8)]);
    expect(view(3, 3).slice(1)).toEqual(["  ↑ 4 lines above · ↓ 3 lines below", call(5)]);
    expect(view(3, 7).slice(1)).toEqual([call(1), "  ↓ 7 lines below"]);

    // Up walks every call, one at a time, and stops at the first.
    const walked: string[] = [];
    for (let scroll = 0; scroll <= 9; scroll += 1)
      walked.push(...view(3, scroll).filter((ln) => ln.startsWith("  ● Bash(step")));
    expect(walked).toEqual([8, 7, 6, 5, 4, 3, 2, 1, 1, 1].map(call));

    // With more rows there is still one row of counts, and the rest are calls.
    expect(view(5, 0).slice(1)).toEqual(["  ↑ 5 lines above", call(6), call(7), call(8)]);
    expect(view(5, 2).slice(1)).toEqual([
      "  ↑ 3 lines above · ↓ 2 lines below",
      call(4),
      call(5),
      call(6),
    ]);
    expect(view(5, 9).slice(1)).toEqual([call(1), call(2), call(3), "  ↓ 5 lines below"]);
    // Rows to spare keep the blank row over the head, as when every call fits.
    expect(view(11, 0).slice(0, 3)).toEqual([
      "",
      "● Ship part 1 · general · 58s · 8 tool uses",
      call(1),
    ]);
    expect(view(10, 0).slice(0, 2)).toEqual(["", "● Ship part 1 · general · 58s · 8 tool uses"]);
    expect(view(9, 0)[0]).toBe("● Ship part 1 · general · 58s · 8 tool uses");

    // Whatever the room and the place, the rows under the head hold a call.
    for (let room = 2; room <= 12; room += 1)
      for (let scroll = 0; scroll <= 9; scroll += 1)
        expect(
          view(room, scroll).some((ln) => ln.startsWith("  ● Bash(step")),
          `a call in ${room} rows, scrolled ${scroll}`,
        ).toBe(true);
  });

  /** A call of the subagent `t1`, with what it wrote or changed. */
  const callOf = (id: string, title: string, kind: string, content: unknown[] = []): Action =>
    update({
      sessionUpdate: "tool_call",
      toolCallId: id,
      title,
      kind,
      status: "completed",
      content,
      _meta: { locus: { parentToolCallId: "t1", agent: "general" } },
    });

  /** One subagent at work that has read a file, changed it and written another. */
  function editing(...more: Action[]): AppState {
    const changed = {
      type: "diff",
      path: `${CWD}/src/shapes.py`,
      oldText: "def area(w, h):\n    return w + h\n",
      newText: "def area(w, h):\n    return w * h\n",
    };
    const written = {
      type: "diff",
      path: `${CWD}/notes.md`,
      oldText: null,
      newText: "# Notes\nArea is width times height.\n",
    };
    return run(
      swarm(1, 0),
      callOf("r", "Read(src/shapes.py)", "read"),
      callOf("e", "Edit(src/shapes.py)", "edit", [changed]),
      callOf("w", "Write(notes.md)", "edit", [written]),
      ...more,
    );
  }

  /** The rows of the opened subagent of `app`, under its head. */
  const opened = (app: AppState, room: number, place: { scroll: number; total?: number }) => {
    const [agent] = runningAgents(app);
    if (!agent) throw new Error("no subagent at work");
    const view = agentTranscript(agent, ctx(100), room, place, CWD);
    const lines = view.lines.map(lineText);
    const head = lines.findIndex((ln) => ln.startsWith("● Ship part 1 · "));
    return { rows: lines.slice(head + 1), scroll: view.scroll, tight: view.tight };
  };

  const CHANGES = [
    "  ● Read(src/shapes.py)",
    "  ● Edit(src/shapes.py)",
    "    ⎿  Updated src/shapes.py with 1 addition and 1 removal",
    "       1   def area(w, h):",
    "       2 -     return w + h",
    "       2 +     return w * h",
    "  ● Write(notes.md)",
    "    ⎿  Created notes.md with 2 lines",
    "       1 + # Notes",
    "       2 + Area is width times height.",
  ];

  it("shows what each call of an opened subagent wrote or changed, under the call", () => {
    const view = opened(editing(), 40, { scroll: 0 });
    expect(view.rows).toEqual(CHANGES);
    expect(view.scroll).toEqual({ max: 0, page: 1, total: 10 });
    expect(view.tight).toBe(false);

    // A call that has not been made yet says what it would change.
    const proposed = run(
      editing(),
      update({
        sessionUpdate: "tool_call",
        toolCallId: "p",
        title: "Write(todo.md)",
        kind: "edit",
        status: "in_progress",
        content: [{ type: "diff", path: `${CWD}/todo.md`, oldText: null, newText: "- ship\n" }],
        _meta: { locus: { parentToolCallId: "t1", agent: "general" } },
      }),
    );
    expect(opened(proposed, 40, { scroll: 0 }).rows.slice(-3)).toEqual([
      "  ● Write(todo.md)",
      "    ⎿  Create todo.md (1 line)",
      "       1 + - ship",
    ]);
  });

  it("scrolls an opened subagent by the line, and counts the lines out of sight", () => {
    const app = editing();
    // Seven rows are the head, a row of counts and five of the ten rows of its calls.
    const newest = opened(app, 7, { scroll: 0 });
    expect(newest.rows).toEqual(["  ↑ 5 lines above", ...CHANGES.slice(5)]);
    expect(newest.scroll).toEqual({ max: 5, page: 4, total: 10 });
    expect(newest.tight).toBe(true);
    expect(opened(app, 7, { scroll: 2 }).rows).toEqual([
      "  ↑ 3 lines above · ↓ 2 lines below",
      ...CHANGES.slice(3, 8),
    ]);
    // It stops at the first row, however far it is asked to go.
    for (const scroll of [5, 6, 50])
      expect(opened(app, 7, { scroll }).rows).toEqual([
        ...CHANGES.slice(0, 5),
        "  ↓ 5 lines below",
      ]);

    // One row beside the count walks every row, a change's rows among them.
    const walked: string[] = [];
    for (let scroll = 0; scroll < 10; scroll += 1) {
      const rows = opened(app, 3, { scroll }).rows;
      expect(rows).toHaveLength(2);
      walked.push(...rows.filter((row) => !/^ {2}[↑↓] /.test(row)));
    }
    expect(walked).toEqual([...CHANGES].reverse());
    expect(opened(app, 3, { scroll: 4 }).rows).toEqual([
      "  ↑ 5 lines above · ↓ 4 lines below",
      CHANGES[5],
    ]);
  });

  it("keeps an opened subagent where it was scrolled to while it makes more calls", () => {
    const before = opened(editing(), 7, { scroll: 2, total: 10 });
    const more = editing(callOf("b", "Bash(pytest -q)", "execute"));
    const after = opened(more, 7, { scroll: 2, total: 10 });
    // The rows being read stay; the count grows by the row that was added under them.
    expect(after.rows.slice(1)).toEqual(before.rows.slice(1));
    expect(before.rows[0]).toBe("  ↑ 3 lines above · ↓ 2 lines below");
    expect(after.rows[0]).toBe("  ↑ 3 lines above · ↓ 3 lines below");
    expect(after.scroll).toEqual({ max: 6, page: 4, total: 11 });
    // Unscrolled, it follows the newest call.
    expect(opened(more, 7, { scroll: 0 }).rows.at(-1)).toBe("  ● Bash(pytest -q)");
  });

  it("moves an opened subagent by the row and by the page, and stops at either end", () => {
    const controller = new Controller({ cwd: CWD, clientVersion: "0.1.0" });
    const interaction = new Interaction(controller, { history: memoryHistory() });
    let app = editing();
    (controller as unknown as { getState: () => AppState }).getState = () => app;
    const press = (name: string, shift = false): void => {
      interaction.handleKey({ name, text: "", ctrl: false, alt: false, shift });
    };
    /** Draws a frame of thirteen rows and tells the keys how far its calls scroll, as the mounted view does. */
    const calls = (): string[] => {
      const drawn = renderLive(app, interaction.getState(), partition(app).live, ctx(100, 13));
      interaction.setAgentScroll(drawn.agents ?? null);
      const lines = drawn.lines.map(lineText);
      const head = lines.findIndex((ln) => ln.startsWith("● Ship part 1 · "));
      return lines.slice(head + 1, head + 6);
    };
    const place = (): unknown => interaction.getState().agents;

    press("down");
    press("enter");
    // Thirteen rows leave five for the ten rows of its calls: a row of counts and four of them.
    expect(calls()).toEqual(["  ↑ 6 lines above", ...CHANGES.slice(6)]);

    press("up");
    expect(place()).toEqual({ selected: "t1", open: true, scroll: 1, total: 10 });
    press("pageup");
    expect(place()).toEqual({ selected: "t1", open: true, scroll: 4, total: 10 });
    expect(calls()).toEqual(["  ↑ 2 lines above · ↓ 4 lines below", ...CHANGES.slice(2, 6)]);

    // Up stops at the first row: the way back down is as long as the calls, and no longer.
    for (let n = 0; n < 20; n += 1) press("up");
    expect(place()).toEqual({ selected: "t1", open: true, scroll: 6, total: 10 });
    expect(calls()).toEqual([...CHANGES.slice(0, 4), "  ↓ 6 lines below"]);

    // A call made meanwhile is under the place it holds, and a page down still moves one page.
    app = editing(callOf("b", "Bash(pytest -q)", "execute"));
    expect(calls()).toEqual([...CHANGES.slice(0, 4), "  ↓ 7 lines below"]);
    press("down", true);
    expect(place()).toEqual({ selected: "t1", open: true, scroll: 4, total: 11 });
    expect(calls()).toEqual(["  ↑ 3 lines above · ↓ 4 lines below", ...CHANGES.slice(3, 7)]);

    // Down past the newest row follows the calls again.
    press("pagedown");
    press("pagedown");
    expect(place()).toEqual({ selected: "t1", open: true, scroll: 0 });
    expect(calls().at(-1)).toBe("  ● Bash(pytest -q)");

    // A subagent closed and opened again starts at its newest call.
    press("up");
    press("escape");
    expect(place()).toEqual({ selected: "t1", open: false, scroll: 0 });
  });

  it("gives the calls of an opened subagent the blank rows of a short screen", () => {
    const controller = new Controller({ cwd: CWD, clientVersion: "0.1.0" });
    const interaction = new Interaction(controller, { history: memoryHistory() });
    const app = editing();
    (controller as unknown as { getState: () => AppState }).getState = () => app;
    for (const name of ["down", "enter"])
      interaction.handleKey({ name, text: "", ctrl: false, alt: false, shift: false });
    const frame = (rows: number): string[] =>
      renderLive(app, interaction.getState(), partition(app).live, ctx(100, rows)).lines.map(
        lineText,
      );

    // Thirteen rows: the head is the first row, and no blank row is left over the input.
    const short = frame(13);
    expect(short[0]).toBe("● Ship part 1 · general · 58s · 3 tool uses");
    expect(short.slice(1, 6)).toEqual(["  ↑ 6 lines above", ...CHANGES.slice(6)]);
    expect(
      short.slice(
        0,
        short.findIndex((ln) => ln.startsWith("╭")),
      ),
    ).not.toContain("");
    // The cursor is still on the row of the input.
    const drawn = renderLive(app, interaction.getState(), partition(app).live, ctx(100, 13));
    expect(lineText(drawn.lines[drawn.cursor?.y ?? -1] ?? [])).toMatch(/^│ > /);

    // A screen where every call fits keeps its blank rows.
    const tall = frame(40);
    const head = tall.indexOf("● Ship part 1 · general · 58s · 3 tool uses");
    expect(tall[head - 1]).toBe("");
    expect(tall.slice(head + 1, head + 11)).toEqual(CHANGES);
    expect(tall[head + 11]).toBe("");

    // Whatever the size, the frame fits, and the cursor is in it.
    for (const width of [20, 40, 80]) {
      for (let rows = 2; rows <= 30; rows += 1) {
        const drawn = renderLive(
          app,
          interaction.getState(),
          partition(app).live,
          ctx(width, rows),
        );
        const label = `opened subagent with changes at ${width}x${rows}`;
        expect(drawn.lines.length, label).toBeLessThanOrEqual(Math.max(1, rows - 1));
        for (const ln of drawn.lines) expect(lineWidth(ln), label).toBeLessThanOrEqual(width);
        if (drawn.cursor) expect(drawn.cursor.y, label).toBeLessThan(drawn.lines.length);
      }
    }
  });

  it("lists a subagent's calls in the transcript in the detail view", () => {
    const text = frameOf(swarm(1), ctx(100, 40, { detail: true }));
    expect(text.filter((ln) => ln.includes("Bash(step"))).toHaveLength(5);
  });

  it("renders a subagent's report as Markdown", () => {
    const rows = rowsFor(
      update({
        sessionUpdate: "tool_call",
        toolCallId: "t",
        title: "Task(List the workspace)",
        kind: "other",
        status: "in_progress",
        _meta: { locus: { tool: "task" } },
      }),
      update({
        sessionUpdate: "tool_call_update",
        toolCallId: "t",
        status: "completed",
        content: [
          {
            type: "content",
            content: {
              type: "text",
              text: "`README.md` has **3** lines.\n\n```\n# Project\n```\n\n- one\n- two\n- three\n- four\n- five\n",
            },
          },
        ],
        _meta: { locus: { tool: "task", summary: "done · 5ms" } },
      }),
    );
    const text = rows.join("\n");
    expect(text).toContain("     README.md has 3 lines.");
    expect(text).not.toContain("`");
    expect(text).not.toContain("**");
    expect(text).toMatch(/… \+\d+ lines \(ctrl\+o to expand\)/);
  });
});

describe("a call titled in plain words", () => {
  const rowsFor = (detail: boolean, ...actions: Action[]): string[] => {
    const app = run(baseState(), { type: "prompt_started", text: "go", now: 1000 }, ...actions, {
      type: "prompt_finished",
      stopReason: "end_turn",
      error: null,
      now: 9000,
    });
    const { fixed } = partition(app);
    return fixed.flatMap((block) => renderBlock(block, app, ctx(80, 40, { detail }))).map(lineText);
  };
  const bash = (rawInput: Record<string, unknown>, title: string): Action[] => [
    update({
      sessionUpdate: "tool_call",
      toolCallId: "b",
      title,
      kind: "execute",
      status: "in_progress",
      rawInput,
      _meta: { locus: { tool: "bash" } },
    }),
    update({
      sessionUpdate: "tool_call_update",
      toolCallId: "b",
      status: "completed",
      content: [{ type: "content", content: { type: "text", text: "ok\n" } }],
      _meta: { locus: { tool: "bash", summary: "exit 0" } },
    }),
  ];
  const described = {
    command: "python3 -c 'import glob'\nprint(1)",
    description: "Check that every picture file opens",
  };

  it("keeps the command that ran in sight, under the description", () => {
    const rows = rowsFor(false, ...bash(described, "Bash(Check that every picture file opens)"));
    expect(rows).toContain("● Bash(Check that every picture file opens)");
    expect(rows).toContain("  ⎿  $ python3 -c 'import glob' … +1 line");
    expect(rows).toContain("     exit 0");
  });

  it("shows every line of the command in the detailed view", () => {
    const rows = rowsFor(true, ...bash(described, "Bash(Check that every picture file opens)"));
    expect(rows).toContain("  ⎿  $ python3 -c 'import glob'");
    expect(rows).toContain("       print(1)");
  });

  it("adds no command row when the command is the title already", () => {
    const rows = rowsFor(false, ...bash({ command: "npm test" }, "Bash(npm test)"));
    expect(rows).toContain("● Bash(npm test)");
    expect(rows.some((row) => row.includes("$ npm test"))).toBe(false);
    const blank = rowsFor(
      false,
      ...bash({ command: "npm test", description: "  " }, "Bash(npm test)"),
    );
    expect(blank.some((row) => row.includes("$ npm test"))).toBe(false);
  });

  it("cuts a long command to the width of the terminal", () => {
    const rows = rowsFor(
      false,
      ...bash(
        { command: `echo ${LONG}`, description: "Print a long word" },
        "Bash(Print a long word)",
      ),
    );
    for (const row of rows) expect(row.length).toBeLessThanOrEqual(80);
    expect(rows.some((row) => row.startsWith("  ⎿  $ echo a-very-long"))).toBe(true);
  });
});

describe("a finished thought", () => {
  const rowsFor = (detail: boolean, text: string, ended: number): string[] => {
    const app = run(
      baseState(),
      { type: "prompt_started", text: "go", now: 1000 },
      {
        type: "session_update",
        update: {
          sessionUpdate: "agent_thought_chunk",
          content: { type: "text", text },
          messageId: "t",
        },
        now: 2000,
      },
      {
        type: "session_update",
        update: {
          sessionUpdate: "agent_message_chunk",
          content: { type: "text", text: "Done.\n\n" },
          messageId: "m",
        },
        now: ended,
      },
      { type: "prompt_finished", stopReason: "end_turn", error: null, now: 9000 },
    );
    const { fixed } = partition(app);
    return fixed.flatMap((block) => renderBlock(block, app, ctx(80, 40, { detail }))).map(lineText);
  };

  it("keeps its first rows on screen and counts the rest", () => {
    const rows = rowsFor(false, "one\ntwo\nthree\nfour\nfive", 6400);
    const at = rows.indexOf("∴ Thought for 4s");
    expect(at).toBeGreaterThan(-1);
    expect(rows.slice(at + 1, at + 5)).toEqual([
      "  one",
      "  two",
      "  three",
      "  … +2 lines (ctrl+o to expand)",
    ]);
  });

  it("shows all of it in the detailed view, and a short one always", () => {
    const rows = rowsFor(true, "one\ntwo\nthree\nfour\nfive", 6400);
    expect(rows).toContain("  five");
    expect(rows.some((row) => row.includes("ctrl+o"))).toBe(false);
    const short = rowsFor(false, "one\ntwo\nthree", 6400);
    expect(short).toContain("  three");
    expect(short.some((row) => row.includes("ctrl+o"))).toBe(false);
  });

  it("gives no duration when it has none to give", () => {
    const rows = rowsFor(false, "one", 2000);
    expect(rows).toContain("∴ Thought");
    expect(rows.some((row) => row.includes("Thought for"))).toBe(false);
  });
});

describe("status row", () => {
  it("shows the mode on the left and model, context and cost on the right", () => {
    const app = baseState();
    const { ui } = uiFor(app);
    const row = lineText(statusRow(app, ui, 80, 0));
    expect(row).toMatch(
      /^ {2}⏵⏵ accept edits on \(shift\+tab to cycle\) +gpt-4\.1 · 41% context · \$1\.23$/,
    );
    // One free cell at the right edge.
    expect(lineWidth(statusRow(app, ui, 80, 0))).toBe(79);
  });

  it("replaces the left side with a hint while it lasts", () => {
    const app = baseState();
    const { ui } = uiFor(app);
    const hinted: UiState = { ...ui, hint: { text: "Press Ctrl+C again to exit", until: 5000 } };
    expect(lineText(statusRow(app, hinted, 80, 4000))).toContain("Press Ctrl+C again to exit");
    expect(lineText(statusRow(app, hinted, 80, 6000))).toContain("accept edits on");
  });

  it("drops the right-hand parts that do not fit", () => {
    const app = baseState();
    const { ui } = uiFor(app);
    const narrow = lineText(statusRow(app, ui, 62, 0));
    expect(narrow).toContain("accept edits on");
    expect(narrow).toContain("gpt-4.1");
    expect(narrow).not.toContain("$1.23");
  });

  /** The state with the engine's choice of effort level at `value`. */
  const withEffort = (value: string): AppState =>
    run(baseState(), {
      type: "config_options",
      configOptions: [
        {
          id: "model",
          category: "model",
          currentValue: "oci:openai.gpt-4.1",
          options: [{ value: "oci:openai.gpt-4.1", name: "GPT-4.1" }],
        },
        {
          id: "effort",
          category: "thought_level",
          currentValue: value,
          options: [
            { value: "high", name: "high" },
            { value: "default", name: "default" },
          ],
        },
      ],
    });

  it("names the effort level after the model", () => {
    const app = withEffort("high");
    const { ui } = uiFor(app);
    expect(lineText(statusRow(app, ui, 100, 0))).toMatch(
      / gpt-4\.1 · high effort · 41% context · \$1\.23$/,
    );
  });

  it("says nothing of an effort level nobody chose", () => {
    const app = withEffort("default");
    const { ui } = uiFor(app);
    const row = lineText(statusRow(app, ui, 100, 0));
    expect(row).toMatch(/ gpt-4\.1 · 41% context · \$1\.23$/);
    expect(row).not.toContain("effort");
  });

  it("gives up the effort level first when the row is narrow, then the cost", () => {
    const app = withEffort("high");
    const { ui } = uiFor(app);
    // The mode takes 41 cells on the left; all four parts on the right take 43.
    const all = lineText(statusRow(app, ui, 87, 0));
    expect(all).toContain("gpt-4.1 · high effort · 41% context · $1.23");
    const lessOne = lineText(statusRow(app, ui, 86, 0));
    expect(lessOne).toMatch(/ gpt-4\.1 · 41% context · \$1\.23$/);
    const lessTwo = lineText(statusRow(app, ui, 72, 0));
    expect(lessTwo).toMatch(/ gpt-4\.1 · 41% context$/);
    const lessThree = lineText(statusRow(app, ui, 64, 0));
    expect(lessThree).toMatch(/ gpt-4\.1$/);
  });
});

describe("working line", () => {
  it("names the activity, the time and the tokens", () => {
    const started = run(
      baseState(),
      update({
        sessionUpdate: "usage_update",
        _meta: { locus: { tokens: { input: 0, output: 0, cached: 0, total: 100 } } },
      }),
      {
        type: "prompt_started",
        text: "go",
        now: 48_000,
      },
    );
    expect(workingLine(baseState(), ctx(80))).toBeNull();
    const thinking = run(
      started,
      update({ sessionUpdate: "agent_thought_chunk", content: { type: "text", text: "hm" } }),
    );
    expect(lineText(workingLine(thinking, ctx(80))!)).toMatch(
      /^. Thinking… \(12s · esc to interrupt\)$/,
    );
    const writing = run(
      thinking,
      update({ sessionUpdate: "agent_message_chunk", content: { type: "text", text: "ok" } }),
      update({
        sessionUpdate: "usage_update",
        _meta: { locus: { tokens: { input: 1000, output: 400, cached: 0, total: 1500 } } },
      }),
    );
    expect(lineText(workingLine(writing, ctx(80))!)).toMatch(
      /^. Writing… \(12s · 1\.4k tokens · esc to interrupt\)$/,
    );
    const tool = run(
      writing,
      update({
        sessionUpdate: "tool_call",
        toolCallId: "c",
        title: "Bash(ls)",
        kind: "execute",
        status: "in_progress",
      }),
    );
    expect(lineText(workingLine(tool, ctx(80))!)).toContain("Running…");
    const stopping = run(tool, { type: "cancel_requested" });
    expect(lineText(workingLine(stopping, ctx(80))!)).toMatch(/Stopping… \(12s · 1\.4k tokens\)$/);
    // While a dialog is open the clock is not shown.
    const asking = run(tool, { type: "permission_requested", request: permission });
    expect(workingLine(asking, ctx(80))).toBeNull();
  });

  it("says the engine is starting before the session is open", () => {
    const starting = initialState({ cwd: "/w", clientVersion: "0.1.0" });
    expect(lineText(workingLine(starting, ctx(80))!)).toContain("Starting the engine…");
  });
});

describe("composer", () => {
  it("places the cursor after the typed text, counting wide characters", () => {
    const app = baseState();
    const { ui } = uiFor(app);
    const view = composerView(app, { ...ui, editor: editorFromText("日本語 ok") }, ctx(80));
    expect(view.lines.map(lineText)[1]).toMatch(/^│ > 日本語 ok +│$/);
    // Border, space, marker, space = 4 cells; then 6 + 1 + 2 cells of text.
    expect(view.cursor).toEqual({ x: 13, y: 1 });
    expect(lineWidth(view.lines[0]!)).toBe(80);
  });

  it("scrolls a draft that is taller than the box", () => {
    const app = baseState();
    const { ui } = uiFor(app);
    const text = Array.from({ length: 40 }, (_, i) => `line ${i}`).join("\n");
    const view = composerView(app, { ...ui, editor: editorFromText(text) }, ctx(80, 30));
    const body = view.lines.map(lineText).join("\n");
    expect(view.lines.length).toBeLessThanOrEqual(12);
    expect(body).toContain("line 39");
    expect(body).not.toContain("line 0 ");
    expect(view.cursor!.y).toBeLessThan(view.lines.length - 1);
  });

  it("sets a picture chip apart from the words, and leaves a bare label as words", () => {
    const app = baseState();
    const { ui } = uiFor(app);
    const editor = insertText(
      insertImage(insertText(EMPTY_EDITOR, "see"), {
        mimeType: "image/png",
        data: "AAAA",
        bytes: 3,
      }),
      "not [Image #9]",
    );
    const view = composerView(app, { ...ui, editor }, ctx(80));
    const row = view.lines[1]!;
    expect(lineText(row)).toMatch(/^│ > see \[Image #1\] not \[Image #9\] +│$/);
    const chip = row.find((segment) => segment.text === "[Image #1]");
    expect(chip?.style?.fg).toBeDefined();
    // The words around it, the label without a picture among them, carry no colour of their own.
    expect(
      row
        .filter((segment) => segment.text.includes("[Image #9]"))
        .every((segment) => segment.style === undefined),
    ).toBe(true);
    expect(view.cursor).toEqual({ x: 4 + "see [Image #1] not [Image #9]".length, y: 1 });
    // In a box too narrow for it the chip moves to the next row whole.
    const narrow = composerView(app, { ...ui, editor }, ctx(20));
    expect(narrow.lines.map(lineText).some((line) => line.includes("[Image #1]"))).toBe(true);
    for (const line of narrow.lines) expect(lineWidth(line)).toBeLessThanOrEqual(20);
  });
});

describe("permission dialog", () => {
  const render = (request: PermissionRequest, width = 80): string => {
    const app = baseState();
    return permissionView(
      request,
      { id: request.id, selected: 0, feedback: null, scroll: 0 },
      { index: 1, total: 1 },
      app,
      ctx(width),
      39,
    )
      .lines.map(lineText)
      .join("\n");
  };

  it("titles the dialog by the kind of call", () => {
    expect(
      render({ ...permission, kind: "execute", content: [], rawInput: { command: "npm test" } }),
    ).toContain("╭─ Bash command ─");
    expect(render(permission)).toContain("╭─ Edit file ─");
    expect(
      render({
        ...permission,
        content: [{ type: "diff", path: "/home/dev/p/new.md", oldText: null, newText: "x\n" }],
      }),
    ).toContain("╭─ Create file ─");
    expect(
      render({
        ...permission,
        kind: "fetch",
        content: [],
        rawInput: { url: "https://example.com" },
      }),
    ).toContain("╭─ Fetch ─");
    expect(
      render({
        ...permission,
        kind: "other",
        content: [],
        title: "mcp__db__query",
        rawInput: { sql: "select 1" },
      }),
    ).toContain("╭─ Tool use ─");
  });

  it("shows the command that would run, and under it what the agent says it does", () => {
    const text = render({
      ...permission,
      kind: "execute",
      tool: "bash",
      content: [],
      title: "Bash(Remove the build folder)",
      rawInput: { command: "rm -rf build", description: "Remove the  build\nfolder" },
    });
    const rows = text.split("\n");
    const command = rows.findIndex((row) => row.includes("rm -rf build"));
    const said = rows.findIndex(
      (row) => row.includes("Remove the build folder") && !row.includes("Bash("),
    );
    expect(command).toBeGreaterThan(-1);
    expect(said).toBeGreaterThan(command);
    // A description alone never stands in for the command.
    const bare = render({
      ...permission,
      kind: "execute",
      tool: "bash",
      content: [],
      title: "Bash(npm test)",
      rawInput: { description: "Run the tests" },
    });
    expect(bare).not.toContain("Run the tests");
  });

  it("shows the options the engine sent, in its order and with its labels", () => {
    const text = render({
      ...permission,
      options: [
        { optionId: "z", name: "Go ahead", kind: "allow_once" },
        { optionId: "y", name: "Stop here", kind: "reject_once" },
      ],
    });
    expect(text).toContain("❯ 1. Go ahead");
    expect(text).toContain("  2. Stop here");
    expect(text).not.toContain("3.");
  });

  it("renders a plan approval as Markdown under the engine's title", () => {
    const text = render({
      ...permission,
      kind: "switch_mode",
      tool: "exit_plan_mode",
      title: "Ready to code?",
      reason: "the plan is ready",
      content: [{ type: "text", text: "## Plan\n\n1. **Read** the module\n2. Change `refresh()`" }],
      options: [
        { optionId: "plan_accept_edits", name: "Yes, and accept edits", kind: "allow_always" },
        { optionId: "plan_default", name: "Yes, and ask before each change", kind: "allow_once" },
        {
          optionId: "plan_keep",
          name: "No, keep planning and say what to change",
          kind: "reject_once",
        },
      ],
    });
    expect(text).toContain("╭─ Ready to code? ─");
    expect(text).toContain("│ Plan");
    expect(text).toContain("1. Read the module");
    expect(text).toContain("2. Change refresh()");
    expect(text).not.toContain("**");
    expect(text).not.toContain("the plan is ready");
    expect(text).toContain("3. No, keep planning and say what to change");
  });

  it("keeps a reason that says something the title does not", () => {
    expect(render(permission)).toContain("a permission rule asks for it");
    expect(render({ ...permission, reason: "changes a file" })).not.toContain("changes a file");
    expect(
      render({
        ...permission,
        kind: "execute",
        content: [],
        rawInput: { command: "ls" },
        reason: "runs a command",
      }),
    ).not.toContain("runs a command");
  });

  it("numbers the request when several wait", () => {
    const app = baseState();
    const view = permissionView(
      permission,
      { id: "p1", selected: 0, feedback: null, scroll: 0 },
      { index: 1, total: 3 },
      app,
      ctx(80),
      20,
    );
    expect(lineText(view.lines[0]!)).toContain("Edit file  1 of 3");
    // The dialog takes the rows it was given, no more: the diff gives way.
    expect(view.lines.length).toBe(20);
    const text = view.lines.map(lineText).join("\n");
    expect(text).toMatch(/… \+\d+ lines/);
    expect(text).toContain("a permission rule asks for it");
    expect(text).toContain("3. No, and tell the agent what to do instead");
  });
});

describe("the live area fits the window, however short", () => {
  const menu = {
    kind: "slash" as const,
    selected: 7,
    from: 0,
    to: 1,
    items: Array.from({ length: 12 }, (_, i) => ({
      value: `cmd${i}`,
      label: `/cmd${i}`,
      detail: "what it does",
    })),
  };
  const picker = {
    request: {
      title: "Select a model",
      empty: "none",
      current: "m3",
      items: Array.from({ length: 15 }, (_, i) => ({
        id: `m${i}`,
        label: `model number ${i}`,
        detail: `detail ${i}`,
      })),
      onSelect: () => {},
    },
    filter: EMPTY_EDITOR,
    selected: 9,
  };
  const many: QuestionRequest = {
    id: "q9",
    toolCallId: "ask",
    questions: [
      {
        question: "Which deployment target should the release pipeline use for this service?",
        header: "Target",
        multiSelect: false,
        options: Array.from({ length: 30 }, (_, i) => ({
          label: `Option ${i}`,
          description:
            "a fairly detailed description of what choosing this option means for the project "
              .repeat(2)
              .trim(),
        })),
      },
    ],
  };

  /** Every thing that can have the keyboard, with what must stay on screen. */
  function cases(): { name: string; app: AppState; ui: UiState; must: RegExp }[] {
    const idle = baseState();
    const busy = busyState();
    const asking = run(busy, { type: "permission_requested", request: permission });
    const questioning = run(busy, { type: "question_requested", request: question });
    const choosing = run(busy, { type: "question_requested", request: many });
    const ui = uiFor(idle).ui;
    return [
      { name: "composer", app: idle, ui, must: /> / },
      {
        name: "composer, draft",
        app: busy,
        ui: { ...ui, editor: editorFromText("a draft\nof three\nlines") },
        must: /lines/,
      },
      {
        name: "composer, slash menu",
        app: idle,
        ui: { ...ui, editor: editorFromText("/"), menu },
        must: /> \//,
      },
      { name: "permission", app: asking, ui, must: /❯ 1\. Yes/ },
      {
        name: "permission, last option",
        app: asking,
        ui: { ...ui, permission: { ...newPermissionUi("p1"), selected: 2 } },
        must: /❯ 3\. No/,
      },
      {
        name: "permission, text entry",
        app: asking,
        ui: {
          ...ui,
          permission: {
            ...newPermissionUi("p1"),
            selected: 2,
            feedback: editorFromText("use tabs"),
          },
        },
        must: /use tabs/,
      },
      { name: "question", app: questioning, ui, must: /❯ 1\./ },
      {
        name: "question, second",
        app: questioning,
        ui: { ...ui, question: { ...newQuestionUi("q1"), index: 1 } },
        must: /❯ 1\. yes/,
      },
      {
        name: "question, other",
        app: questioning,
        ui: {
          ...ui,
          question: { ...newQuestionUi("q1"), selected: 2, other: editorFromText("mine") },
        },
        must: /mine/,
      },
      {
        name: "question, option 25 of 31",
        app: choosing,
        ui: { ...ui, question: { ...newQuestionUi("q9"), selected: 24 } },
        must: /❯ 25\. Option 24/,
      },
      { name: "picker", app: busy, ui: { ...ui, picker }, must: /❯ (10\. )?model number 9/ },
    ];
  }

  it("never reaches the height of the window and keeps the pointer or the input on screen", () => {
    for (const width of [20, 30, 60, 80]) {
      for (let rows = 2; rows <= 14; rows += 1) {
        for (const { name, app, ui, must } of cases()) {
          const frame = renderLive(app, ui, partition(app).live, ctx(width, rows));
          const label = `${name} at ${width}x${rows}`;
          expect(frame.lines.length, label).toBeLessThanOrEqual(Math.max(1, rows - 1));
          expect(frame.lines.length, label).toBeGreaterThan(0);
          expectFits(frame.lines, width, label);
          if (frame.cursor) {
            expect(frame.cursor.y, label).toBeLessThan(frame.lines.length);
            expect(frame.cursor.y, label).toBeGreaterThanOrEqual(0);
            expect(frame.cursor.x, label).toBeLessThan(width);
          }
          // Narrow windows cut the row; the pointer or the input is still on it.
          if (width >= 60) expect(frame.lines.map(lineText).join("\n"), label).toMatch(must);
          else expect(frame.lines.map(lineText).join("\n"), label).toMatch(/❯|> |›/);
        }
      }
    }
  });

  it("draws a dialog whole, top border included, in ten rows", () => {
    const asking = run(baseState(), { type: "permission_requested", request: permission });
    for (const [width, rows] of [
      [30, 10],
      [60, 10],
      [80, 11],
    ] as const) {
      const text = renderLive(asking, uiFor(asking).ui, [], ctx(width, rows)).lines.map(lineText);
      expect(text[0]!.startsWith("╭─ Edit file")).toBe(true);
      expect(text.some((row) => row.startsWith("╰"))).toBe(true);
      expect(text.filter((row) => /^│ (❯|\s) \d\. /.test(row))).toHaveLength(3);
      expect(text[text.length - 1]).toContain("enter to confirm");
    }
  });

  it("keeps the input row above a slash menu that is cut to the rows left", () => {
    const idle = baseState();
    const ui: UiState = { ...uiFor(idle).ui, editor: editorFromText("/"), menu };
    const text = renderLive(idle, ui, [], ctx(60, 10)).lines.map(lineText);
    expect(text.some((row) => row.startsWith("│ > /"))).toBe(true);
    expect(text.some((row) => row.includes("❯ /cmd7"))).toBe(true);
    expect(text[text.length - 1]).toContain("8 of 12");
    // Four rows: the box and one menu row.
    const tiny = renderLive(idle, ui, [], ctx(60, 5)).lines.map(lineText);
    expect(tiny).toHaveLength(4);
    expect(tiny[3]).toContain("❯ /cmd7");
  });

  it("falls back to a one-line form that still shows what the keys act on", () => {
    const asking = run(baseState(), { type: "permission_requested", request: permission });
    const ui = uiFor(asking).ui;
    const two = renderLive(asking, ui, [], ctx(80, 3)).lines.map(lineText);
    expect(two).toHaveLength(2);
    expect(two[0]).toContain("Edit file");
    expect(two[1]).toMatch(/^❯ 1\. Yes {2}1 of 3 · ↑↓ enter esc$/);
    const one = renderLive(
      asking,
      { ...ui, permission: { ...newPermissionUi("p1"), selected: 1 } },
      [],
      ctx(80, 2),
    ).lines.map(lineText);
    expect(one).toHaveLength(1);
    expect(one[0]).toMatch(/^❯ 2\. Yes, and don't ask again/);
    expect(one[0]).toContain("2 of 3 · ↑↓ enter esc");
  });

  it("scrolls a list around the selected row and counts what is out of sight", () => {
    const rows = Array.from({ length: 10 }, (_, i) => [{ text: `row ${i}` }]);
    const shown = (selected: number, room: number): string[] =>
      windowRows(rows, selected, room).map(lineText);
    expect(shown(0, 12)).toHaveLength(10);
    expect(shown(0, 5)).toEqual(["row 0", "row 1", "row 2", "row 3", "  ↓ 6 more"]);
    expect(shown(5, 5)).toEqual(["  ↑ 4 more", "row 4", "row 5", "row 6", "  ↓ 3 more"]);
    expect(shown(9, 5)).toEqual(["  ↑ 6 more", "row 6", "row 7", "row 8", "row 9"]);
    expect(shown(4, 1)).toEqual(["row 4"]);
    expect(shown(4, 2)).toEqual(["row 4", "  ↕ 9 more"]);
    for (let selected = 0; selected < 10; selected += 1) {
      for (let room = 1; room <= 10; room += 1) {
        const out = shown(selected, room);
        expect(out.length).toBeLessThanOrEqual(room);
        expect(out).toContain(`row ${selected}`);
      }
    }
  });
});

describe("question dialog", () => {
  const view = (request: QuestionRequest, ui = newQuestionUi(request.id), rows = 22): string[] =>
    questionView(request, ui, ctx(80), rows).lines.map(lineText);
  const options = (
    count: number,
    description: string,
  ): QuestionRequest["questions"][number]["options"] =>
    Array.from({ length: count }, (_, i) => ({ label: `Option ${i}`, description }));
  const TWO_ROWS =
    "a fairly detailed description of what choosing this option means for the project "
      .repeat(2)
      .trim();

  it("keeps the question and the pointer on screen with more options than rows", () => {
    for (const count of [8, 12, 30]) {
      const request: QuestionRequest = {
        id: "q",
        toolCallId: "ask",
        questions: [
          {
            question:
              "Which deployment target should the release pipeline use for this service, given the constraints above?",
            header: "Target",
            multiSelect: false,
            options: options(count, TWO_ROWS),
          },
        ],
      };
      for (const selected of [0, Math.floor(count / 2), count]) {
        const rows = view(request, { ...newQuestionUi("q"), selected });
        const text = rows.join("\n");
        expect(rows.length).toBeLessThanOrEqual(22);
        expect(text).toContain("Which deployment target");
        expect(text).toContain("given the constraints above?");
        expect(text).toMatch(new RegExp(`❯ ${selected + 1}\\. `));
        expect(rows[0]).toContain("╭─ Question");
        expect(rows[rows.length - 1]).toContain("enter to choose · esc to cancel");
      }
    }
  });

  it("says how many options are out of sight on each side", () => {
    const request: QuestionRequest = {
      id: "q",
      toolCallId: "ask",
      questions: [
        { question: "Which one?", header: "", multiSelect: false, options: options(30, "short") },
      ],
    };
    const top = view(request).join("\n");
    expect(top).toMatch(/↓ \d+ more/);
    expect(top).not.toContain("↑");
    const middle = view(request, { ...newQuestionUi("q"), selected: 15 }).join("\n");
    expect(middle).toMatch(/↑ \d+ more/);
    expect(middle).toMatch(/↓ \d+ more/);
    const end = view(request, { ...newQuestionUi("q"), selected: 30 }).join("\n");
    expect(end).toContain("❯ 31. Other…");
    expect(end).not.toContain("↓");
  });

  it("cuts long option texts before it hides any of a long question", () => {
    const long =
      "The migration can run in three ways. " +
      "Each has a different cost and a different rollback story, and the right one depends on how much downtime is acceptable. ".repeat(
        3,
      ) +
      "Which one do you want?";
    const request: QuestionRequest = {
      id: "q",
      toolCallId: "ask",
      questions: [
        {
          question: long,
          header: "Migration",
          multiSelect: false,
          options: Array.from({ length: 4 }, (_, i) => ({
            label: `Approach ${i}`,
            description:
              "This description is long enough to take three rows in the dialog because a model wrote several sentences about the trade-offs, the risks and the follow-up work it would need afterwards.",
          })),
        },
      ],
    };
    const rows = view(request);
    const text = rows.join("\n");
    expect(rows.length).toBeLessThanOrEqual(22);
    expect(text).toContain("The migration can run in three ways.");
    expect(text).toContain("Which one do you want?");
    for (let n = 1; n <= 5; n += 1) expect(text).toContain(` ${n}. `);
    expect(text).toContain("❯ 1. Approach 0");
  });

  it("names the key that goes back once there is a question to go back to", () => {
    const first = view(question);
    expect(first[first.length - 1]).toContain("space to toggle · enter to confirm · esc to cancel");
    expect(first[first.length - 1]).not.toContain("previous question");
    const second = view(question, { ...newQuestionUi("q1"), index: 1, answers: ["first"] });
    expect(second[second.length - 1]).toContain(
      "enter to choose · esc to cancel · ← previous question",
    );
    expect(second.join("\n")).toContain("✓ Pick");
  });

  it("shows the ticks a question was left with", () => {
    const rows = view(question, {
      ...newQuestionUi("q1"),
      checked: [0, 2],
      otherText: "mine",
      selected: 1,
    }).join("\n");
    expect(rows).toContain("1. [x] first");
    expect(rows).toContain("❯ 2. [ ]");
    expect(rows).toContain("3. [x] Other: mine");
  });
});

describe("a long change in the approval dialog", () => {
  const big: PermissionRequest = {
    ...permission,
    id: "p7",
    reason: null,
    content: [
      {
        type: "diff",
        path: "/home/dev/p/big.txt",
        oldText: Array.from({ length: 500 }, (_, i) => `line number ${i}\n`).join(""),
        newText: Array.from({ length: 500 }, (_, i) =>
          i % 3 === 0
            ? `LINE NUMBER ${i} changed\nplus an added line ${i}\n`
            : `line number ${i}\n`,
        ).join(""),
      },
    ],
  };
  const at = (scroll: number, detail = false, rows = 22) =>
    permissionView(
      big,
      { ...newPermissionUi("p7"), scroll },
      { index: 1, total: 1 },
      baseState(),
      ctx(80, 40, { detail }),
      rows,
    );
  const hidden = (text: string): number => Number(/… \+(\d+) lines/.exec(text)?.[1] ?? -1);

  it("counts every row that is out of sight, the same with and without ctrl+o", () => {
    const normal = at(0);
    const text = normal.lines.map(lineText).join("\n");
    expect(normal.lines).toHaveLength(22);
    expect(normal.scroll).toBeDefined();
    // What the count says is what scrolling to the end uncovers.
    expect(hidden(text)).toBe(normal.scroll!.max);
    expect(hidden(text)).toBeGreaterThan(500);
    expect(text).toContain("(pgdn to scroll)");
    const detailed = at(0, true);
    expect(hidden(detailed.lines.map(lineText).join("\n"))).toBe(hidden(text));
    expect(detailed.lines).toHaveLength(22);
  });

  it("shows the rest page by page, down to the last line", () => {
    const first = at(0);
    const { max, page } = first.scroll!;
    expect(page).toBeGreaterThan(0);
    const seen = new Set<string>();
    for (let scroll = 0; scroll <= max; scroll += page)
      for (const row of at(scroll).lines.map(lineText)) seen.add(row);
    const end = at(max);
    for (const row of end.lines.map(lineText)) seen.add(row);
    const all = [...seen].join("\n");
    for (const i of [0, 3, 250, 498, 499])
      expect(all).toContain(i % 3 === 0 ? `plus an added line ${i}` : `line number ${i}`);
    const text = end.lines.map(lineText).join("\n");
    expect(text).toContain("line number 499");
    expect(text).toMatch(/… \d+ lines above \(pgup to scroll\)/);
    expect(text).not.toMatch(/… \+\d+ lines/);
    // In between both counts show, and they add up.
    const middle = at(page).lines.map(lineText).join("\n");
    const counts = /… \+(\d+) lines, (\d+) above/.exec(middle)!;
    expect(Number(counts[1]) + Number(counts[2])).toBe(max);
    // A position past the end is the end.
    expect(at(max + 500).lines.map(lineText)).toEqual(end.lines.map(lineText));
  });

  it("does not scroll a change that fits", () => {
    const small: PermissionRequest = {
      ...permission,
      id: "p8",
      content: [{ type: "diff", path: "/home/dev/p/a.txt", oldText: "a\n", newText: "b\n" }],
    };
    const view = permissionView(
      small,
      newPermissionUi("p8"),
      { index: 1, total: 1 },
      baseState(),
      ctx(80),
      30,
    );
    expect(view.scroll).toBeUndefined();
    expect(view.lines.map(lineText).join("\n")).not.toContain("to scroll");
  });
});

describe("a passing hint with a dialog open", () => {
  it("takes the place of the key hints and gives it back", () => {
    const base = baseState();
    const picker = {
      request: {
        title: "Select a mode",
        empty: "none",
        current: null,
        items: [{ id: "a", label: "A", detail: "" }],
        onSelect: () => {},
      },
      filter: EMPTY_EDITOR,
      selected: 0,
    };
    const cases: [AppState, Partial<UiState>, string][] = [
      [
        run(base, { type: "permission_requested", request: permission }),
        {},
        "enter to confirm · esc to cancel",
      ],
      [
        run(base, { type: "question_requested", request: question }),
        {},
        "space to toggle · enter to confirm · esc to cancel",
      ],
      [base, { picker }, "enter to select · esc to close · type to filter"],
    ];
    for (const [app, extra, keys] of cases) {
      const ui: UiState = { ...uiFor(app).ui, ...extra };
      const hinted = renderLive(
        app,
        { ...ui, hint: { text: "Press Ctrl+C again to exit", until: 61_000 } },
        [],
        ctx(80, 24),
      ).lines.map(lineText);
      expect(hinted[hinted.length - 1]).toBe("  Press Ctrl+C again to exit");
      expect(hinted.join("\n")).not.toContain(keys);
      const after = renderLive(
        app,
        { ...ui, hint: { text: "Press Ctrl+C again to exit", until: 59_000 } },
        [],
        ctx(80, 24),
      ).lines.map(lineText);
      expect(after[after.length - 1]).toBe(`  ${keys}`);
    }
  });
});

describe("the status report", () => {
  const checked = (modeId: string): string[][] =>
    statusRows(
      run(
        baseState(),
        { type: "status", status: { autoCheck: "on, small-model · 3 looked at, 1 held" } },
        { type: "mode_changed", modeId },
      ),
      null,
    ).map((row) => [...row]);

  it("says who takes the second look, in automatic mode", () => {
    expect(checked("auto")).toContainEqual([
      "Auto-mode check",
      "on, small-model · 3 looked at, 1 held",
    ]);
  });

  it("leaves the check out of every other mode, where it has nothing to look at", () => {
    expect(checked("default").map((row) => row[0])).not.toContain("Auto-mode check");
  });

  it("says who checks an answer against the tool results, in every mode", () => {
    const line = "on, small-model · 4 checked, 1 flagged, 1.2 s each · says so under the answer";
    for (const modeId of ["default", "auto", "plan"]) {
      const rows = statusRows(
        run(
          baseState(),
          { type: "status", status: { answerCheck: line } },
          { type: "mode_changed", modeId },
        ),
        null,
      ).map((row) => [...row]);
      expect(rows).toContainEqual(["Answer check", line]);
    }
  });

  it("says who guesses the next message", () => {
    const line = "on, small-model · 3 guessed, 2 shown · 5,319 of 100,000 tokens";
    const rows = statusRows(
      run(baseState(), { type: "status", status: { promptSuggestions: line } }),
      null,
    ).map((row) => [...row]);
    expect(rows).toContainEqual(["Suggestions", line]);
    expect(checked("default").map((row) => row[0])).not.toContain("Suggestions");
  });

  it("names the models asked when the session's own does not answer", () => {
    const line = "anthropic:claude-sonnet-5-5 · answered 2 calls";
    const rows = statusRows(
      run(baseState(), { type: "status", status: { fallback: line } }),
      null,
    ).map((row) => [...row]);
    expect(rows).toContainEqual(["Fallback", line]);
    expect(checked("default").map((row) => row[0])).not.toContain("Fallback");
  });

  it("says what the observation pack archived, while it is on", () => {
    const line = "on · 5 outputs archived, 586 KB not sent again, 0 read back";
    const rows = statusRows(
      run(baseState(), { type: "status", status: { observationPack: line } }),
      null,
    ).map((row) => [...row]);
    expect(rows).toContainEqual(["Observation pack", line]);
    expect(checked("default").map((row) => row[0])).not.toContain("Observation pack");
  });

  it("says where traces of the session go, when they go anywhere", () => {
    const line = "traces to http://localhost:4318 · names, timings and token counts only";
    const rows = statusRows(
      run(baseState(), { type: "status", status: { telemetry: line } }),
      null,
    ).map((row) => [...row]);
    expect(rows).toContainEqual(["Telemetry", line]);
    expect(checked("default").map((row) => row[0])).not.toContain("Telemetry");
  });

  it("names the key the audit log is signed with, and how many records carry it", () => {
    const path = "/home/me/.locus/sessions/p/s/audit.jsonl";
    const signed = auditRows({ records: 7, verified: true, path, signedBy: "audit-1", signed: 5 });
    expect(signed.map((row) => [...row])).toEqual([
      ["Records", "7"],
      ["Chain", "verified"],
      ["Signed", "5 of 7 records, with the key audit-1"],
      ["File", path],
    ]);
    const unsigned = auditRows({ records: 7, verified: true, path });
    expect(unsigned.map((row) => row[0])).toEqual(["Records", "Chain", "File"]);
  });

  it("shows the spending limit where the session has one", () => {
    const line = "$5.00 ($3.75 left), set by this session";
    const state = run(baseState(), { type: "status", status: { budget: line } });
    expect(statusRows(state, null).map((row) => [...row])).toContainEqual(["Budget", line]);
    expect(checked("default").map((row) => row[0])).not.toContain("Budget");
    expect(costRows(state.usage, line).map((row) => [...row])).toContainEqual(["Budget", line]);
    // Lifted: the engine sends an empty line, and the rows say there is none.
    const lifted = run(state, { type: "status", status: { budget: "" } });
    expect(statusRows(lifted, null).map((row) => row[0])).not.toContain("Budget");
    expect(
      costRows(lifted.usage, lifted.session.status.budget).map((row) => [...row]),
    ).toContainEqual(["Budget", "none (/budget sets one)"]);
  });

  it("has no line for the answer check from an engine that does not report one", () => {
    expect(checked("auto").map((row) => row[0])).not.toContain("Answer check");
  });
});
