// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

import { mkdtempSync, mkdirSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import type { AnyMessage } from "@agentclientprotocol/sdk";
import { describe, expect, it } from "vitest";
import type { EngineConnection, PromptOutcome } from "../src/acp/connection";
import {
  connectEngine,
  runningEngines,
  serveFolder,
  socketMessageStream,
  type SocketLike,
} from "../src/acp/socket";
import { Controller } from "../src/app/controller";

type Listener = (event: { data?: unknown }) => void;

/** A socket the test plays the engine's end of. */
class FakeSocket implements SocketLike {
  sent: string[] = [];
  closed = false;
  private readonly listeners = new Map<string, Listener[]>();

  send(data: string): void {
    this.sent.push(data);
  }

  close(): void {
    if (this.closed) return;
    this.closed = true;
    this.emit("close");
  }

  addEventListener(type: string, listener: Listener): void {
    this.listeners.set(type, [...(this.listeners.get(type) ?? []), listener]);
  }

  emit(type: string, data?: unknown): void {
    for (const listener of this.listeners.get(type) ?? []) listener({ data });
  }
}

async function readAll(stream: ReadableStream<AnyMessage>): Promise<AnyMessage[]> {
  const read: AnyMessage[] = [];
  const reader = stream.getReader();
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return read;
    read.push(value);
  }
}

describe("a socket as a stream of messages", () => {
  it("reads one message from each frame and passes over what is not one", async () => {
    const socket = new FakeSocket();
    const dropped: unknown[] = [];
    const stream = socketMessageStream(socket, (direction, payload) => {
      if (direction === "drop") dropped.push(payload);
    });
    socket.emit("message", '{"jsonrpc":"2.0","id":1,"result":{}}');
    socket.emit("message", "{not json");
    socket.emit("message", '"a string"');
    socket.emit("message", new Uint8Array([1, 2])); // the protocol is text
    socket.emit("message", '{"jsonrpc":"2.0","method":"session/update","params":{}}');
    socket.emit("close");

    const read = await readAll(stream.readable);
    expect(read.map((message) => ("id" in message ? "answer" : "note"))).toEqual([
      "answer",
      "note",
    ]);
    expect(dropped).toEqual(["{not json", '"a string"']);
  });

  it("writes each message as one frame, and closes the socket with the stream", async () => {
    const socket = new FakeSocket();
    const stream = socketMessageStream(socket);
    const writer = stream.writable.getWriter();
    await writer.write({ jsonrpc: "2.0", id: 1, method: "initialize", params: {} });
    expect(socket.sent.map((frame) => JSON.parse(frame) as { method: string })).toEqual([
      { jsonrpc: "2.0", id: 1, method: "initialize", params: {} },
    ]);
    await writer.close();
    expect(socket.closed).toBe(true);
    expect(await readAll(stream.readable)).toEqual([]);
  });

  it("ends once, though the socket says it closed after the reader let go", async () => {
    const socket = new FakeSocket();
    const stream = socketMessageStream(socket);
    await stream.readable.cancel(); // closes the socket, which then says so
    expect(socket.closed).toBe(true);
    expect(() => {
      socket.emit("close");
      socket.emit("error");
    }).not.toThrow();
  });

  it("ends when the socket fails, as when it closes", async () => {
    const socket = new FakeSocket();
    const stream = socketMessageStream(socket);
    socket.emit("error");
    expect(await readAll(stream.readable)).toEqual([]);
  });
});

describe("connecting to an engine that listens", () => {
  const engine = { url: "ws://127.0.0.1:8765/acp", token: "the-token" };

  it("sends the token in a header, and nothing else that names the client", async () => {
    const made: { url: string; init: { headers: Record<string, string> } }[] = [];
    const socket = new FakeSocket();
    const connecting = connectEngine(engine, undefined, (url, init) => {
      made.push({ url, init });
      return socket;
    });
    socket.emit("open");
    const connected = await connecting;

    expect(made).toEqual([
      { url: engine.url, init: { headers: { Authorization: "Bearer the-token" } } },
    ]);
    let ended = false;
    void connected.closed.then(() => {
      ended = true;
    });
    connected.close();
    await Promise.resolve();
    expect(ended).toBe(true);
  });

  it("says so when the engine does not take the connection", async () => {
    const socket = new FakeSocket();
    const connecting = connectEngine(engine, undefined, () => socket);
    socket.emit("close"); // refused: closed before it opened
    await expect(connecting).rejects.toThrow("did not take the connection");
  });
});

