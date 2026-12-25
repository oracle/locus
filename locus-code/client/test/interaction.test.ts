// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Controller } from "../src/app/controller";
import { memoryHistory, type HistoryStore } from "../src/input/history";
import type { KeyEvent } from "../src/input/keys";
import type { PermissionRequest, QuestionRequest } from "../src/state/types";
import { Interaction } from "../src/ui/interaction";
import { PLACEHOLDERS, exampleShown } from "../src/ui/state";
import { DIALOG_GUARD_MS, TYPING_WINDOW_MS } from "../src/ui/typeAhead";

const key = (name: string, mods: Partial<KeyEvent> = {}): KeyEvent => ({
  name,
  text: "",
  ctrl: false,
  alt: false,
  shift: false,
  ...mods,
});
const text = (value: string): KeyEvent => key("text", { text: value });

interface Rig {
  controller: Controller;
  interaction: Interaction;
  history: HistoryStore;
  suspended: () => number;
  type(value: string): void;
  press(...events: KeyEvent[]): void;
}

/** A controller with no engine behind it: what is submitted waits in its queue. */
function rig(): Rig {
  const controller = new Controller({
    cwd: "/work",
    clientVersion: "0.1.0",
    schedule: (flush) => {
      flush();
    },
  });
  const history = memoryHistory();
  let suspended = 0;
  const interaction = new Interaction(controller, {
    history,
    fileDebounceMs: 0,
    onSuspend: () => (suspended += 1),
  });
  return {
    controller,
    interaction,
    history,
    suspended: () => suspended,
    type: (value) => {
      for (const character of value) interaction.handleKey(text(character));
    },
    press: (...events) => {
      for (const event of events) interaction.handleKey(event);
    },
  };
}

/** What waits to be sent, without the ids. */
const queued = (r: Rig): { text: string; shell: boolean }[] =>
  r.controller.getState().queue.map((entry) => ({ text: entry.text, shell: entry.shell }));

const permission: PermissionRequest = {
  id: "p1",
  toolCallId: "c1",
  title: "Edit(README.md)",
  kind: "edit",
  tool: "edit",
  rawInput: {},
  content: [{ type: "diff", path: "/work/README.md", oldText: "a\n", newText: "b\n" }],
  reason: null,
  options: [
    { optionId: "allow_once", name: "Yes", kind: "allow_once" },
    { optionId: "allow_always", name: "Yes, and don't ask again", kind: "allow_always" },
    {
      optionId: "reject_once",
      name: "No, and tell the agent what to do instead",
      kind: "reject_once",
    },
  ],
};

const questions: QuestionRequest = {
  id: "q1",
  toolCallId: "ask",
  questions: [
    {
      question: "Which features do you want?",
      header: "Features",
      multiSelect: true,
      options: [
        { label: "Alpha", description: "" },
        { label: "Beta", description: "" },
        { label: "Gamma", description: "" },
      ],
    },
    {
      question: "Which colour?",
      header: "Colour",
      multiSelect: false,
      options: [
        { label: "Red", description: "" },
        { label: "Blue", description: "" },
      ],
    },
  ],
};

describe("the example in an empty prompt", () => {
  it("is put into the prompt by tab, to send or to change", () => {
    const r = rig();
    const shown = exampleShown(r.interaction.getState(), r.controller.getState());
    // No engine has said anything: the client's own examples.
    expect(PLACEHOLDERS).toContain(shown);

    r.press(key("tab"));

    const editor = r.interaction.getState().editor;
    expect(editor.text).toBe(shown);
    expect(editor.cursor).toBe(shown.length);
    r.type(" briefly");
    r.press(key("enter"));
    expect(queued(r)).toEqual([{ text: `${shown} briefly`, shell: false }]);
  });

  it("is left alone once something is typed, and in shell mode", () => {
    const typed = rig();
    typed.type("fix");
    typed.press(key("tab"));
    expect(typed.interaction.getState().editor.text).toBe("fix");

    const shell = rig();
    shell.press(text("!"));
    expect(shell.interaction.getState().shellMode).toBe(true);
    shell.press(key("tab"));
    expect(shell.interaction.getState().editor.text).toBe("");
  });

  it("is not what shift+tab does: that changes the mode", () => {
    const r = rig();
    r.press(key("tab", { shift: true }));
    expect(r.interaction.getState().editor.text).toBe("");
  });
});

