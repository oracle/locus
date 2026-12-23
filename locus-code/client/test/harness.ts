// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * Runs the real client (controller, interaction, Ink view) against the
 * scripted mock engine, in process: the two sides talk over a pair of
 * in-memory streams, so the whole protocol path is exercised.
 */
import { EventEmitter } from "node:events";
import { render as inkRender } from "ink";
import { render as libraryRender } from "ink-testing-library";
import { createElement } from "react";
import { EngineConnection } from "../src/acp/connection";
import { memoryStreamPair } from "../src/acp/stream";
import { Controller } from "../src/app/controller";
import type { StartOptions } from "../src/app/types";
import { memoryHistory, type HistoryStore } from "../src/input/history";
import type { PictureReader } from "../src/input/pictures";
import { App } from "../src/ui/App";
import { Interaction } from "../src/ui/interaction";
import { serveMock } from "./mock-engine";

// eslint-disable-next-line no-control-regex
const ANSI = /\u001b\[[0-9;?<>=]*[ -/]*[@-~]|\u001b\][^\u0007]*(?:\u0007|\u001b\\)/g;
export const stripAnsi = (text: string): string => text.replace(ANSI, "");

export const KEY = {
  enter: "\r",
  escape: "\u001b",
  tab: "\t",
  shiftTab: "\u001b[Z",
  up: "\u001b[A",
  down: "\u001b[B",
  left: "\u001b[D",
  right: "\u001b[C",
  backspace: "\u007f",
  ctrlC: "\u0003",
  ctrlD: "\u0004",
  ctrlO: "\u000f",
  ctrlL: "\u000c",
  ctrlJ: "\n",
  ctrlV: "\u0016",
  altEnter: "\u001b\r",
};

/** A terminal of a chosen size for Ink: collects what is written to it. */
class FakeStdout extends EventEmitter {
  frames: string[] = [];
  constructor(
    public columns: number,
    public rows: number,
  ) {
    super();
  }
  write = (frame: string): boolean => {
    this.frames.push(frame);
    return true;
  };
  lastFrame = (): string | undefined => this.frames[this.frames.length - 1];
  resize(columns: number, rows: number): void {
    this.columns = columns;
    this.rows = rows;
    this.emit("resize");
  }
}

class FakeStdin extends EventEmitter {
  isTTY = true;
  private data: string | null = null;
  write = (data: string): void => {
    this.data = data;
    this.emit("readable");
    this.emit("data", data);
  };
  read = (): string | null => {
    const { data } = this;
    this.data = null;
    return data;
  };
  setEncoding(): void {}
  setRawMode(): void {}
  resume(): void {}
  pause(): void {}
  ref(): void {}
  unref(): void {}
}

export interface Session {
  controller: Controller;
  interaction: Interaction;
  /** Everything on screen: the printed transcript and the live area. */
  screen(): string;
  /** The live area only (what is redrawn in place). */
  live(): string;
  /** Types text or a key sequence. */
  send(data: string): Promise<void>;
  /** Types a line and presses Enter. */
  submit(text: string): Promise<void>;
  waitFor(needle: string | RegExp | (() => boolean), timeoutMs?: number): Promise<void>;
  settle(ms?: number): Promise<void>;
  exited(): boolean;
  resize?: ((columns: number, rows: number) => void) | undefined;
  close(): Promise<void>;
}

export interface SessionOptions {
  /** A terminal of this size; without it the ink-testing-library terminal (100 columns) is used. */
  columns?: number;
  rows?: number;
  start?: StartOptions;
  history?: HistoryStore;
  delay?: number;
  cwd?: string;
  /** What the client reads the terminal's abilities from; a UTF-8 colour terminal by default. */
  env?: Record<string, string | undefined>;
  /** Where pictures come from (the clipboard, dragged files); none by default. */
  pictures?: PictureReader;
}

/** Fixed, so the tests do not depend on the locale of whoever runs them. */
const TERMINAL_ENV = { LANG: "en_US.UTF-8", TERM: "xterm-256color" };

const sleep = (ms: number): Promise<void> => new Promise((resolve) => setTimeout(resolve, ms));
const open: Session[] = [];