describe("finding an engine that is running", () => {
  it("reads the connection files of engines that are alive on this machine", () => {
    const folder = mkdtempSync(join(tmpdir(), "serve-"));
    const file = (name: string, said: unknown): void => {
      writeFileSync(join(folder, name), typeof said === "string" ? said : JSON.stringify(said));
    };
    const here = { url: "ws://127.0.0.1:8765/acp", token: "t", pid: process.pid };
    file("8765.json", here);
    file("8766.json", { ...here, url: "ws://127.0.0.1:8766/acp", pid: 2 ** 30 }); // gone
    file("8767.json", { ...here, url: "ws://elsewhere.example:8767/acp" }); // not this machine
    file("8768.json", { url: here.url, pid: process.pid }); // no token
    file("8769.json", "{not json");
    file("notes.txt", "not a connection file");
    mkdirSync(join(folder, "sub.json"));

    expect(runningEngines(folder)).toEqual([here]);
    expect(runningEngines(join(folder, "no-such-folder"))).toEqual([]);
  });

  it("looks where the engine writes: under the person's Locus Code home", () => {
    expect(serveFolder({}, "/home/me")).toBe(join("/home/me", ".locus", "serve"));
    expect(serveFolder({ LOCUS_CODE_HOME: "/elsewhere" }, "/home/me")).toBe(
      join("/elsewhere", "serve"),
    );
  });
});

describe("a turn that was running when the session was taken up", () => {
  type Json = Record<string, unknown>;

  /** A controller that resumes the session `s9`, whose status the test names. */
  async function resumed(status: Json): Promise<{ controller: Controller; sent: string[] }> {
    const sent: string[] = [];
    const opened = { sessionId: "s9", modes: null, configOptions: null, meta: status };
    const connection = {
      closed: new Promise<void>(() => {}),
      isClosed: false,
      close: () => {},
      capabilities: { loadSession: true, listSessions: true },
      initialize: async () => ({ name: "fake", version: "1", engine: "", sdk: "" }),
      newSession: async () => opened,
      loadSession: async () => opened,
      listSessions: async () => [{ sessionId: "s9", cwd: "/work", title: "", updatedAt: "" }],
      closeSession: async () => {},
      cancel: async () => {},
      waiting: async () => {},
      prompt: (_id: string, blocks: { text?: string }[]) => {
        sent.push(blocks.map((block) => block.text ?? "").join(""));
        return new Promise<PromptOutcome>(() => {});
      },
    };
    const controller = new Controller({
      cwd: "/work",
      clientVersion: "0.1.0",
      schedule: (flush) => {
        flush();
      },
    });
    controller.attach(connection as unknown as EngineConnection);
    await controller.start({ resume: "s9" });
    return { controller, sent };
  }

  const settle = (): Promise<void> => new Promise((resolve) => setTimeout(resolve, 0));

  it("is shown at work until the engine says it ended, and then what was typed goes", async () => {
    const f = await resumed({ turnRunning: true });
    expect(f.controller.getState().turn.running).toBe(true);

    f.controller.submit("and then run the tests"); // typed while it works: it waits
    expect(f.sent).toEqual([]);

    // Not this session's: nothing ends.
    f.controller.handlers.onTurnEnded?.({ sessionId: "another", stopReason: "end_turn" });
    expect(f.controller.getState().turn.running).toBe(true);

    f.controller.handlers.onTurnEnded?.({ sessionId: "s9", stopReason: "end_turn" });
    await settle();
    expect(f.sent).toEqual(["and then run the tests"]);
  });

  it("says how it ended when it did not end well", async () => {
    const f = await resumed({ turnRunning: true });
    f.controller.handlers.onTurnEnded?.({
      sessionId: "s9",
      stopReason: "end_turn",
      error: "the provider returned an error",
    });
    const state = f.controller.getState();
    expect(state.turn.running).toBe(false);
    expect(state.items.some((item) => item.type === "error")).toBe(true);
  });

  it("is not shown for a session that was idle, and a late notice changes nothing", async () => {
    const f = await resumed({ turnRunning: false });
    expect(f.controller.getState().turn.running).toBe(false);
    f.controller.handlers.onTurnEnded?.({ sessionId: "s9", stopReason: "cancelled" });
    expect(f.controller.getState().items.filter((item) => item.type === "notice")).toEqual([]);
  });
});