describe("shell mode is decided by what is sent", () => {
  it("takes a chunk that starts with ! as a command, however it arrived", () => {
    const r = rig();
    // Typed fast, or while the client was busy: one chunk, then enter.
    r.press(text("!echo batched"));
    expect(r.interaction.getState().shellMode).toBe(true);
    expect(r.interaction.getState().editor.text).toBe("echo batched");
    r.press(key("enter"));
    expect(queued(r)).toEqual([{ text: "echo batched", shell: true }]);
    expect(r.interaction.getState().shellMode).toBe(false);
    expect(r.history.entries()).toEqual(["!echo batched"]);
  });

  it("does the same key by key and for a paste", () => {
    const typed = rig();
    typed.type("!ls -la");
    typed.press(key("enter"));
    expect(queued(typed)).toEqual([{ text: "ls -la", shell: true }]);

    const pasted = rig();
    pasted.interaction.handlePaste("!git status");
    expect(pasted.interaction.getState().shellMode).toBe(true);
    expect(pasted.interaction.getState().editor.text).toBe("git status");
    pasted.press(key("enter"));
    expect(queued(pasted)).toEqual([{ text: "git status", shell: true }]);
  });

  it("looks at the line when it is sent: a ! put in front afterwards counts", () => {
    const r = rig();
    r.type("ls");
    r.press(key("home"), text("!"));
    expect(r.interaction.getState().shellMode).toBe(false);
    expect(r.interaction.getState().editor.text).toBe("!ls");
    r.press(key("enter"));
    expect(queued(r)).toEqual([{ text: "ls", shell: true }]);
    expect(r.history.entries()).toEqual(["!ls"]);
  });

  it("leaves a ! inside a sentence alone and sends nothing for a lone !", () => {
    const r = rig();
    r.type("hello !world");
    r.press(key("enter"));
    expect(queued(r)).toEqual([{ text: "hello !world", shell: false }]);
    r.press(text("!"), key("enter"));
    expect(r.controller.getState().queue).toHaveLength(1);
    expect(r.interaction.getState().shellMode).toBe(true);
  });
});

