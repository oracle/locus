// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

import { describe, expect, it } from "vitest";
import type { Action } from "../src/state/actions";
import { initialState, reduce } from "../src/state/reducer";
import {
  activity,
  contextPercent,
  currentModel,
  nextMode,
  partition,
  pinnedPlan,
  turnTokens,
} from "../src/state/selectors";
import { findTool } from "../src/state/transcript";
import type {
  AppState,
  AssistantItem,
  Item,
  PermissionRequest,
  QuestionRequest,
  ThinkingItem,
  ToolItem,
} from "../src/state/types";

const MODES = {
  currentModeId: "default",
  availableModes: [
    { id: "default", name: "Ask before changes" },
    { id: "accept-edits", name: "Accept edits" },
    { id: "plan", name: "Plan" },
    { id: "auto", name: "Auto" },
  ],
};
const CONFIG = [
  {
    id: "model",
    name: "Model",
    category: "model",
    type: "select",
    currentValue: "oci:openai.gpt-4.1",
    options: [
      { value: "oci:openai.gpt-4.1", name: "GPT-4.1" },
      { value: "oci:xai.grok-code-fast-1", name: "Grok Code Fast" },
    ],
  },
];

function run(state: AppState, ...actions: Action[]): AppState {
  return actions.reduce(reduce, state);
}

let clock = 1000;
const update = (payload: Record<string, unknown>): Action => ({
  type: "session_update",
  update: payload,
  now: (clock += 10),
});
const text = (value: string) => ({ type: "text", text: value });
const say = (value: string, messageId = "m1"): Action =>
  update({ sessionUpdate: "agent_message_chunk", content: text(value), messageId });
const think = (value: string, messageId = "t1"): Action =>
  update({ sessionUpdate: "agent_thought_chunk", content: text(value), messageId });
const call = (toolCallId: string, extra: Record<string, unknown> = {}): Action =>
  update({
    sessionUpdate: "tool_call",
    toolCallId,
    title: `Read(${toolCallId})`,
    kind: "read",
    status: "pending",
    ...extra,
  });
const callUpdate = (toolCallId: string, extra: Record<string, unknown>): Action =>
  update({ sessionUpdate: "tool_call_update", toolCallId, ...extra });

function opened(extra: Partial<Extract<Action, { type: "session_opened" }>> = {}): AppState {
  clock = 1000;
  return run(initialState({ cwd: "/work", clientVersion: "0.1.0" }), {
    type: "session_opened",
    sessionId: "s1",
    modes: MODES,
    configOptions: CONFIG,
    meta: {
      model: "oci:openai.gpt-4.1",
      mode: "default",
      cwd: "/work",
      contextUsed: 1000,
      contextSize: 100000,
    },
    resumed: false,
    now: 1000,
    ...extra,
  });
}

function running(): AppState {
  return run(opened(), { type: "prompt_started", text: "do it", now: 1000 });
}

const types = (state: AppState): string[] => state.items.map((item) => item.type);
const last = <T extends Item>(state: AppState): T => state.items[state.items.length - 1] as T;
const tool = (state: AppState, id: string): ToolItem => {
  const found = findTool(state.items, id);
  if (!found) throw new Error(`no tool ${id}`);
  return found;
};

describe("session", () => {
  it("starts in the starting phase with nothing to show", () => {
    const state = initialState({ cwd: "/work", clientVersion: "0.1.0" });
    expect(state.phase).toBe("starting");
    expect(state.items).toEqual([]);
    expect(partition(state)).toEqual({ fixed: [], live: [] });
  });

  it("opens with a banner, modes, the model and the context numbers", () => {
    const state = opened();
    expect(state.phase).toBe("ready");
    expect(types(state)).toEqual(["banner"]);
    expect(state.session.id).toBe("s1");
    expect(state.session.modes.map((mode) => mode.id)).toEqual([
      "default",
      "accept-edits",
      "plan",
      "auto",
    ]);
    expect(currentModel(state)).toBe("oci:openai.gpt-4.1");
    expect(contextPercent(state)).toBe(1);
    expect(nextMode(state)).toBe("accept-edits");
  });

  it("tolerates a response with nothing in it", () => {
    const state = run(initialState({ cwd: "/work", clientVersion: "0.1.0" }), {
      type: "session_opened",
      sessionId: "s1",
      modes: undefined,
      configOptions: null,
      meta: "garbage",
      resumed: false,
      now: 1,
    });
    expect(state.phase).toBe("ready");
    expect(state.session.modeId).toBe("default");
    expect(state.session.modes).toEqual([]);
    expect(currentModel(state)).toBe("");
    expect(contextPercent(state)).toBeNull();
  });

  it("prints nothing before the banner: what was said while opening follows it", () => {
    const early = run(initialState({ cwd: "/work/project", clientVersion: "0.1.0" }), {
      type: "session_update",
      update: {
        sessionUpdate: "notice",
        severity: "warning",
        title: "Settings",
        description: "unknown key",
      },
      now: 500,
    });
    // Shown, but not printed yet.
    expect(partition(early).fixed).toEqual([]);
    expect(partition(early).live.length).toBeGreaterThan(0);
    const state = run(early, {
      type: "session_opened",
      sessionId: "s1",
      modes: MODES,
      configOptions: CONFIG,
      meta: {},
      resumed: false,
      now: 1000,
    });
    expect(types(state)).toEqual(["banner", "notice"]);
    expect(state.epoch).toBe(early.epoch);
    expect(partition(state).live).toEqual([]);
    expect(partition(state).fixed.length).toBeGreaterThanOrEqual(2);
  });

  it("resets for a new session and bumps the print epoch", () => {
    const before = run(running(), say("hello"));
    const after = run(before, { type: "session_reset" });
    expect(after.items).toEqual([]);
    expect(after.turn.running).toBe(false);
    expect(after.epoch).toBe(before.epoch + 1);
    expect(after.session.id).toBeNull();
  });
});

