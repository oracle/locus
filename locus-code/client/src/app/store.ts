// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * The state store: every action goes through the reducer, and whoever
 * subscribed is told once per batch of changes.
 */
import type { Action } from "../state/actions";
import { initialState, reduce } from "../state/reducer";
import type { AppState } from "../state/types";

export class Store {
  private state: AppState;
  private readonly listeners = new Set<() => void>();
  private notifyScheduled = false;
  private readonly schedule: (flush: () => void) => void;

  constructor(
    init: { cwd: string; clientVersion: string },
    /** Schedules a notification; the default coalesces per event-loop turn. */
    schedule?: (flush: () => void) => void,
  ) {
    this.state = initialState(init);
    this.schedule = schedule ?? ((flush) => setImmediate(flush));
  }

  getState = (): AppState => this.state;

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  dispatch(action: Action): void {
    const next = reduce(this.state, action);
    if (next === this.state) return;
    this.state = next;
    if (this.notifyScheduled) return;
    this.notifyScheduled = true;
    this.schedule(() => {
      this.notifyScheduled = false;
      for (const listener of [...this.listeners]) listener();
    });
  }
}