describe("type-ahead does not answer a dialog", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(1_000_000);
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  function asking() {
    const r = rig();
    const answer = vi.spyOn(r.controller, "answerPermission");
    return { r, answer };
  }

  it("ignores the enter that ends a sentence typed while the dialog opened", () => {
    const { r, answer } = asking();
    r.type("echo my ne");
    vi.advanceTimersByTime(100);
    r.controller.dispatch({ type: "permission_requested", request: permission });
    // The rest of the sentence lands in the dialog, then its enter.
    vi.advanceTimersByTime(30);
    r.type("xt message");
    vi.advanceTimersByTime(30);
    r.press(key("enter"));
    expect(answer).not.toHaveBeenCalled();
    expect(r.interaction.getState().hint?.text).toBe("Ignored: this opened while you were typing");
    // What was typed before the dialog is still in the composer, the rest was dropped.
    expect(r.interaction.getState().editor.text).toBe("echo my ne");

    // Read it, then answer: the same key now counts.
    vi.advanceTimersByTime(DIALOG_GUARD_MS);
    r.press(key("enter"));
    expect(answer).toHaveBeenCalledWith("p1", {
      outcome: { outcome: "selected", optionId: "allow_once" },
    });
  });

  it("holds the guard for its length after the dialog opened, and no longer", () => {
    const { r, answer } = asking();
    r.type("x");
    vi.advanceTimersByTime(TYPING_WINDOW_MS - 1);
    r.controller.dispatch({ type: "permission_requested", request: permission });
    vi.advanceTimersByTime(DIALOG_GUARD_MS - 1);
    r.press(key("enter"));
    expect(answer).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    r.press(key("enter"));
    expect(answer).toHaveBeenCalledTimes(1);
  });

  it("does not guard a dialog that opens when nobody is typing", () => {
    const idle = asking();
    idle.r.type("x");
    vi.advanceTimersByTime(TYPING_WINDOW_MS);
    idle.r.controller.dispatch({ type: "permission_requested", request: permission });
    idle.r.press(key("enter"));
    expect(idle.answer).toHaveBeenCalledTimes(1);

    // Sending a message is not typing: the dialog it leads to answers at once.
    const sent = asking();
    sent.r.type("edit README.md");
    sent.r.press(key("enter"));
    vi.advanceTimersByTime(20);
    sent.r.controller.dispatch({ type: "permission_requested", request: permission });
    sent.r.press(key("enter"));
    expect(sent.answer).toHaveBeenCalledTimes(1);
  });

  it("ignores number keys and space too, and lets the arrows and esc through", () => {
    const { r, answer } = asking();
    r.type("step 3 of");
    r.controller.dispatch({ type: "permission_requested", request: permission });
    r.press(text("3"));
    expect(r.interaction.getState().permission).toBeNull();
    r.press(key("down"));
    expect(r.interaction.getState().permission).toMatchObject({ selected: 1, feedback: null });
    r.press(key("escape"));
    expect(answer).toHaveBeenCalledWith("p1", { outcome: { outcome: "cancelled" } });

    const asked = rig();
    asked.type("a b");
    asked.controller.dispatch({ type: "question_requested", request: questions });
    asked.press(key("space"), text(" "), text("2"));
    expect(asked.interaction.getState().question).toBeNull();
    vi.advanceTimersByTime(DIALOG_GUARD_MS);
    asked.press(key("space"));
    expect(asked.interaction.getState().question).toMatchObject({ checked: [0] });
  });

  it("holds enter off after a stray key in an open dialog, but not after another enter", () => {
    const { r, answer } = asking();
    r.controller.dispatch({ type: "permission_requested", request: permission });
    vi.advanceTimersByTime(5000);
    r.press(text("y"));
    vi.advanceTimersByTime(100);
    r.press(key("enter"));
    expect(answer).not.toHaveBeenCalled();
    // Pressing enter again and again does not push the moment away.
    vi.advanceTimersByTime(250);
    r.press(key("enter"));
    vi.advanceTimersByTime(250);
    r.press(key("enter"));
    expect(answer).toHaveBeenCalledTimes(1);
  });

  it("does not guard the text field of a dialog", () => {
    const { r, answer } = asking();
    r.controller.dispatch({ type: "permission_requested", request: permission });
    r.press(text("3"));
    r.type("use tabs");
    r.press(key("enter"));
    expect(answer).toHaveBeenCalledWith("p1", {
      outcome: { outcome: "selected", optionId: "reject_once" },
      _meta: { locus: { feedback: "use tabs" } },
    });
  });
});

describe("question dialog", () => {
  function asking(request: QuestionRequest = questions) {
    const r = rig();
    const answer = vi.spyOn(r.controller, "answerQuestion");
    r.controller.dispatch({ type: "question_requested", request });
    return { r, answer };
  }

  it("keeps the ticks of the question before when left goes back to it", () => {
    const { r, answer } = asking();
    // Tick Alpha and Gamma, confirm, then go back.
    r.press(key("space"), key("down"), key("down"), key("space"), key("enter"));
    expect(r.interaction.getState().question).toMatchObject({ index: 1, selected: 0 });
    r.press(key("left"));
    expect(r.interaction.getState().question).toMatchObject({
      index: 0,
      selected: 2,
      checked: [0, 2],
    });
    expect(r.interaction.getState().question!.answers[0]).toBe("Alpha, Gamma");
    // Enter confirms the same ticks; the second question is then answered.
    r.press(key("enter"), key("down"), key("enter"));
    expect(answer).toHaveBeenCalledWith("q1", { answers: ["Alpha, Gamma", "Blue"] });
  });

  it("returns with right once the question has an answer, and restores the chosen row", () => {
    const { r, answer } = asking();
    r.press(key("right"));
    expect(r.interaction.getState().question).toBeNull();
    r.press(key("down"), key("space"), key("enter"), key("down"));
    expect(r.interaction.getState().question).toMatchObject({ index: 1, selected: 1 });
    r.press(key("left"));
    expect(r.interaction.getState().question).toMatchObject({ index: 0, checked: [1] });
    r.press(key("right"));
    expect(r.interaction.getState().question).toMatchObject({ index: 1, selected: 1 });
    r.press(key("enter"));
    expect(answer).toHaveBeenCalledWith("q1", { answers: ["Beta", "Blue"] });
  });

  it("keeps free text given through Other when going back", () => {
    const request: QuestionRequest = {
      ...questions,
      questions: [questions.questions[1]!, questions.questions[0]!],
    };
    const { r } = asking(request);
    r.press(text("3"), key("enter"));
    r.type("teal");
    r.press(key("enter"));
    expect(r.interaction.getState().question).toMatchObject({ index: 1 });
    r.press(key("left"));
    expect(r.interaction.getState().question).toMatchObject({
      index: 0,
      selected: 2,
      otherText: "teal",
    });
  });

  it("answers by position: two questions with the same wording keep their own answers", () => {
    const same: QuestionRequest = {
      id: "q2",
      toolCallId: "ask",
      questions: [
        {
          question: "Same?",
          header: "First",
          multiSelect: false,
          options: [
            { label: "one", description: "" },
            { label: "two", description: "" },
          ],
        },
        {
          question: "Same?",
          header: "Second",
          multiSelect: false,
          options: [
            { label: "three", description: "" },
            { label: "four", description: "" },
          ],
        },
      ],
    };
    const { r, answer } = asking(same);
    r.press(key("enter"), key("down"), key("enter"));
    expect(answer).toHaveBeenCalledWith("q2", { answers: ["one", "four"] });
  });

  it("still answers cancelled on esc", () => {
    const { r, answer } = asking();
    r.press(key("space"), key("enter"), key("escape"));
    expect(answer).toHaveBeenCalledWith("q1", { cancelled: true });
  });
});