describe("streaming text", () => {
  it("joins chunks of one message and keeps it live until something follows", () => {
    const state = run(running(), say("Hello "), say("world"));
    expect(types(state)).toEqual(["banner", "user", "assistant"]);
    const message = last<AssistantItem>(state);
    expect(message.source).toBe("Hello world");
    expect(message.settled).toBe(false);
    expect(activity(state).kind).toBe("writing");
  });

  it("starts a new message when the message id changes", () => {
    const state = run(running(), say("one", "m1"), say("two", "m2"));
    expect(types(state)).toEqual(["banner", "user", "assistant", "assistant"]);
    expect((state.items[2] as AssistantItem).settled).toBe(true);
    expect(last<AssistantItem>(state).source).toBe("two");
  });

  it("treats chunks without a message id as one message", () => {
    const noId = (value: string): Action =>
      update({ sessionUpdate: "agent_message_chunk", content: text(value) });
    const state = run(running(), noId("a"), noId("b"));
    expect(last<AssistantItem>(state).source).toBe("ab");
  });

  it("times a thought and closes it when the answer starts", () => {
    const state = run(running(), think("Let me "), think("see."), say("Answer"));
    expect(types(state)).toEqual(["banner", "user", "thinking", "assistant"]);
    const thought = state.items[2] as ThinkingItem;
    expect(thought.text).toBe("Let me see.");
    expect(thought.settled).toBe(true);
    expect(thought.endedAt).not.toBeNull();
    expect(thought.endedAt! - thought.startedAt).toBeGreaterThan(0);
  });

  it("reports thinking as the activity while a thought streams", () => {
    expect(activity(run(running(), think("hm"))).kind).toBe("thinking");
    expect(activity(running()).kind).toBe("idle");
  });

  it("ignores empty chunks and names content that is not text", () => {
    const before = running();
    expect(run(before, say(""))).toBe(before);
    expect(run(before, update({ sessionUpdate: "agent_message_chunk" }))).toBe(before);
    expect(run(before, update({ sessionUpdate: "agent_message_chunk", content: 7 }))).toBe(before);
    const image = run(
      before,
      update({ sessionUpdate: "agent_message_chunk", content: { type: "image", data: "…" } }),
    );
    expect(last<AssistantItem>(image).source).toBe("[image]");
  });

  it("prints finished Markdown blocks while the rest still streams", () => {
    let state = run(
      running(),
      say("First paragraph.\n\nSecond paragraph.\n\nThird is still arriv"),
    );
    let split = partition(state);
    const printed = split.fixed.filter((block) => block.kind === "part");
    expect(printed).toHaveLength(1);
    expect(last<AssistantItem>(state).stream.parts[0]).toEqual({
      kind: "md",
      text: "First paragraph.\n\nSecond paragraph.\n\n",
    });
    expect(split.live.map((block) => block.kind)).toEqual(["tail"]);
    // What was printed stays; the next finished block is appended.
    state = run(state, say("ing.\n\nFourth"));
    split = partition(state);
    expect(split.fixed.filter((block) => block.kind === "part").map((block) => block.key)).toEqual([
      printed[0]!.key,
      `${last(state).id}:1`,
    ]);
  });
});

