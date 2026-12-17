// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

import { describe, expect, it } from "vitest";
import { Controller } from "../src/app/controller";
import { editorFromText, insertText, EMPTY_EDITOR } from "../src/input/buffer";
import { memoryHistory } from "../src/input/history";
import { dedent, renderBlock, type RenderContext } from "../src/render/items";
import { lineText, lineWidth, type Line } from "../src/render/text";
import { initialState, reduce, type Action } from "../src/state/reducer";
import { partition } from "../src/state/selectors";
import type { AppState, PermissionRequest, QuestionRequest } from "../src/state/types";
import { Interaction, type UiState } from "../src/ui/interaction";
import { composerView, permissionView, renderLive, statusRow, workingLine, type FrameContext } from "../src/ui/views";

const LONG = "a-very-long-token-without-any-space-".repeat(8);

function ctx(width: number, rows = 40, extra: Partial<FrameContext> = {}): FrameContext {
  return { width, rows, detail: false, color: false, tint: false, background: "dark", home: "/home/dev", frame: 3, now: 60_000, awaiting: new Set(), ...extra };
}

function run(state: AppState, ...actions: Action[]): AppState {
  return actions.reduce(reduce, state);
}

const update = (payload: Record<string, unknown>): Action => ({ type: "session_update", update: payload, now: 2000 });

function baseState(): AppState {
  return run(initialState({ cwd: "/home/dev/a/rather/deep/project/directory/name", clientVersion: "0.1.0" }), {
    type: "session_opened",
    sessionId: "s1",
    modes: { currentModeId: "accept-edits", availableModes: [{ id: "default", name: "Ask before changes" }, { id: "accept-edits", name: "Accept edits" }] },
    configOptions: [{ id: "model", category: "model", currentValue: "oci:openai.gpt-4.1", options: [{ value: "oci:openai.gpt-4.1", name: "GPT-4.1" }] }],
    meta: { contextUsed: 52_000, contextSize: 128_000, costUsd: 1.2345 },
    resumed: false,
    now: 1000,
  });
}

