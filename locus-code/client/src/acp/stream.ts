// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * Message streams for the ACP connection: newline-delimited JSON over the
 * engine's stdio, an in-memory pair for tests, and a tap that traces traffic
 * and hands `session/update` notifications to the client unvalidated.
 */
import { StringDecoder } from "node:string_decoder";
import type { AnyMessage, Stream } from "@agentclientprotocol/sdk";

export type TraceDirection = "send" | "recv" | "drop";
export type Trace = (direction: TraceDirection, payload: unknown) => void;

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/**
 * A trace that leaves out what the person typed in answer to a secret
 * question. The debug log records every message; an API key is not one of the
 * things it is for.
 */
export function withoutSecrets(trace: Trace): Trace {
  const asked = new Set<string>();
  return (direction, payload) => {
    if (isObject(payload)) {
      const id = payload["id"];
      const key = typeof id === "string" || typeof id === "number" ? String(id) : null;
      if (direction === "recv" && key !== null && payload["method"] === "_locus/ask_user") {
        const params = payload["params"];
        const questions =
          isObject(params) && Array.isArray(params["questions"]) ? params["questions"] : [];
        if (questions.some((question) => isObject(question) && question["secret"] === true))
          asked.add(key);
      } else if (
        direction === "send" &&
        key !== null &&
        !("method" in payload) &&
        asked.delete(key)
      ) {
        const { result: _answer, ...rest } = payload;
        trace(direction, { ...rest, result: "[withheld: the answer to a secret question]" });
        return;
      }
    }
    trace(direction, payload);
  };
}

/**
 * JSON-RPC messages over a pair of Node streams, one JSON object per line.
 * A line that is not a JSON object (a stray print from the engine) is dropped
 * and traced; it never reaches the protocol layer and is never answered.
 */
export function nodeMessageStream(
  input: NodeJS.ReadableStream,
  output: NodeJS.WritableStream,
  trace?: Trace,
): Stream {
  const readable = new ReadableStream<AnyMessage>({
    start(controller) {
      const decoder = new StringDecoder("utf8");
      let buffer = "";
      let finished = false;
      const handleLine = (raw: string): void => {
        const text = raw.trim();
        if (text === "") return;
        let message: unknown;
        try {
          message = JSON.parse(text);
        } catch {
          trace?.("drop", text);
          return;
        }
        if (!isObject(message)) {
          trace?.("drop", text);
          return;
        }
        controller.enqueue(message as AnyMessage);
      };
      const finish = (error?: unknown): void => {
        if (finished) return;
        finished = true;
        if (error) {
          controller.error(error);
          return;
        }
        buffer += decoder.end();
        if (buffer !== "") handleLine(buffer);
        controller.close();
      };
      input.on("data", (chunk: Buffer | string) => {
        if (finished) return;
        buffer += typeof chunk === "string" ? chunk : decoder.write(chunk);
        let newline = buffer.indexOf("\n");
        while (newline !== -1) {
          handleLine(buffer.slice(0, newline));
          buffer = buffer.slice(newline + 1);
          newline = buffer.indexOf("\n");
        }
      });
      input.on("end", () => {
        finish();
      });
      input.on("close", () => {
        finish();
      });
      input.on("error", (error) => {
        finish(error);
      });
    },
  });
  const writable = new WritableStream<AnyMessage>({
    write(message) {
      return new Promise<void>((resolve, reject) => {
        output.write(JSON.stringify(message) + "\n", (error) => {
          if (error) reject(error);
          else resolve();
        });
      });
    },
  });
  return { readable, writable };
}

/** Two connected in-memory streams: what one side writes, the other reads. */
export function memoryStreamPair(): [Stream, Stream] {
  const aToB = new TransformStream<AnyMessage, AnyMessage>();
  const bToA = new TransformStream<AnyMessage, AnyMessage>();
  return [
    { readable: bToA.readable, writable: aToB.writable },
    { readable: aToB.readable, writable: bToA.writable },
  ];
}

export interface TapHooks {
  /** Receives the params of every `session/update` notification, in order. */
  onSessionUpdate: (params: unknown) => void;
  trace?: Trace | undefined;
}

const YIELD_EVERY = 64;

/**
 * Wraps a message stream. `session/update` notifications are taken out and
 * delivered to `onSessionUpdate` as they are: the client reads them
 * defensively, so an update the SDK's schema would reject is still shown
 * rather than dropped. Everything else passes through to the SDK. Order is
 * kept: an update is delivered before any later message is read.
 */
export function tapStream(stream: Stream, hooks: TapHooks): Stream {
  const reader = stream.readable.getReader();
  let burst = 0;
  const readable = new ReadableStream<AnyMessage>(
    {
      async pull(controller) {
        for (;;) {
          const { value, done } = await reader.read();
          if (done) {
            controller.close();
            return;
          }
          hooks.trace?.("recv", value);
          const message = value as Record<string, unknown>;
          if (message["method"] === "session/update" && !("id" in message)) {
            try {
              hooks.onSessionUpdate(message["params"]);
            } catch {
              // A handler failure must not stall the connection.
            }
            burst += 1;
            // Let the interface draw and read keys during a long burst.
            if (burst % YIELD_EVERY === 0)
              await new Promise<void>((resolve) => setImmediate(resolve));
            continue;
          }
          burst = 0;
          controller.enqueue(value);
          return;
        }
      },
      cancel(reason) {
        return reader.cancel(reason);
      },
    },
    { highWaterMark: 0 },
  );
  const writer = stream.writable.getWriter();
  const writable = new WritableStream<AnyMessage>({
    write(message) {
      hooks.trace?.("send", message);
      return writer.write(message);
    },
    close() {
      return writer.close();
    },
    abort(reason) {
      return writer.abort(reason);
    },
  });
  return { readable, writable };
}