describe("tool calls", () => {
  it("follows a call from pending to completed", () => {
    let state = run(
      running(),
      call("c1", { rawInput: { path: "a.py" }, _meta: { locus: { tool: "read" } } }),
    );
    expect(tool(state, "c1")).toMatchObject({
      status: "pending",
      settled: false,
      tool: "read",
      kind: "read",
    });
    state = run(state, callUpdate("c1", { status: "in_progress" }));
    expect(tool(state, "c1").status).toBe("in_progress");
    expect(activity(state)).toEqual({ kind: "tool", title: "Read(c1)", toolKind: "read" });
    state = run(
      state,
      callUpdate("c1", {
        status: "completed",
        content: [{ type: "content", content: text("line 1\nline 2") }],
        _meta: { locus: { summary: "2 lines", durationMs: 12 } },
      }),
    );
    expect(tool(state, "c1")).toMatchObject({
      status: "completed",
      settled: true,
      summary: "2 lines",
      durationMs: 12,
      isError: false,
    });
    expect(tool(state, "c1").content).toEqual([{ type: "text", text: "line 1\nline 2" }]);
    expect(activity(state).kind).toBe("idle");
  });

  it("knows the output of a command that is still running from its result", () => {
    const printed = { content: [{ type: "content", content: text("one") }] };
    let state = run(running(), call("c1", {}), callUpdate("c1", { status: "in_progress" }));
    expect(tool(state, "c1").live).toBe(false);
    state = run(state, callUpdate("c1", { ...printed, _meta: { locus: { live: true } } }));
    expect(tool(state, "c1")).toMatchObject({ live: true, status: "in_progress" });
    // An update that says nothing about it changes nothing.
    state = run(state, callUpdate("c1", { title: "Bash(make)" }));
    expect(tool(state, "c1").live).toBe(true);
    state = run(state, callUpdate("c1", { status: "completed", ...printed }));
    expect(tool(state, "c1")).toMatchObject({ live: false, status: "completed" });
  });

  it("replaces content on update and keeps it when the update has none", () => {
    let state = run(
      running(),
      call("c1", { content: [{ type: "content", content: text("old") }] }),
    );
    state = run(state, callUpdate("c1", { status: "in_progress" }));
    expect(tool(state, "c1").content).toEqual([{ type: "text", text: "old" }]);
    state = run(state, callUpdate("c1", { content: [{ type: "content", content: text("new") }] }));
    expect(tool(state, "c1").content).toEqual([{ type: "text", text: "new" }]);
    state = run(state, callUpdate("c1", { content: [] }));
    expect(tool(state, "c1").content).toEqual([]);
  });

  it("reads diff content", () => {
    const state = run(
      running(),
      call("c1", {
        kind: "edit",
        content: [
          { type: "diff", path: "/work/a.py", oldText: null, newText: "x\n" },
          { type: "bogus" },
        ],
      }),
    );
    expect(tool(state, "c1").content).toEqual([
      { type: "diff", path: "/work/a.py", oldText: null, newText: "x\n" },
    ]);
  });

  it("marks a refused call as failed with its reason", () => {
    const state = run(
      running(),
      call("c1"),
      callUpdate("c1", {
        status: "failed",
        _meta: { locus: { summary: "Declined", isError: true } },
      }),
    );
    expect(tool(state, "c1")).toMatchObject({
      status: "failed",
      settled: true,
      summary: "Declined",
      isError: true,
    });
  });

  it("creates the call when an update arrives for an unknown id", () => {
    const state = run(running(), callUpdate("ghost", { status: "in_progress", title: "Bash(ls)" }));
    expect(tool(state, "ghost")).toMatchObject({ status: "in_progress", title: "Bash(ls)" });
  });

  it("ignores a call without an id", () => {
    const before = running();
    expect(run(before, update({ sessionUpdate: "tool_call", title: "x" }))).toBe(before);
  });

  it("nests the calls of a subagent under its task", () => {
    let state = run(
      running(),
      call("task1", { title: "Task(explore)", kind: "other", _meta: { locus: { tool: "task" } } }),
    );
    state = run(state, callUpdate("task1", { status: "in_progress" }));
    for (const id of ["a", "b", "c", "d"]) {
      state = run(
        state,
        call(id, { _meta: { locus: { parentToolCallId: "task1", agent: "explorer" } } }),
        callUpdate(id, { status: "in_progress" }),
      );
    }
    // Children do not appear as items of their own.
    expect(types(state)).toEqual(["banner", "user", "tool"]);
    const parent = tool(state, "task1");
    expect(parent.children.map((child) => child.toolCallId)).toEqual(["a", "b", "c", "d"]);
    expect(parent.children[0]).toMatchObject({ agent: "explorer", parentToolCallId: "task1" });
    // The activity names the deepest running call.
    expect(activity(state)).toMatchObject({ kind: "tool", title: "Read(d)" });

    state = run(
      state,
      callUpdate("a", { status: "completed" }),
      callUpdate("task1", { status: "completed", _meta: { locus: { summary: "Mapped 3 files" } } }),
    );
    const done = tool(state, "task1");
    expect(done.settled).toBe(true);
    // A finished parent leaves no child running.
    expect(done.children.every((child) => child.settled)).toBe(true);
    expect(done.children[0]!.interrupted).toBe(false);
    expect(done.children[1]!.interrupted).toBe(true);
  });

  it("nests a child whose parent is nested as well", () => {
    let state = run(
      running(),
      call("p"),
      call("mid", { _meta: { locus: { parentToolCallId: "p" } } }),
      call("leaf", { _meta: { locus: { parentToolCallId: "mid" } } }),
    );
    expect(tool(state, "p").children[0]!.children[0]!.toolCallId).toBe("leaf");
    state = run(
      state,
      callUpdate("leaf", { status: "completed", _meta: { locus: { summary: "ok" } } }),
    );
    expect(tool(state, "leaf").summary).toBe("ok");
  });

  it("shows a child with an unknown parent at the top level", () => {
    const state = run(
      running(),
      call("orphan", { _meta: { locus: { parentToolCallId: "missing" } } }),
    );
    expect(types(state)).toEqual(["banner", "user", "tool"]);
  });

  it("keeps a running call live and prints it once it has ended", () => {
    let state = run(running(), say("Looking.\n"), call("c1"));
    let split = partition(state);
    expect(split.live.map((block) => block.key)).toEqual([tool(state, "c1").id]);
    state = run(state, callUpdate("c1", { status: "completed" }));
    split = partition(state);
    expect(split.live).toEqual([]);
    expect(split.fixed[split.fixed.length - 1]!.key).toBe(tool(state, "c1").id);
  });

  it("holds back later items while an earlier one is still open", () => {
    const state = run(
      running(),
      call("slow"),
      call("fast"),
      callUpdate("fast", { status: "completed" }),
    );
    const { fixed, live } = partition(state);
    expect(live.map((block) => block.key)).toEqual([
      tool(state, "slow").id,
      tool(state, "fast").id,
    ]);
    expect(fixed.every((block) => block.kind !== "item" || block.item.type !== "tool")).toBe(true);
  });
});