export async function startSession(options: SessionOptions = {}): Promise<Session> {
  const [clientSide, engineSide] = memoryStreamPair();
  const controller = new Controller({
    cwd: options.cwd ?? "/home/dev/project",
    clientVersion: "0.1.0",
  });
  void serveMock(engineSide, {
    delay: options.delay ?? 1,
    onCrash: () => {
      controller.engineExited(
        3,
        null,
        "Traceback (most recent call last):\nRuntimeError: mock engine crashed on purpose",
      );
    },
  });
  const connection = new EngineConnection(clientSide, controller.handlers);
  controller.attach(connection);
  let exited = false;
  const interaction = new Interaction(controller, {
    history: options.history ?? memoryHistory(),
    onExit: () => {
      exited = true;
    },
    fileDebounceMs: 5,
    pictures: options.pictures,
  });
  const tree = createElement(App, {
    controller,
    interaction,
    home: "/home/dev",
    rows: options.rows ?? 50,
    env: options.env ?? TERMINAL_ENV,
  });

  let lastFrame: () => string | undefined;
  let stdin: { write(data: string): void };
  let unmount: () => void;
  let resize: Session["resize"];
  if (options.columns !== undefined) {
    const stdout = new FakeStdout(options.columns, options.rows ?? 50);
    const input = new FakeStdin();
    const instance = inkRender(tree, {
      stdout: stdout as unknown as NodeJS.WriteStream,
      stdin: input as unknown as NodeJS.ReadStream,
      stderr: new FakeStdout(options.columns, 50) as unknown as NodeJS.WriteStream,
      debug: true,
      exitOnCtrlC: false,
      patchConsole: false,
    });
    lastFrame = stdout.lastFrame;
    stdin = input;
    unmount = () => {
      instance.unmount();
      instance.cleanup();
    };
    resize = (columns, rows) => {
      stdout.resize(columns, rows);
    };
  } else {
    const instance = libraryRender(tree);
    // The library's terminal has columns but no rows; without them Ink asks
    // the operating system for the size on every frame, which is slow.
    Object.defineProperty(instance.stdout, "rows", {
      value: options.rows ?? 50,
      configurable: true,
    });
    lastFrame = instance.lastFrame;
    stdin = instance.stdin;
    unmount = () => {
      instance.unmount();
      instance.cleanup();
    };
  }

  const screen = (): string => {
    const frame = stripAnsi(lastFrame() ?? "");
    // After a redraw the terminal was cleared: only what follows counts.
    const cleared = (lastFrame() ?? "").lastIndexOf("\u001b[2J");
    return cleared === -1 ? frame : stripAnsi((lastFrame() ?? "").slice(cleared));
  };
  const live = (): string => {
    const text = screen();
    // The live area ends with the composer or a dialog: take from the last box top.
    const index = Math.max(text.lastIndexOf("\n╭"), 0);
    return text.slice(index);
  };

  const session: Session = {
    controller,
    interaction,
    screen,
    live,
    async send(data: string) {
      stdin.write(data);
      // Ink holds a lone escape for 20 ms to tell it from a key sequence.
      await sleep(data === KEY.escape ? 45 : 8);
    },
    async submit(text: string) {
      await session.send(text);
      await session.send(KEY.enter);
    },
    async waitFor(needle, timeoutMs = 4000) {
      const matches = (): boolean =>
        typeof needle === "function"
          ? needle()
          : typeof needle === "string"
            ? screen().includes(needle)
            : needle.test(screen());
      const deadline = Date.now() + timeoutMs;
      while (!matches()) {
        if (Date.now() > deadline) {
          throw new Error(
            `timed out waiting for ${String(needle)}\n--- screen ---\n${screen()}\n--------------`,
          );
        }
        await sleep(5);
      }
      await sleep(5);
    },
    settle: (ms = 30) => sleep(ms),
    exited: () => exited,
    resize,
    async close() {
      unmount();
      await controller.shutdown();
      connection.close();
    },
  };
  open.push(session);
  await controller.start(options.start ?? {});
  await session.waitFor(
    () => controller.getState().phase !== "starting" && screen().includes("Locus Code"),
  );
  return session;
}

export async function closeSessions(): Promise<void> {
  for (const session of open.splice(0)) await session.close();
}

/** Width in terminal cells of every line of a frame. */
export function widestLine(
  text: string,
  width: (line: string) => number,
): { width: number; line: string } {
  let best = { width: 0, line: "" };
  for (const line of text.split("\n")) {
    const cells = width(line);
    if (cells > best.width) best = { width: cells, line };
  }
  return best;
}
