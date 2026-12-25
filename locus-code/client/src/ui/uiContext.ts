// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * What every part of the interface works on: the interface's own state and
 * who listens to it, the controller, and the terminal it may write to.
 */
import type { Controller } from "../app/controller";
import { EMPTY_EDITOR } from "../input/buffer";
import { type HistoryStore, NO_HISTORY } from "../input/history";
import type { PictureReader } from "../input/pictures";
import type { AppState } from "../state/types";
import { PLACEHOLDERS, type UiState } from "./state";

export interface InteractionOptions {
  history: HistoryStore;
  now?: () => number;
  /** Width of the composer's text area, for vertical movement. */
  textWidth?: () => number;
  /** Writes raw bytes to the terminal (clipboard, clear screen). */
  write?: (data: string) => void;
  onExit?: () => void;
  /** Ctrl+Z: hand the terminal back to the shell and stop. */
  onSuspend?: () => void;
  setTimeout?: (fn: () => void, ms: number) => unknown;
  /** Debounce of `@` completion requests, in milliseconds. */
  fileDebounceMs?: number;
  /** Reads pictures from the clipboard and from dragged files; without it none can be attached. */
  pictures?: PictureReader | undefined;
}

/** How long a hint stays in the status row. */
export const HINT_MS = 2000;

export class UiContext {
  private current: UiState;
  private readonly listeners = new Set<() => void>();
  readonly now: () => number;
  readonly later: (fn: () => void, ms: number) => unknown;
  /** When a key last added to what is being typed; -Infinity when nothing is. */
  typedAt = Number.NEGATIVE_INFINITY;
  private writer: ((data: string) => void) | null = null;

  constructor(
    readonly controller: Controller,
    readonly options: InteractionOptions,
  ) {
    this.now = options.now ?? Date.now;
    this.later = options.setTimeout ?? ((fn, ms) => setTimeout(fn, ms));
    this.current = {
      agents: null,
      editor: EMPTY_EDITOR,
      shellMode: false,
      history: NO_HISTORY,
      menu: null,
      picker: null,
      permission: null,
      question: null,
      hint: null,
      redraw: 0,
      placeholder: 0,
      exampleSeed: Math.floor(this.now() / 1000) % PLACEHOLDERS.length,
      closed: false,
    };
  }

  get state(): UiState {
    return this.current;
  }

  getState = (): UiState => this.current;

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  set(patch: Partial<UiState>): void {
    this.current = { ...this.current, ...patch };
    for (const listener of [...this.listeners]) listener();
  }

  app(): AppState {
    return this.controller.getState();
  }

  /** The screen writer of the mounted view; it keeps the live area intact. */
  setWriter(writer: ((data: string) => void) | null): void {
    this.writer = writer;
  }

  write(data: string): boolean {
    const writer = this.writer ?? this.options.write;
    if (!writer) return false;
    writer(data);
    return true;
  }

  hint(text: string): void {
    const until = this.now() + HINT_MS;
    this.set({ hint: { text, until } });
    this.later(() => {
      if (this.current.hint && this.current.hint.until <= this.now()) this.set({ hint: null });
    }, HINT_MS + 20);
  }
}