describe("plan", () => {
  const plan = (...statuses: string[]): Action =>
    update({
      sessionUpdate: "plan",
      entries: statuses.map((status, i) => ({
        content: `step ${i + 1}`,
        status,
        priority: "medium",
      })),
    });

  it("pins the task list while the turn runs and writes it once at the end", () => {
    let state = run(running(), plan("in_progress", "pending"));
    expect(pinnedPlan(state)?.map((entry) => entry.status)).toEqual(["in_progress", "pending"]);
    expect(types(state)).toEqual(["banner", "user"]);
    state = run(state, plan("completed", "in_progress"), plan("completed", "completed"));
    state = run(state, { type: "prompt_finished", stopReason: "end_turn", error: null, now: 2000 });
    expect(types(state)).toEqual(["banner", "user", "plan"]);
    expect(pinnedPlan(state)).toBeNull();
    // The next turn does not print the unchanged list again.
    state = run(
      state,
      { type: "prompt_started", text: "next", now: 3000 },
      { type: "prompt_finished", stopReason: "end_turn", error: null, now: 3100 },
    );
    expect(types(state).filter((type) => type === "plan")).toHaveLength(1);
  });

  it("clears with an empty list and tolerates bad entries", () => {
    let state = run(running(), plan("pending"));
    state = run(state, update({ sessionUpdate: "plan", entries: [] }));
    expect(pinnedPlan(state)).toBeNull();
    state = run(
      state,
      update({
        sessionUpdate: "plan",
        entries: [null, 3, { status: "pending" }, { content: "ok", status: "weird" }],
      }),
    );
    expect(state.plan.entries).toEqual([{ content: "ok", status: "pending", priority: "medium" }]);
  });
});

