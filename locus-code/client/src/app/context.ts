// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * What every part of the controller works on: the store, the connection to
 * the engine, and the session that is open.
 */
import type { EngineConnection } from "../acp/connection";
import type { Action } from "../state/actions";
import type { AppState } from "../state/types";
import { Store } from "./store";
import { NO_UI, type ControllerOptions, type UiHooks } from "./types";

export class Context {
  readonly store: Store;
  readonly now: () => number;
  connection: EngineConnection | null = null;
  ui: UiHooks = NO_UI;
  sessionId: string | null = null;
  /** The client is leaving: what the engine still answers is not shown. */
  closing = false;
  /** The files the engine has offered after `@`: a mention of one is sent as a link. */
  readonly knownFiles = new Set<string>();
  private counter = 0;

  constructor(readonly options: ControllerOptions) {
    this.store = new Store(
      { cwd: options.cwd, clientVersion: options.clientVersion },
      options.schedule,
    );
    this.now = options.now ?? Date.now;
  }

  get state(): AppState {
    return this.store.getState();
  }

  dispatch(action: Action): void {
    this.store.dispatch(action);
  }

  require(): EngineConnection {
    if (!this.connection) throw new Error("the controller has no engine connection");
    return this.connection;
  }

  /** An id no other request, question or command of this run has. */
  nextId(prefix: string): string {
    return `${prefix}${(this.counter += 1)}`;
  }

  /** Asks the engine what it knows of the session: model, context, cost. */
  async refreshStatus(): Promise<void> {
    if (!this.sessionId) return;
    try {
      const status = await this.require().status(this.sessionId);
      if (status) this.dispatch({ type: "status", status });
    } catch {
      // Show what is known locally.
    }
  }
}