/** A transcript with one of everything, some of it very wide. */
function busyState(): AppState {
  const diff = { type: "diff", path: "/home/dev/a/rather/deep/project/directory/name/src/module/file.py", oldText: `x = 1\n${LONG}\n`, newText: `x = 2\n${LONG}!\ny = 3\n` };
  return run(
    baseState(),
    { type: "prompt_started", text: `please look at ${LONG} and 日本語のテキストも含めて`, now: 1000 },
    update({ sessionUpdate: "agent_thought_chunk", content: { type: "text", text: `thinking about ${LONG}\nsecond line\nthird\nfourth\nfifth\nsixth` }, messageId: "t" }),
    update({ sessionUpdate: "agent_message_chunk", content: { type: "text", text: `# Heading ${LONG}\n\n| a | b |\n|---|---|\n| ${LONG} | 2 |\n\n\`\`\`py\nprint("${LONG}")\n\`\`\`\n\nDone.\n\n` }, messageId: "m" }),
    update({ sessionUpdate: "tool_call", toolCallId: "c1", title: `Bash(${LONG})`, kind: "execute", status: "pending", content: [{ type: "content", content: { type: "text", text: `${LONG}\n`.repeat(12) } }] }),
    update({ sessionUpdate: "tool_call_update", toolCallId: "c1", status: "completed", _meta: { locus: { summary: `exit 0 · ${LONG}` } } }),
    update({ sessionUpdate: "tool_call", toolCallId: "c2", title: "Edit(src/module/file.py)", kind: "edit", status: "pending", content: [diff] }),
    update({ sessionUpdate: "tool_call_update", toolCallId: "c2", status: "completed", content: [diff], _meta: { locus: { summary: "+2 −1" } } }),
    update({ sessionUpdate: "tool_call", toolCallId: "task", title: `Task(${LONG})`, kind: "other", status: "pending" }),
    update({ sessionUpdate: "tool_call_update", toolCallId: "task", status: "in_progress" }),
    ...["k1", "k2", "k3", "k4", "k5"].map((id) => update({ sessionUpdate: "tool_call", toolCallId: id, title: `Read(${LONG}/${id})`, kind: "read", status: "in_progress", _meta: { locus: { parentToolCallId: "task" } } })),
    update({ sessionUpdate: "plan", entries: [{ content: `step one ${LONG}`, status: "completed" }, { content: "step two", status: "in_progress" }, { content: "step three", status: "pending" }] }),
    update({ sessionUpdate: "notice", severity: "warning", title: `Retrying ${LONG}`, description: `429 ${LONG}` }),
    { type: "add_error", message: `failed: ${LONG}`, detail: `${LONG}\ntrace` },
    { type: "add_info", title: "Status", rows: [["Model", LONG], ["Directory", `/home/dev/${LONG}`]] },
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
  content: [{ type: "diff", path: "/home/dev/p/src/module/file.py", oldText: "a\n".repeat(80), newText: `b ${LONG}\n`.repeat(80) }],
  reason: "a permission rule asks for it",
  options: [
    { optionId: "allow_once", name: "Yes", kind: "allow_once" },
    { optionId: "allow_always", name: `Yes, and don't ask again for ${LONG}`, kind: "allow_always" },
    { optionId: "reject_once", name: "No, and tell the agent what to do instead", kind: "reject_once" },
  ],
};

const question: QuestionRequest = {
  id: "q1",
  toolCallId: "ask",
  questions: [
    { question: `Which one, given ${LONG}?`, header: "Pick", multiSelect: true, options: [{ label: "first", description: LONG }, { label: LONG, description: "short" }] },
    { question: "Second?", header: "Other", multiSelect: false, options: [{ label: "yes", description: "" }] },
  ],
};

function expectFits(lines: Line[], width: number, label: string): void {
  for (const ln of lines) expect(lineWidth(ln), `${label} at ${width}: ${lineText(ln)}`).toBeLessThanOrEqual(width);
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
          for (const block of [...fixed, ...live]) expectFits(renderBlock(block, app, context), width, block.key);
        }
      }
    }
  });

  it("the live frame with the composer, a menu, a long draft", () => {
    const app = busyState();
    for (const width of widths) {
      const { ui } = uiFor(app);
      const withDraft: UiState = { ...ui, editor: editorFromText(`draft ${LONG} 日本語 ${"word ".repeat(60)}`) };
      const withMenu: UiState = {
        ...ui,
        editor: editorFromText("/"),
        menu: { kind: "slash", selected: 1, from: 0, to: 1, items: Array.from({ length: 12 }, (_, i) => ({ value: `cmd${i}`, label: `/cmd${i} [${LONG}]`, detail: LONG })) },
      };
      for (const state of [ui, withDraft, withMenu, { ...ui, shellMode: true }, { ...ui, hint: { text: `hint ${LONG}`, until: 99_999_999 } }]) {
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
        for (const state of [ui, { ...ui, permission: { id: "p1", selected: 2, feedback: insertText(EMPTY_EDITOR, `do this instead ${LONG}`) } }]) {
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
    const app = run(baseState(), { type: "prompt_started", text: "go", now: 1000 }, ...actions, { type: "prompt_finished", stopReason: "end_turn", error: null, now: 3000 });
    const { fixed } = partition(app);
    return fixed.flatMap((block) => renderBlock(block, app, ctx(80))).map(lineText);
  };

  it("drops the indentation numbered file content arrives with", () => {
    expect(dedent(["     1\tdef add(a, b):".replace("\t", "  "), "     2      return a + b", "", "    10  x"])).toEqual([" 1  def add(a, b):", " 2      return a + b", "", "10  x"]);
    expect(dedent(["a", "  b"])).toEqual(["a", "  b"]);
    expect(dedent(["", "  "])).toEqual(["", "  "]);
    const rows = rowsFor(
      update({ sessionUpdate: "tool_call", toolCallId: "r", title: "Read(src/calc.py)", kind: "read", status: "in_progress" }),
      update({
        sessionUpdate: "tool_call_update",
        toolCallId: "r",
        status: "completed",
        content: [{ type: "content", content: { type: "text", text: "     1\tdef add(a, b):\n     2\t    return a + b" } }],
        _meta: { locus: { tool: "read", summary: "2 lines" } },
      }),
    );
    expect(rows).toContain("● Read(src/calc.py)");
    expect(rows).toContain("  ⎿  2 lines");
    expect(rows.some((row) => /^ {5}1 +def add\(a, b\):$/.test(row))).toBe(true);
    expect(rows.some((row) => /^ {5}2 +return a \+ b$/.test(row))).toBe(true);
  });

  it("renders a subagent's report as Markdown", () => {
    const rows = rowsFor(
      update({ sessionUpdate: "tool_call", toolCallId: "t", title: "Task(List the workspace)", kind: "other", status: "in_progress", _meta: { locus: { tool: "task" } } }),
      update({
        sessionUpdate: "tool_call_update",
        toolCallId: "t",
        status: "completed",
        content: [{ type: "content", content: { type: "text", text: "`README.md` has **3** lines.\n\n```\n# Project\n```\n\n- one\n- two\n- three\n- four\n- five\n" } }],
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

describe("status row", () => {
  it("shows the mode on the left and model, context and cost on the right", () => {
    const app = baseState();
    const { ui } = uiFor(app);
    const row = lineText(statusRow(app, ui, 80, 0));
    expect(row).toMatch(/^ {2}⏵⏵ accept edits on \(shift\+tab to cycle\) +gpt-4\.1 · 41% context · \$1\.23$/);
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
});

describe("working line", () => {
  it("names the activity, the time and the tokens", () => {
    const started = run(baseState(), update({ sessionUpdate: "usage_update", _meta: { locus: { tokens: { input: 0, output: 0, cached: 0, total: 100 } } } }), {
      type: "prompt_started",
      text: "go",
      now: 48_000,
    });
    expect(workingLine(baseState(), ctx(80))).toBeNull();
    const thinking = run(started, update({ sessionUpdate: "agent_thought_chunk", content: { type: "text", text: "hm" } }));
    expect(lineText(workingLine(thinking, ctx(80))!)).toMatch(/^. Thinking… \(12s · esc to interrupt\)$/);
    const writing = run(thinking, update({ sessionUpdate: "agent_message_chunk", content: { type: "text", text: "ok" } }), update({ sessionUpdate: "usage_update", _meta: { locus: { tokens: { input: 1000, output: 400, cached: 0, total: 1500 } } } }));
    expect(lineText(workingLine(writing, ctx(80))!)).toMatch(/^. Writing… \(12s · 1\.4k tokens · esc to interrupt\)$/);
    const tool = run(writing, update({ sessionUpdate: "tool_call", toolCallId: "c", title: "Bash(ls)", kind: "execute", status: "in_progress" }));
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
});

describe("permission dialog", () => {
  const render = (request: PermissionRequest, width = 80): string => {
    const app = baseState();
    return permissionView(request, { id: request.id, selected: 0, feedback: null }, { index: 1, total: 1 }, app, ctx(width), 39)
      .lines.map(lineText)
      .join("\n");
  };

  it("titles the dialog by the kind of call", () => {
    expect(render({ ...permission, kind: "execute", content: [], rawInput: { command: "npm test" } })).toContain("╭─ Bash command ─");
    expect(render(permission)).toContain("╭─ Edit file ─");
    expect(render({ ...permission, content: [{ type: "diff", path: "/home/dev/p/new.md", oldText: null, newText: "x\n" }] })).toContain("╭─ Create file ─");
    expect(render({ ...permission, kind: "fetch", content: [], rawInput: { url: "https://example.com" } })).toContain("╭─ Fetch ─");
    expect(render({ ...permission, kind: "other", content: [], title: "mcp__db__query", rawInput: { sql: "select 1" } })).toContain("╭─ Tool use ─");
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
        { optionId: "plan_keep", name: "No, keep planning and say what to change", kind: "reject_once" },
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
    expect(render({ ...permission, kind: "execute", content: [], rawInput: { command: "ls" }, reason: "runs a command" })).not.toContain("runs a command");
  });

  it("numbers the request when several wait", () => {
    const app = baseState();
    const view = permissionView(permission, { id: "p1", selected: 0, feedback: null }, { index: 1, total: 3 }, app, ctx(80), 20);
    expect(lineText(view.lines[0]!)).toContain("Edit file  1 of 3");
    // The dialog takes the rows it was given, no more: the diff gives way.
    expect(view.lines.length).toBe(20);
    const text = view.lines.map(lineText).join("\n");
    expect(text).toMatch(/… \+\d+ lines/);
    expect(text).toContain("a permission rule asks for it");
    expect(text).toContain("3. No, and tell the agent what to do instead");
  });
});