describe("usage, modes and other updates", () => {
  it("tracks context use, cost and tokens", () => {
    let state = run(
      opened(),
      update({
        sessionUpdate: "usage_update",
        used: 0,
        size: 100000,
        cost: { amount: 0, currency: "USD" },
        _meta: { locus: { tokens: { input: 0, output: 0, cached: 0, total: 0 } } },
      }),
      { type: "prompt_started", text: "x", now: 1 },
      update({
        sessionUpdate: "usage_update",
        used: 25000,
        size: 100000,
        cost: { amount: 0.0123, currency: "USD" },
        _meta: { locus: { tokens: { input: 1000, output: 200, cached: 0, total: 1200 } } },
      }),
    );
    expect(contextPercent(state)).toBe(25);
    expect(state.usage.cost).toEqual({ amount: 0.0123, currency: "USD" });
    expect(turnTokens(state)).toBe(1200);
    // A window of unknown size gives no percentage.
    state = run(state, update({ sessionUpdate: "usage_update", used: 30000, size: 0 }));
    expect(contextPercent(state)).toBeNull();
    // Cost absent: the last known cost stays.
    expect(state.usage.cost).toEqual({ amount: 0.0123, currency: "USD" });
  });

  it("follows mode, model, command and title updates", () => {
    const state = run(
      opened(),
      update({ sessionUpdate: "current_mode_update", currentModeId: "plan" }),
      update({
        sessionUpdate: "config_option_update",
        configOptions: [{ ...CONFIG[0], currentValue: "oci:xai.grok-code-fast-1" }],
      }),
      update({
        sessionUpdate: "available_commands_update",
        availableCommands: [
          { name: "review", description: "Review", input: { hint: "[focus]" } },
          { name: "/init" },
          {},
        ],
      }),
      update({ sessionUpdate: "session_info_update", title: "Fix login" }),
    );
    expect(state.session.modeId).toBe("plan");
    expect(nextMode(state)).toBe("auto");
    expect(currentModel(state)).toBe("oci:xai.grok-code-fast-1");
    expect(state.commands).toEqual([
      { name: "review", description: "Review", hint: "[focus]" },
      { name: "init", description: "", hint: "" },
    ]);
    expect(state.session.title).toBe("Fix login");
  });

  it("cycles modes in order and wraps", () => {
    let state = opened();
    const seen: string[] = [];
    for (let i = 0; i < 4; i += 1) {
      const next = nextMode(state)!;
      seen.push(next);
      state = run(state, { type: "mode_changed", modeId: next });
    }
    expect(seen).toEqual(["accept-edits", "plan", "auto", "default"]);
  });

  it("shows notices as status lines", () => {
    const state = run(
      running(),
      update({
        sessionUpdate: "notice",
        severity: "warning",
        title: "Retrying",
        description: "429 from the provider",
      }),
      update({ sessionUpdate: "notice" }),
    );
    expect(last(state)).toMatchObject({
      type: "notice",
      severity: "warning",
      title: "Retrying",
      description: "429 from the provider",
    });
    expect(types(state).filter((type) => type === "notice")).toHaveLength(1);
  });

  it("skips unknown update kinds and malformed updates", () => {
    const before = running();
    for (const payload of [
      { sessionUpdate: "from_the_future", data: 1 },
      {},
      { sessionUpdate: 7 },
    ]) {
      expect(run(before, update(payload))).toBe(before);
    }
    for (const junk of [null, undefined, "text", 42, []]) {
      expect(reduce(before, { type: "session_update", update: junk, now: 1 })).toBe(before);
    }
  });
});

describe("turn end", () => {
  it("settles everything and stops the clock", () => {
    let state = run(
      running(),
      think("hm"),
      say("Half a reply"),
      call("c1"),
      callUpdate("c1", { status: "in_progress" }),
    );
    state = run(state, { type: "prompt_finished", stopReason: "end_turn", error: null, now: 5000 });
    expect(state.turn.running).toBe(false);
    expect(state.items.every((item) => item.settled)).toBe(true);
    expect(partition(state).live).toEqual([]);
    // A call the engine never closed is shown as interrupted.
    expect(tool(state, "c1").interrupted).toBe(true);
  });

  it("marks an interrupted turn once", () => {
    // A streaming answer: the notice says it.
    let state = run(running(), say("Half"), { type: "cancel_requested" });
    expect(state.turn.cancelling).toBe(true);
    expect(activity(state).kind).toBe("cancelling");
    state = run(state, {
      type: "prompt_finished",
      stopReason: "cancelled",
      error: null,
      now: 5000,
    });
    expect(last(state)).toMatchObject({ type: "notice", title: "Interrupted" });
    // A call that ends "Interrupted" or "Declined" already says it.
    state = run(
      running(),
      call("c1"),
      callUpdate("c1", {
        status: "failed",
        _meta: { locus: { summary: "Declined", isError: true } },
      }),
    );
    state = run(state, {
      type: "prompt_finished",
      stopReason: "cancelled",
      error: null,
      now: 5000,
    });
    expect(last(state).type).toBe("tool");
  });

  it("shows a failed turn as an error line", () => {
    const state = run(running(), {
      type: "prompt_finished",
      stopReason: "end_turn",
      error: "503 from the provider",
      now: 5000,
    });
    expect(last(state)).toMatchObject({ type: "error", message: "503 from the provider" });
    // The engine also sends the message as a notice: it is not repeated.
    const noticed = run(
      running(),
      {
        type: "session_update",
        update: {
          sessionUpdate: "notice",
          severity: "error",
          title: "The turn failed",
          description: "503 from the provider",
        },
        now: 4000,
      },
      {
        type: "prompt_finished",
        stopReason: "end_turn",
        error: "503 from the provider",
        now: 5000,
      },
    );
    expect(noticed.items.filter((item) => item.type === "error")).toHaveLength(0);
    expect(last(noticed)).toMatchObject({
      type: "notice",
      severity: "error",
      description: "503 from the provider",
    });
    expect(noticed.turn.running).toBe(false);
    // A notice about something else does not swallow the error.
    const other = run(
      running(),
      {
        type: "session_update",
        update: {
          sessionUpdate: "notice",
          severity: "error",
          title: "Hook failed",
          description: "exit 2",
        },
        now: 4000,
      },
      {
        type: "prompt_finished",
        stopReason: "end_turn",
        error: "503 from the provider",
        now: 5000,
      },
    );
    expect(last(other)).toMatchObject({ type: "error", message: "503 from the provider" });
    const failed = run(running(), { type: "prompt_failed", message: "Internal error", now: 5000 });
    expect(last(failed)).toMatchObject({ type: "error", message: "Internal error" });
    expect(failed.turn.running).toBe(false);
  });

  it("explains the other stop reasons", () => {
    for (const [reason, title] of [
      ["max_tokens", "The context window is full"],
      ["max_turn_requests", "The turn ran out of budget"],
      ["refusal", "The model declined to continue"],
    ] as const) {
      const state = run(running(), {
        type: "prompt_finished",
        stopReason: reason,
        error: null,
        now: 5000,
      });
      expect(last(state)).toMatchObject({ type: "notice", severity: "warning", title });
    }
    const unknown = run(running(), {
      type: "prompt_finished",
      stopReason: "something_new",
      error: null,
      now: 5000,
    });
    expect(last(unknown).type).toBe("user");
  });

  it("drops a thought or answer that never had content", () => {
    const state = run(running(), think("   "), {
      type: "prompt_finished",
      stopReason: "end_turn",
      error: null,
      now: 5000,
    });
    expect(types(state)).toEqual(["banner", "user"]);
  });
});

