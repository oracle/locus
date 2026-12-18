// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

import { describe, expect, it, vi } from "vitest";
import { withoutSecrets, type TraceDirection } from "../src/acp/stream";
import { Controller } from "../src/app/controller";
import { memoryHistory } from "../src/input/history";
import type { KeyEvent } from "../src/input/keys";
import { lineText } from "../src/render/text";
import type { QuestionRequest } from "../src/state/types";
import { Interaction } from "../src/ui/interaction";
import { questionView } from "../src/ui/questionView";
import { newQuestionUi, withOpenField } from "../src/ui/state";
import type { FrameContext } from "../src/ui/widgets";

// A made-up value, put together from parts so that no line of this file reads like a key.
const KEY = ["sk", "test", "0123456789abcdefghij"].join("-");

const key = (name: string, mods: Partial<KeyEvent> = {}): KeyEvent => ({
  name,
  text: "",
  ctrl: false,
  alt: false,
  shift: false,
  ...mods,
});
const ctx = (width: number): FrameContext =>
  ({ width, rows: 30, now: 0, spinner: 0 }) as unknown as FrameContext;

const secret: QuestionRequest = {
  id: "s1",
  toolCallId: "",
  questions: [
    {
      question: "Paste the API key for Anthropic.",
      header: "API key",
      multiSelect: false,
      options: [],
      secret: true,
    },
  ],
};

const optional: QuestionRequest = {
  id: "s2",
  toolCallId: "",
  questions: [
    {
      question: "Paste the API key for the endpoint.",
      header: "API key",
      multiSelect: false,
      options: [{ label: "No key", description: "It does not ask for one" }],
      secret: true,
    },
  ],
};

const plain: QuestionRequest = {
  id: "s3",
  toolCallId: "",
  questions: [
    { question: "The endpoint's address", header: "URL", multiSelect: false, options: [] },
  ],
};

function asking(request: QuestionRequest) {
  const controller = new Controller({
    cwd: "/work",
    clientVersion: "0.1.0",
    schedule: (flush) => {
      flush();
    },
  });
  const interaction = new Interaction(controller, {
    history: memoryHistory(),
    fileDebounceMs: 0,
    onSuspend: () => undefined,
  });
  const answer = vi.spyOn(controller, "answerQuestion");
  controller.dispatch({ type: "question_requested", request });
  return { interaction, answer, controller };
}

const shown = (request: QuestionRequest, interaction: Interaction): string =>
  questionView(
    request,
    withOpenField(interaction.getState().question ?? newQuestionUi(request.id), request),
    ctx(80),
    22,
  )
    .lines.map(lineText)
    .join("\n");

describe("a secret question", () => {
  it("takes a pasted key without choosing anything first, and answers with it", () => {
    const { interaction, answer } = asking(secret);
    interaction.handlePaste(`${KEY}\n`);
    interaction.handleKey(key("enter"));
    expect(answer).toHaveBeenCalledWith("s1", { answers: [KEY] });
    expect(interaction.getState().question).toBeNull();
  });

  it("shows how much was typed and nothing of what", () => {
    const { interaction } = asking(secret);
    interaction.handlePaste(KEY);
    const text = shown(secret, interaction);
    expect(text).not.toContain(KEY);
    expect(text).not.toContain(KEY.slice(0, 6));
    expect(text).not.toContain(KEY.slice(-4));
    expect(text).toContain("•");
    expect(text).toContain(`${KEY.length} characters, not shown`);
    expect(text).toContain("esc to cancel");
  });

  it("is typed key by key as well", () => {
    const { interaction, answer } = asking(secret);
    for (const character of "abc-123") interaction.handleKey(key("text", { text: character }));
    expect(shown(secret, interaction)).not.toContain("abc-123");
    interaction.handleKey(key("enter"));
    expect(answer).toHaveBeenCalledWith("s1", { answers: ["abc-123"] });
  });

  it("does not answer with nothing typed, and leaves on esc", () => {
    const { interaction, answer } = asking(secret);
    interaction.handleKey(key("enter"));
    expect(answer).not.toHaveBeenCalled();
    interaction.handleKey(key("escape"));
    expect(answer).toHaveBeenCalledWith("s1", { cancelled: true });
  });

  it("keeps the key out of the prompt history and the conversation", () => {
    const { interaction, controller } = asking(secret);
    interaction.handlePaste(KEY);
    interaction.handleKey(key("enter"));
    expect(JSON.stringify(controller.getState())).not.toContain(KEY);
  });

  it("offers the suggested answer first when there is one", () => {
    const { interaction, answer } = asking(optional);
    expect(shown(optional, interaction)).toContain("No key");
    interaction.handleKey(key("enter"));
    expect(answer).toHaveBeenCalledWith("s2", { answers: ["No key"] });
  });

  it("masks the field of a question that also has a suggested answer", () => {
    const { interaction, answer } = asking(optional);
    interaction.handleKey(key("down"));
    interaction.handleKey(key("enter"));
    interaction.handlePaste(KEY);
    expect(shown(optional, interaction)).not.toContain(KEY);
    interaction.handleKey(key("enter"));
    expect(answer).toHaveBeenCalledWith("s2", { answers: [KEY] });
  });
});

describe("a question with no suggested answers", () => {
  it("is its text field, shown as typed when it is not a secret", () => {
    const { interaction, answer } = asking(plain);
    interaction.handlePaste("https://gateway.example.com/v1");
    expect(shown(plain, interaction)).toContain("https://gateway.example.com/v1");
    interaction.handleKey(key("enter"));
    expect(answer).toHaveBeenCalledWith("s3", { answers: ["https://gateway.example.com/v1"] });
  });
});

describe("the debug log", () => {
  const ask = (id: number, isSecret: boolean): Record<string, unknown> => ({
    jsonrpc: "2.0",
    id,
    method: "_locus/ask_user",
    params: {
      sessionId: "s",
      toolCallId: "",
      questions: [{ question: "Key?", options: [], ...(isSecret ? { secret: true } : {}) }],
    },
  });

  it("leaves out the answer to a secret question and nothing else", () => {
    const written: [TraceDirection, unknown][] = [];
    const trace = withoutSecrets((direction, payload) => written.push([direction, payload]));
    trace("recv", ask(7, true));
    trace("send", { jsonrpc: "2.0", id: 7, result: { answers: [KEY] } });
    trace("recv", ask(8, false));
    trace("send", { jsonrpc: "2.0", id: 8, result: { answers: ["Blue"] } });
    // The same id used again for a request of the client's own is not an answer.
    trace("send", { jsonrpc: "2.0", id: 7, method: "session/prompt", params: { prompt: "hello" } });
    const text = JSON.stringify(written);
    expect(text).not.toContain(KEY);
    expect(text).toContain("withheld");
    expect(text).toContain("Blue");
    expect(text).toContain("hello");
    expect(written).toHaveLength(5);
  });
});
