// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * An engine that is already running, reached over a WebSocket.
 *
 * `locus acp --port <port>` listens on this machine and writes its address
 * and its token to `~/.locus/serve/<port>.json`, readable by the person only.
 * A client finds a running engine there ({@link runningEngines}), connects
 * with the token ({@link connectEngine}) and speaks the same protocol as over
 * the engine's standard input and output: one JSON-RPC message in each frame.
 */
import { readdirSync, readFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import type { AnyMessage, Stream } from "@agentclientprotocol/sdk";
import type { Trace } from "./stream";

/** What this module uses of a WebSocket: the one Node has, or a stand-in. */
export interface SocketLike {
  send(data: string): void;
  close(): void;
  addEventListener(type: string, listener: (event: { data?: unknown }) => void): void;
}

/** An engine that listens: where, the token it asks for, and its process. */
export interface RunningEngine {
  url: string;
  token: string;
  pid: number;
}

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** The folder the engines of this person write their connection files to. */
export function serveFolder(env: NodeJS.ProcessEnv = process.env, home = homedir()): string {
  return join(env["LOCUS_CODE_HOME"] || join(home, ".locus"), "serve");
}

function alive(pid: number): boolean {
  try {
    process.kill(pid, 0);
    return true;
  } catch (error) {
    // No such process; a process of another user counts as running.
    return isObject(error) && error["code"] === "EPERM";
  }
}

/**
 * The engines of this person that are listening now, newest file first. A
 * file whose engine is gone (it was killed before it could remove it) is
 * passed over, as is one that is not a connection file.
 */
export function runningEngines(folder: string = serveFolder()): RunningEngine[] {
  let names: string[];
  try {
    names = readdirSync(folder).filter((name) => name.endsWith(".json"));
  } catch {
    return [];
  }
  const found: RunningEngine[] = [];
  for (const name of names) {
    try {
      const said: unknown = JSON.parse(readFileSync(join(folder, name), "utf8"));
      if (!isObject(said)) continue;
      const { url, token, pid } = said;
      if (typeof url !== "string" || typeof token !== "string" || typeof pid !== "number") continue;
      // Only an engine of this machine: the file is not an address book.
      if (!/^ws:\/\/127\.0\.0\.1:\d+\//.test(url) || !alive(pid)) continue;
      found.push({ url, token, pid });
    } catch {
      continue;
    }
  }
  return found;
}

/** A socket as the protocol library reads one: a stream of messages each way. */
export function socketMessageStream(socket: SocketLike, trace?: Trace): Stream {
  // Ended once, however it ends: the socket closes, fails, or the reader lets go. A
  // socket says "close" after each of those, and a stream cannot be closed twice.
  let finished = false;
  let finish: () => void = () => {
    finished = true;
  };
  const readable = new ReadableStream<AnyMessage>({
    start(controller) {
      finish = (): void => {
        if (finished) return;
        finished = true;
        controller.close();
      };
      socket.addEventListener("message", (event) => {
        if (finished || typeof event.data !== "string") return;
        let message: unknown;
        try {
          message = JSON.parse(event.data);
        } catch {
          trace?.("drop", event.data);
          return;
        }
        if (!isObject(message)) {
          trace?.("drop", event.data);
          return;
        }
        trace?.("recv", message);
        controller.enqueue(message as AnyMessage);
      });
      // A socket that fails closes too: the end of the stream says both.
      socket.addEventListener("close", () => {
        finish();
      });
      socket.addEventListener("error", () => {
        finish();
      });
    },
    cancel() {
      // The reader let go: the stream is closed already, and only the socket is left.
      finished = true;
      socket.close();
    },
  });
  const writable = new WritableStream<AnyMessage>({
    write(message) {
      trace?.("send", message);
      socket.send(JSON.stringify(message));
    },
    close() {
      socket.close();
      finish();
    },
    abort() {
      socket.close();
      finish();
    },
  });
  return { readable, writable };
}

/** A connection to a running engine, and when it ended. */
export interface EngineSocket {
  stream: Stream;
  /** Resolves when the socket has closed, for any reason. */
  closed: Promise<void>;
  close(): void;
}

type SocketMaker = (url: string, init: { headers: Record<string, string> }) => SocketLike;

const nodeSocket: SocketMaker = (url, init) =>
  // Node's own client takes headers, and sends no Origin: the engine refuses one that does.
  new (WebSocket as unknown as new (url: string, init: unknown) => SocketLike)(url, init);

/**
 * Connects to `engine` with its token. Rejects when the engine refuses the
 * connection or is not there. `make` stands in for the socket in a test.
 */
export function connectEngine(
  engine: Pick<RunningEngine, "url" | "token">,
  trace?: Trace,
  make: SocketMaker = nodeSocket,
): Promise<EngineSocket> {
  return new Promise((resolve, reject) => {
    const socket = make(engine.url, { headers: { Authorization: `Bearer ${engine.token}` } });
    let opened = false;
    let ended: () => void = () => {};
    const closed = new Promise<void>((done) => {
      ended = done;
    });
    // Made before the socket opens: no message that follows the opening is missed.
    const stream = socketMessageStream(socket, trace);
    socket.addEventListener("open", () => {
      opened = true;
      resolve({
        stream,
        closed,
        close: () => {
          socket.close();
        },
      });
    });
    const failed = (): void => {
      ended();
      if (!opened) reject(new Error(`the engine at ${engine.url} did not take the connection`));
    };
    socket.addEventListener("close", failed);
    socket.addEventListener("error", failed);
  });
}