describe("permission and question queues", () => {
  const permission = (id: string): PermissionRequest => ({
    id,
    toolCallId: `call-${id}`,
    title: "Bash(ls)",
    kind: "execute",
    tool: "bash",
    rawInput: { command: "ls" },
    content: [],
    reason: null,
    options: [{ optionId: "allow_once", name: "Yes", kind: "allow_once" }],
  });
  const question = (id: string): QuestionRequest => ({
    id,
    toolCallId: "ask",
    questions: [{ question: "Which?", header: "Pick", multiSelect: false, options: [] }],
  });

  it("queues requests in order and resolves them one by one", () => {
    let state = run(
      running(),
      { type: "permission_requested", request: permission("p1") },
      { type: "permission_requested", request: permission("p2") },
      {
        type: "permission_requested",
        request: permission("p3"),
      },
    );
    expect(state.permissions.map((request) => request.id)).toEqual(["p1", "p2", "p3"]);
    expect(activity(state).kind).toBe("permission");
    state = run(state, { type: "permission_resolved", id: "p1" });
    expect(state.permissions.map((request) => request.id)).toEqual(["p2", "p3"]);
    // Resolving out of order or twice is harmless.
    state = run(
      state,
      { type: "permission_resolved", id: "p3" },
      { type: "permission_resolved", id: "p3" },
    );
    expect(state.permissions.map((request) => request.id)).toEqual(["p2"]);
  });

  it("keeps what the person said instead on the record", () => {
    let state = run(running(), { type: "permission_requested", request: permission("p1") });
    const before = state.items.length;
    state = run(state, {
      type: "permission_resolved",
      id: "p1",
      feedback: "  use tabs instead ",
      now: 4000,
    });
    expect(state.permissions).toHaveLength(0);
    expect(state.items).toHaveLength(before + 1);
    expect(last(state)).toMatchObject({ type: "user", text: "use tabs instead", settled: true });
    // Said once: a repeated answer adds nothing, and no feedback adds nothing.
    state = run(state, {
      type: "permission_resolved",
      id: "p1",
      feedback: "use tabs instead",
      now: 4001,
    });
    expect(state.items).toHaveLength(before + 1);
    state = run(
      state,
      { type: "permission_requested", request: permission("p2") },
      { type: "permission_resolved", id: "p2" },
    );
    expect(state.items).toHaveLength(before + 1);
    expect(state.turn.running).toBe(true);
  });

  it("drops open dialogs when the turn ends", () => {
    let state = run(
      running(),
      { type: "permission_requested", request: permission("p1") },
      { type: "question_requested", request: question("q1") },
    );
    expect(state.questions).toHaveLength(1);
    state = run(state, { type: "prompt_finished", stopReason: "cancelled", error: null, now: 9 });
    expect(state.permissions).toEqual([]);
    expect(state.questions).toEqual([]);
  });
});

describe("prompt queue", () => {
  it("queues, shifts in order and pops the newest", () => {
    let state = run(
      running(),
      { type: "queue_push", text: "first", shell: false },
      { type: "queue_push", text: "ls", shell: true },
      { type: "queue_push", text: "third", shell: false },
    );
    expect(state.queue.map((entry) => entry.text)).toEqual(["first", "ls", "third"]);
    expect(state.queue[1]!.shell).toBe(true);
    state = run(state, { type: "queue_pop" });
    expect(state.queue.map((entry) => entry.text)).toEqual(["first", "ls"]);
    state = run(state, { type: "queue_shift" });
    expect(state.queue.map((entry) => entry.text)).toEqual(["ls"]);
  });

  it("drops what was queued when the session it was meant for is left", () => {
    const state = run(
      running(),
      { type: "queue_push", text: "for the old session", shell: false },
      { type: "queue_push", text: "ls", shell: true },
    );
    expect(run(state, { type: "session_reset" }).queue).toEqual([]);
  });
});

