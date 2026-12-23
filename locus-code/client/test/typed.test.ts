// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

import { describe, expect, it } from "vitest";
import type { EngineConnection, PromptOutcome } from "../src/acp/connection";
import { Controller } from "../src/app/controller";
import type { Item } from "../src/state/types";

interface Sent {
  what: string;
  finish(outcome?: Partial<PromptOutcome>): void;
}

/**
 * A controller on a connection whose turns the test ends by hand. With
 * `hold`, the session does not open until the test calls `open`, and
 * `started` settles once it has. `holdNext` does the same to the session
 * opened next.
 */
async function scripted(options: { hold?: boolean; prompt?: string } = {}): Promise<{
  controller: Controller;
  open(): void;
  holdNext(): void;
  started: Promise<void>;
  sent: Sent[];
  /** The counts the engine was told, in order. */
  told: number[];
  /** The engine takes what was typed (`_locus/typed`). */
  take(sessionId?: string): string[];
  users(): string[];
  queued(): string[];
}> {
  const sent: Sent[] = [];
  const told: number[] = [];
  let open = (): void => {};
  let opened: Promise<void> = Promise.resolve();
  const holdNext = (): void => {
    opened = new Promise<void>((resolve) => {
      open = resolve;
    });
  };
  if (options.hold) holdNext();
  const connection = {
    closed: new Promise<void>(() => {}),
    isClosed: false,
    close: () => {},
    initialize: async () => ({ name: "fake", version: "1", engine: "", sdk: "" }),
    newSession: async () => {
      await opened;
      return { sessionId: "s1", modes: null, configOptions: null, meta: {} };
    },
    listSessions: async () => [],
    closeSession: async () => {},
    cancel: async () => {},
    waiting: async (_sessionId: string, count: number) => {
      told.push(count);
    },
    shell: async () => ({ output: "", exitCode: 0, timedOut: false }),
    prompt: (_sessionId: string, blocks: { type: string; text?: string }[]) =>
      new Promise<PromptOutcome>((resolve) => {
        sent.push({
          what: blocks.map((block) => block.text ?? "").join(""),
          finish: (outcome = {}) => {
            resolve({ stopReason: "end_turn", error: null, ...outcome });
          },
        });
      }),
  };
  const controller = new Controller({
    cwd: "/work",
    clientVersion: "0.1.0",
    schedule: (flush) => {
      flush();
    },
  });
  controller.attach(connection as unknown as EngineConnection);
  const started = controller.start(options.prompt ? { prompt: options.prompt } : {});
  if (!options.hold) await started;
  const texts = (items: readonly Item[]): string[] =>
    items.flatMap((item) => (item.type === "user" ? [item.text] : []));
  return {
    controller,
    open: () => {
      open();
    },
    holdNext,
    started,
    sent,
    told,
    take: (sessionId = "s1") => controller.handlers.onTyped?.({ sessionId }) ?? [],
    users: () => texts(controller.getState().items),
    queued: () => controller.getState().queue.map((entry) => entry.text),
  };
}

const settle = (): Promise<void> => new Promise((resolve) => setTimeout(resolve, 0));

describe("a message typed before the session has opened", () => {
  it("waits, and is sent as soon as the session is there", async () => {
    // The engine takes a moment to start, and people type at once. The
    // message used to stay "queued" for good: nothing sent it.
    const f = await scripted({ hold: true });
    f.controller.submit("what does this project do?");
    expect(f.queued()).toEqual(["what does this project do?"]);
    expect(f.sent).toHaveLength(0);

    f.open();
    await f.started;

    expect(f.sent.map((turn) => turn.what)).toEqual(["what does this project do?"]);
    expect(f.queued()).toEqual([]);
    expect(f.users()).toEqual(["what does this project do?"]);
  });

  it("goes after the prompt of the command line", async () => {
    const f = await scripted({ hold: true, prompt: "from the command line" });
    f.controller.submit("typed early");

    f.open();
    await f.started;

    expect(f.sent.map((turn) => turn.what)).toEqual(["from the command line"]);
    expect(f.queued()).toEqual(["typed early"]);
    f.sent[0]!.finish();
    await settle();
    expect(f.sent.map((turn) => turn.what)).toEqual(["from the command line", "typed early"]);
    expect(f.queued()).toEqual([]);
  });

  it("is sent after /clear has opened the new session", async () => {
    const f = await scripted();
    f.holdNext();
    const cleared = f.controller.clearSession();
    await settle();
    f.controller.submit("in the new session");
    expect(f.queued()).toEqual(["in the new session"]);
    f.open();
    await cleared;

    expect(f.sent.map((turn) => turn.what)).toEqual(["in the new session"]);
    expect(f.queued()).toEqual([]);
  });
});

