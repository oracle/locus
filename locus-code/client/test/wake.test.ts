// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

import type { AnyMessage } from "@agentclientprotocol/sdk";
import { afterEach, describe, expect, it, vi } from "vitest";
import { EngineConnection, type PromptOutcome } from "../src/acp/connection";
import { memoryStreamPair } from "../src/acp/stream";
import { Controller } from "../src/app/controller";
import type { Item } from "../src/state/types";
import { closeSessions, startSession } from "./harness";

afterEach(closeSessions);

type Json = Record<string, unknown>;

interface Sent {
  /** The text of the prompt, or `wake:<id>` for a turn the engine asked for. */
  what: string;
  finish(outcome?: Partial<PromptOutcome>): void;
}

/** A controller on a connection whose turns the test ends by hand. */
async function scripted(): Promise<{
  controller: Controller;
  sent: Sent[];
  wake(params: Json): void;
  items(): Item[];
}> {
  const sent: Sent[] = [];
  let opened = 0;
  const connection = {
    closed: new Promise<void>(() => {}),
    isClosed: false,
    close: () => {},
    initialize: async () => ({ name: "fake", version: "1", engine: "", sdk: "" }),
    newSession: async () => ({
      sessionId: `s${(opened += 1)}`,
      modes: null,
      configOptions: null,
      meta: {},
    }),
    listSessions: async () => [],
    closeSession: async () => {},
    cancel: async () => {},
    waiting: async () => {},
    prompt: (_sessionId: string, blocks: { type: string; text?: string }[], wake?: string) =>
      new Promise<PromptOutcome>((resolve) => {
        sent.push({
          what: wake ? `wake:${wake}` : blocks.map((block) => block.text ?? "").join(""),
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
  await controller.start({});
  return {
    controller,
    sent,
    wake: (params) => controller.handlers.onWake?.({ sessionId: "s1", ...params }),
    items: () => controller.getState().items,
  };
}

const settle = (): Promise<void> => new Promise((resolve) => setTimeout(resolve, 0));

describe("a turn the engine asks for", () => {
  it("starts at once when nothing is running, without a line of the person's", async () => {
    const f = await scripted();
    f.wake({ wakeId: "w1.1", title: "Loop w1 (every 5m)" });
    expect(f.sent.map((turn) => turn.what)).toEqual(["wake:w1.1"]);
    expect(f.controller.getState().turn.running).toBe(true);
    // What is shown of it is the engine's to send: the client adds nothing of its own.
    expect(f.items().filter((item) => item.type === "user")).toEqual([]);
    f.sent[0]!.finish();
    await settle();
    expect(f.controller.getState().turn.running).toBe(false);
  });

  it("waits for the running turn, and lets what the person queued go first", async () => {
    const f = await scripted();
    f.controller.submit("first");
    f.controller.submit("second"); // queued behind the running turn
    f.wake({ wakeId: "w1.1", title: "Loop w1 (every 5m)" });
    expect(f.sent.map((turn) => turn.what)).toEqual(["first"]);

    f.sent[0]!.finish();
    await settle();
    expect(f.sent.map((turn) => turn.what)).toEqual(["first", "second"]);
    f.sent[1]!.finish();
    await settle();
    expect(f.sent.map((turn) => turn.what)).toEqual(["first", "second", "wake:w1.1"]);
    f.sent[2]!.finish();
    await settle();
    expect(f.sent).toHaveLength(3);
  });

  it("runs once however often it is asked for", async () => {
    const f = await scripted();
    f.controller.submit("busy");
    f.wake({ wakeId: "w1.1", title: "Loop" });
    f.wake({ wakeId: "w1.1", title: "Loop" });
    f.wake({ wakeId: "w2.2", title: "Scheduled prompt" });
    f.sent[0]!.finish();
    await settle();
    f.sent[1]!.finish();
    await settle();
    f.sent[2]?.finish();
    await settle();
    expect(f.sent.map((turn) => turn.what)).toEqual(["busy", "wake:w1.1", "wake:w2.2"]);
  });

  it("does not start when the engine took it back", async () => {
    const f = await scripted();
    f.controller.submit("busy");
    f.wake({ wakeId: "w1.1", title: "Loop" });
    f.wake({ wakeId: "w1.1", title: "Loop", withdrawn: true });
    f.sent[0]!.finish();
    await settle();
    expect(f.sent.map((turn) => turn.what)).toEqual(["busy"]);
  });

  it("is not ours to run when it names another session, or no wake", async () => {
    const f = await scripted();
    f.wake({ sessionId: "another", wakeId: "w1.1", title: "Loop" });
    f.wake({ title: "Loop" });
    f.wake({ wakeId: "", title: "Loop" });
    expect(f.sent).toEqual([]);
  });

  it("is dropped with the session it was for", async () => {
    const f = await scripted();
    f.controller.submit("busy");
    f.wake({ wakeId: "w1.1", title: "Loop" });
    await f.controller.clearSession();
    expect(f.controller.getState().session.id).toBe("s2");
    f.controller.submit("hello");
    f.sent[1]!.finish();
    await settle();
    expect(f.sent.map((turn) => turn.what)).toEqual(["busy", "hello"]);
  });

  it("shows a failure like any other turn's", async () => {
    const f = await scripted();
    f.wake({ wakeId: "w1.1", title: "Loop" });
    f.sent[0]!.finish({ error: "the model is not reachable" });
    await settle();
    expect(
      f
        .items()
        .filter((item) => item.type === "error")
        .map((item) => item.message),
    ).toEqual(["the model is not reachable"]);
  });
});

describe("the connection", () => {
  async function wired(): Promise<{
    connection: EngineConnection;
    read(): Promise<Json>;
    woken: Json[];
    engine: WritableStreamDefaultWriter<AnyMessage>;
  }> {
    const [clientSide, engineSide] = memoryStreamPair();
    const woken: Json[] = [];
    const connection = new EngineConnection(clientSide, {
      onSessionUpdate: () => {},
      onPermissionRequest: async () => ({ outcome: { outcome: "cancelled" } }),
      onAskUser: async () => ({ cancelled: true }),
      onWake: (params) => woken.push(params),
    });
    const reader = engineSide.readable.getReader();
    return {
      connection,
      woken,
      engine: engineSide.writable.getWriter(),
      read: async () => (await reader.read()).value as unknown as Json,
    };
  }

  it("says it can be woken, and names the wake in the prompt that answers it", async () => {
    const w = await wired();
    void w.connection.initialize("0.1.0").catch(() => {});
    const hello = await w.read();
    expect(((hello["params"] as Json)["clientCapabilities"] as Json)["_meta"]).toEqual({
      locus: { askUser: true, secretInput: true, wake: true },
    });

    void w.connection.prompt("s1", [], "w1.1").catch(() => {});
    const asked = await w.read();
    expect(asked["method"]).toBe("session/prompt");
    expect(asked["params"]).toEqual({
      sessionId: "s1",
      prompt: [],
      _meta: { locus: { wake: "w1.1" } },
    });

    void w.connection.prompt("s1", [{ type: "text", text: "hello" }]).catch(() => {});
    const typed = await w.read();
    expect(typed["params"]).toEqual({ sessionId: "s1", prompt: [{ type: "text", text: "hello" }] });
    w.connection.close();
  });

  it("hands a wake to the client and skips notifications it does not know", async () => {
    const w = await wired();
    await w.engine.write({
      jsonrpc: "2.0",
      method: "_locus/wake",
      params: { sessionId: "s1", wakeId: "w1.1", title: "Loop w1 (every 5m)" },
    });
    await w.engine.write({
      jsonrpc: "2.0",
      method: "_locus/something_new",
      params: { sessionId: "s1" },
    });
    await w.engine.write({
      jsonrpc: "2.0",
      method: "_locus/wake",
      params: "not an object",
    } as unknown as AnyMessage);
    await vi.waitFor(() => {
      expect(w.woken).toHaveLength(1);
    });
    await settle();
    expect(w.woken).toEqual([{ sessionId: "s1", wakeId: "w1.1", title: "Loop w1 (every 5m)" }]);
    w.connection.close();
  });
});

describe("a loop on the screen", () => {
  it("runs its next round by itself, with what started it and its prompt shown", async () => {
    const session = await startSession({ delay: 2 });
    await session.submit("loop check the build");
    await session.waitFor("Round 1 of: check the build");
    // Nobody types anything: the engine asks, the client starts the turn.
    await session.waitFor("Another round of: check the build");
    const screen = session.screen();
    expect(screen).toContain("Loop w1 (every 5m) started");
    const round = screen.indexOf("Loop w1 (every 5m)", screen.indexOf("Round 1 of"));
    const prompt = screen.indexOf("check the build", round);
    expect(round).toBeGreaterThan(-1);
    expect(prompt).toBeGreaterThan(round);
    expect(screen.indexOf("Another round of")).toBeGreaterThan(prompt);
    await session.waitFor(() => !session.controller.getState().turn.running);
    const users = session.controller.getState().items.filter((item) => item.type === "user");
    expect(users.map((item) => item.text)).toEqual(["loop check the build", "check the build"]);
  });

  it("lets a message typed during a round go before the next one", async () => {
    // Slow enough that the round is still running when the next line is typed.
    const session = await startSession({ delay: 40 });
    await session.submit("loop check the build");
    await session.submit("unloop");
    expect(session.controller.getState().queue.map((queued) => queued.text)).toEqual(["unloop"]);
    await session.waitFor("Stopped Loop w1 (every 5m)");
    await session.settle(200);
    expect(session.screen()).not.toContain("Another round of");
    expect(session.controller.getState().turn.running).toBe(false);
  });
});