describe("leaving the client", () => {
  it("closes a running turn where it stands: the tool row stays, marked interrupted", () => {
    let state = run(
      running(),
      say("Half an answer"),
      call("c1"),
      callUpdate("c1", { status: "in_progress" }),
      { type: "queue_push", text: "later", shell: false },
    );
    expect(partition(state).live.length).toBeGreaterThan(0);
    state = run(state, { type: "client_closing", now: 9000 });
    expect(state.turn.running).toBe(false);
    expect(state.queue).toEqual([]);
    expect(state.items.every((item) => item.settled)).toBe(true);
    expect(tool(state, "c1")).toMatchObject({ interrupted: true, settled: true });
    // Everything is printed: nothing is left for the live area to take away.
    expect(partition(state).live).toEqual([]);
    expect(types(state)).toEqual(["banner", "user", "assistant", "tool"]);
  });

  it("closes a running ! command and the dialogs, and changes nothing else when idle", () => {
    let state = run(opened(), { type: "shell_started", key: "sh1", command: "sleep 30" });
    state = run(state, { type: "client_closing", now: 9000 });
    expect(last(state)).toMatchObject({
      type: "shell",
      running: false,
      settled: true,
      error: "Interrupted",
    });
    const idle = run(opened(), say("Done."), {
      type: "prompt_finished",
      stopReason: "end_turn",
      error: null,
      now: 5000,
    });
    expect(run(idle, { type: "client_closing", now: 9000 }).items).toEqual(idle.items);
  });
});

describe("replay of a loaded session", () => {
  it("prints nothing while replaying, then the history above a rule", () => {
    let state = run(initialState({ cwd: "/work", clientVersion: "0.1.0" }), {
      type: "replay_started",
    });
    state = run(
      state,
      update({
        sessionUpdate: "user_message_chunk",
        content: text("why does it fail?"),
        messageId: "u1",
      }),
      say("Because of the clock.", "a1"),
      call("c1", { kind: "edit" }),
      callUpdate("c1", { status: "completed", _meta: { locus: { summary: "Updated 1 line" } } }),
      update({ sessionUpdate: "user_message_chunk", content: text("thanks"), messageId: "u2" }),
      say("Done.", "a2"),
    );
    expect(partition(state)).toEqual({ fixed: [], live: [] });
    state = run(state, {
      type: "session_opened",
      sessionId: "old",
      modes: MODES,
      configOptions: CONFIG,
      meta: {},
      resumed: true,
      now: 9000,
    });
    expect(state.replaying).toBe(false);
    expect(types(state)).toEqual([
      "banner",
      "user",
      "assistant",
      "tool",
      "user",
      "assistant",
      "rule",
    ]);
    expect(state.items.every((item) => item.settled)).toBe(true);
    expect(last(state)).toMatchObject({ type: "rule", label: "resumed session" });
    expect(state.turn.running).toBe(false);
    const { fixed, live } = partition(state);
    expect(live).toEqual([]);
    expect(fixed.length).toBeGreaterThanOrEqual(7);
  });

  it("joins the chunks of one replayed user message", () => {
    const state = run(
      opened(),
      update({ sessionUpdate: "user_message_chunk", content: text("part one, "), messageId: "u1" }),
      update({ sessionUpdate: "user_message_chunk", content: text("part two"), messageId: "u1" }),
      update({ sessionUpdate: "user_message_chunk", content: text("another"), messageId: "u2" }),
    );
    expect(
      state.items
        .filter((item) => item.type === "user")
        .map((item) => (item as { text: string }).text),
    ).toEqual(["part one, part two", "another"]);
  });
});