describe("other keys", () => {
  it("scrolls a long dialog body with page keys, within what the view laid out", () => {
    const r = rig();
    r.controller.dispatch({ type: "permission_requested", request: permission });
    r.press(key("pagedown"));
    expect(r.interaction.getState().permission).toBeNull();
    r.interaction.setBodyScroll(30, 8);
    r.press(key("pagedown"));
    expect(r.interaction.getState().permission).toMatchObject({ scroll: 8, selected: 0 });
    r.press(key("pagedown"), key("pagedown"), key("pagedown"), key("pagedown"));
    expect(r.interaction.getState().permission).toMatchObject({ scroll: 30 });
    r.press(key("pageup"));
    expect(r.interaction.getState().permission).toMatchObject({ scroll: 22 });
    r.press(key("up", { shift: true }), key("down", { shift: true }), key("up", { shift: true }));
    expect(r.interaction.getState().permission).toMatchObject({ scroll: 14, selected: 0 });
    r.press(key("down"));
    expect(r.interaction.getState().permission).toMatchObject({ scroll: 14, selected: 1 });
  });

  it("asks to be suspended on ctrl+z, whatever has the keyboard", () => {
    const r = rig();
    r.type("draft");
    r.press(key("z", { ctrl: true }));
    expect(r.suspended()).toBe(1);
    expect(r.interaction.getState().editor.text).toBe("draft");
    r.controller.dispatch({ type: "permission_requested", request: permission });
    r.press(key("z", { ctrl: true }));
    expect(r.suspended()).toBe(2);
    expect(r.controller.getState().permissions).toHaveLength(1);
  });

  it("completes a file name with a space or a quote in a form that reads back", async () => {
    const r = rig();
    const files = vi.spyOn(r.controller, "requestFiles");
    files.mockResolvedValue(['docs/the "big" plan.md', "docs/release notes.md"]);
    r.type("see @doc");
    await vi.waitFor(() => {
      expect(r.interaction.getState().menu?.items).toHaveLength(2);
    });
    r.press(key("tab"));
    expect(r.interaction.getState().editor.text).toBe('see @"docs/the \\"big\\" plan.md" ');
    expect(r.interaction.getState().menu).toBeNull();

    // An open quote keeps completing, spaces included.
    files.mockResolvedValue(["docs/release notes.md"]);
    r.type('and @"docs/release n');
    await vi.waitFor(() => {
      expect(r.interaction.getState().menu?.items).toHaveLength(1);
    });
    expect(files).toHaveBeenLastCalledWith("docs/release n");
    r.press(key("tab"));
    expect(r.interaction.getState().editor.text).toBe(
      'see @"docs/the \\"big\\" plan.md" and @"docs/release notes.md" ',
    );
  });
});