describe("a message typed while the agent works", () => {
  it("is told to the engine, and joins the conversation when the engine takes it", async () => {
    const f = await scripted();
    f.controller.submit("format the project");
    f.controller.submit("use tabs, not spaces");
    expect(f.queued()).toEqual(["use tabs, not spaces"]);
    expect(f.told).toEqual([1]);

    expect(f.take()).toEqual(["use tabs, not spaces"]);
    expect(f.queued()).toEqual([]);
    expect(f.users()).toEqual(["format the project", "use tabs, not spaces"]);

    // It was read in the running turn: it is not sent again when the turn ends.
    f.sent[0]!.finish();
    await settle();
    expect(f.sent.map((turn) => turn.what)).toEqual(["format the project"]);
    expect(f.controller.getState().turn.running).toBe(false);
  });

  it("is sent as the next turn when the engine never took it", async () => {
    const f = await scripted();
    f.controller.submit("first");
    f.controller.submit("second");
    f.sent[0]!.finish();
    await settle();
    expect(f.sent.map((turn) => turn.what)).toEqual(["first", "second"]);
    expect(f.users()).toEqual(["first", "second"]);
  });

  it("can be taken back before the engine reads it, and the engine is told", async () => {
    const f = await scripted();
    f.controller.submit("first");
    f.controller.submit("no, wait");
    expect(f.told).toEqual([1]);

    expect(f.controller.popQueued()?.text).toBe("no, wait");
    expect(f.told).toEqual([1, 0]);
    expect(f.take()).toEqual([]);
    expect(f.users()).toEqual(["first"]);
  });

  it("is handed over oldest first, several at once", async () => {
    const f = await scripted();
    f.controller.submit("first");
    f.controller.submit("one");
    f.controller.submit("two");
    expect(f.told).toEqual([1, 2]);
    expect(f.take()).toEqual(["one", "two"]);
    expect(f.users()).toEqual(["first", "one", "two"]);
  });

  it("stops at the first line that is a turn of its own, and keeps the order", async () => {
    const f = await scripted();
    f.controller.submit("first");
    f.controller.submit("plain");
    f.controller.submit("ls -la", { shell: true });
    f.controller.submit("after the command");
    // Only what is ahead of the shell line can be read now.
    expect(f.told).toEqual([1]);
    expect(f.take()).toEqual(["plain"]);
    expect(f.queued()).toEqual(["ls -la", "after the command"]);
  });

  it.each([
    ["a command of the project", "/deploy staging"],
    ["a very long message", "x".repeat(8_001)],
  ])("leaves %s to a turn of its own", async (_what, line) => {
    const f = await scripted();
    f.controller.submit("first");
    f.controller.submit(line);
    expect(f.told).toEqual([]);
    expect(f.take()).toEqual([]);
    expect(f.queued()).toEqual([line]);
  });

  it("leaves a message with a picture to a turn of its own", async () => {
    const f = await scripted();
    f.controller.submit("first");
    f.controller.submit("look at [Image #1]", {
      images: [{ label: "[Image #1]", mimeType: "image/png", data: "AAAA" }] as never,
    });
    expect(f.told).toEqual([]);
    expect(f.take()).toEqual([]);
  });

  it("tells the engine at the start of a turn what was already waiting", async () => {
    const f = await scripted();
    f.controller.submit("first");
    f.controller.submit("second");
    f.controller.submit("third");
    expect(f.told).toEqual([1, 2]);
    f.sent[0]!.finish();
    await settle();
    // "second" became the turn; "third" waits, and the new turn is told so.
    expect(f.sent.map((turn) => turn.what)).toEqual(["first", "second"]);
    expect(f.told).toEqual([1, 2, 1]);
    expect(f.take()).toEqual(["third"]);
  });

  it("hands nothing to another session, or when no turn runs", async () => {
    const f = await scripted();
    expect(f.take()).toEqual([]);
    f.controller.submit("first");
    f.controller.submit("second");
    expect(f.take("another")).toEqual([]);
    expect(f.queued()).toEqual(["second"]);
  });
});