describe("local items", () => {
  it("adds notices, errors, info and shell results", () => {
    let state = run(
      opened(),
      { type: "add_notice", severity: "info", title: "Copied" },
      { type: "add_error", message: "nope", detail: "trace" },
      { type: "add_info", title: "Status", rows: [["Model", "x"]] },
      { type: "shell_started", key: "sh1", command: "ls" },
    );
    expect(types(state)).toEqual(["banner", "notice", "error", "info", "shell"]);
    expect(partition(state).live).toHaveLength(1);
    state = run(state, {
      type: "shell_finished",
      key: "sh1",
      output: "a\nb\n",
      exitCode: 0,
      error: null,
    });
    expect(last(state)).toMatchObject({
      type: "shell",
      running: false,
      output: "a\nb\n",
      exitCode: 0,
      settled: true,
    });
    expect(partition(state).live).toEqual([]);
  });

  it("explains detail mode once", () => {
    let state = run(opened(), { type: "toggle_detail" });
    expect(state.detail).toBe(true);
    expect(last(state)).toMatchObject({ type: "notice", title: "Detail mode on" });
    state = run(state, { type: "toggle_detail" }, { type: "toggle_detail" });
    expect(state.detail).toBe(true);
    expect(types(state).filter((type) => type === "notice")).toHaveLength(1);
  });

  it("refreshes numbers from a status object", () => {
    const state = run(opened(), {
      type: "status",
      status: {
        contextUsed: 50000,
        contextSize: 100000,
        costUsd: 1.5,
        branch: "main",
        skills: ["review"],
        problems: ["bad rule"],
      },
    });
    expect(contextPercent(state)).toBe(50);
    expect(state.usage.cost).toEqual({ amount: 1.5, currency: "USD" });
    expect(state.session.status).toMatchObject({
      branch: "main",
      skills: ["review"],
      problems: ["bad rule"],
      cwd: "/work",
    });
    // Nulls from the engine (no price, no branch) leave what is known.
    const nulls = run(state, {
      type: "status",
      status: { costUsd: null, branch: null, contextSize: null },
    });
    expect(nulls.usage.cost).toEqual({ amount: 1.5, currency: "USD" });
    expect(contextPercent(nulls)).toBe(50);
  });
});

describe("engine exit", () => {
  it("ends the turn, shows the stderr tail and blocks further work", () => {
    let state = run(running(), say("Half"), call("c1"), {
      type: "queue_push",
      text: "later",
      shell: false,
    });
    state = run(state, {
      type: "engine_exited",
      code: 3,
      signal: null,
      stderr: "Traceback\nRuntimeError: boom",
      now: 7000,
    });
    expect(state.phase).toBe("crashed");
    expect(state.turn.running).toBe(false);
    expect(state.queue).toEqual([]);
    expect(last(state)).toMatchObject({ type: "error", detail: "Traceback\nRuntimeError: boom" });
    expect((last(state) as { message: string }).message).toContain("exit code 3");
    expect((last(state) as { message: string }).message).toContain("/exit");
    expect(state.items.every((item) => item.settled)).toBe(true);
    const killed = run(running(), {
      type: "engine_exited",
      code: null,
      signal: "SIGKILL",
      stderr: "",
      now: 1,
    });
    expect((last(killed) as { message: string }).message).toContain("signal SIGKILL");
  });
});

describe("the guess at the next message", () => {
  const guessed = (state: AppState, text = "run the tests"): AppState =>
    run(state, { type: "suggestion", text });

  it("is kept until the next turn starts, whenever it comes", () => {
    const idle = guessed(opened(), "  run   the\ntests ");
    expect(idle.suggestion).toBe("run the tests");
    // One that comes before the end of its turn is kept for the empty prompt too.
    expect(guessed(running()).suggestion).toBe("run the tests");

    const next = run(idle, { type: "prompt_started", text: "run the tests", now: 1 });
    expect(next.suggestion).toBeNull();
  });

  it("is dropped with the session, and not taken when empty or after a crash", () => {
    expect(run(guessed(opened()), { type: "session_reset" }).suggestion).toBeNull();
    expect(guessed(opened(), "   ").suggestion).toBeNull();
    const crashed = run(opened(), {
      type: "engine_exited",
      code: 1,
      signal: null,
      stderr: "",
      now: 1,
    });
    expect(guessed(crashed).suggestion).toBeNull();
  });
});

describe("the examples in the empty prompt", () => {
  it("are the engine's from the project's git, and the client's own without them", async () => {
    const { exampleShown, PLACEHOLDERS, promptOffer } = await import("../src/ui/state");
    const own = run(opened(), {
      type: "status",
      status: { examples: ["review my changes to src/a.py", "explain how src/b.py works"] },
    });
    expect(exampleShown({ placeholder: 0 }, own)).toBe("review my changes to src/a.py");
    expect(exampleShown({ placeholder: 3 }, own)).toBe("explain how src/b.py works");
    expect(exampleShown({ placeholder: 2 }, opened())).toBe(PLACEHOLDERS[2]);
    // The client's own start where the seed says; the engine's always at the first.
    expect(exampleShown({ placeholder: 0, exampleSeed: 1 }, opened())).toBe(PLACEHOLDERS[1]);
    expect(exampleShown({ placeholder: 0, exampleSeed: 3 }, own)).toBe(
      "review my changes to src/a.py",
    );
    // A guess after a turn comes before any example.
    const guessed = run(own, { type: "suggestion", text: "run the tests" });
    expect(promptOffer(guessed, { placeholder: 0 })).toEqual({
      text: "run the tests",
      guessed: true,
    });
    expect(promptOffer(own, { placeholder: 1 })).toEqual({
      text: "explain how src/b.py works",
      guessed: false,
    });
  });
});
