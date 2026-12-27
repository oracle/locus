// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * The client side of the ACP connection to the engine, on top of the SDK's
 * client app: typed helpers for the standard methods the contract uses and
 * for the `_locus/*` extensions. The client advertises no file-system and no
 * terminal capability; any request it does not know is answered `-32601`.
 */
import {
  client,
  methods,
  RequestError,
  type ClientConnection,
  type ContentBlock,
  type Stream,
} from "@agentclientprotocol/sdk";
import { tapStream, type Trace } from "./stream";
import {
  arr,
  isRecord,
  locusMeta,
  METHOD_NOT_FOUND,
  num,
  str,
  type AskUserResult,
  type AuditResult,
  type CompactResult,
  type Json,
  type SessionSummary,
  type ShellResult,
} from "./types";

export interface PermissionReply {
  outcome: { outcome: "cancelled" } | { outcome: "selected"; optionId: string };
  _meta?: { locus: { feedback: string } };
}

export interface ConnectionHandlers {
  onSessionUpdate(sessionId: string, update: unknown): void;
  /** Called with the raw params of `session/request_permission`. */
  onPermissionRequest(params: Json): Promise<PermissionReply>;
  /** Called with the raw params of `_locus/ask_user`. */
  onAskUser(params: Json): Promise<AskUserResult>;
  /** Called with the raw params of `_locus/wake`: the engine asks for a turn. */
  onWake?(params: Json): void;
  /** Called with the raw params of `_locus/moved`: the session works in another folder. */
  onMoved?(params: Json): void;
  /** Called with the raw params of `_locus/suggestion`: a guess at the next message. */
  onSuggestion?(params: Json): void;
  /**
   * Called with the raw params of `_locus/turn_ended`: a turn this client took
   * up while it ran (the client that started it had gone) has ended.
   */
  onTurnEnded?(params: Json): void;
  /**
   * Called with the raw params of `_locus/typed`: the agent takes what the
   * person typed while it worked. Returns the messages, oldest first.
   */
  onTyped?(params: Json): string[];
}

export interface SessionOpened {
  sessionId: string;
  modes: unknown;
  configOptions: unknown;
  /** `_meta.locus` of the response: the status object. */
  meta: Json;
}

export interface SessionOverrides {
  model?: string | null;
  mode?: string | null;
}

export interface PromptOutcome {
  stopReason: string;
  /** `_meta.locus.error`: the turn failed with this message. */
  error: string | null;
}

export interface AgentInfo {
  name: string;
  version: string;
  engine: string;
  sdk: string;
  loadSession: boolean;
  listSessions: boolean;
  image: boolean;
}

/** A JSON-RPC error from the engine, or a closed connection. */
export class EngineError extends Error {
  constructor(
    message: string,
    readonly code: number | null,
  ) {
    super(message);
  }
}

function toEngineError(error: unknown): EngineError {
  if (error instanceof EngineError) return error;
  if (error instanceof RequestError) {
    const data = error.data;
    const detail =
      typeof data === "string"
        ? data
        : isRecord(data)
          ? (str(data["details"]) ?? str(data["message"]))
          : undefined;
    // "Internal error" and "Invalid params" are the protocol's labels, not
    // information: the detail says it alone.
    const generic = /^(internal error|invalid params)$/i.test(error.message.trim());
    const text =
      detail && generic
        ? detail
        : detail && !error.message.includes(detail)
          ? `${error.message}: ${detail}`
          : error.message;
    return new EngineError(text, error.code);
  }
  if (error instanceof Error) return new EngineError(error.message, null);
  return new EngineError(String(error), null);
}

function overridesMeta(overrides: SessionOverrides | undefined): Json | undefined {
  const locus: Json = {};
  if (overrides?.model) locus["model"] = overrides.model;
  if (overrides?.mode) locus["mode"] = overrides.mode;
  return Object.keys(locus).length > 0 ? { locus } : undefined;
}

export class EngineConnection {
  private readonly connection: ClientConnection;

  constructor(stream: Stream, handlers: ConnectionHandlers, trace?: Trace) {
    const app = client({ name: "locus-code-cli" })
      .onRequest("*", async ({ method, params }) => {
        const payload = isRecord(params) ? params : {};
        if (method === methods.client.session.requestPermission)
          return handlers.onPermissionRequest(payload);
        if (method === "_locus/ask_user") return handlers.onAskUser(payload);
        if (method === "_locus/typed") return { messages: handlers.onTyped?.(payload) ?? [] };
        throw RequestError.methodNotFound(method);
      })
      // Unknown notifications are skipped without an error.
      .onNotification("*", ({ method, params }) => {
        if (method === "_locus/wake" && isRecord(params)) handlers.onWake?.(params);
        if (method === "_locus/moved" && isRecord(params)) handlers.onMoved?.(params);
        if (method === "_locus/suggestion" && isRecord(params)) handlers.onSuggestion?.(params);
        if (method === "_locus/turn_ended" && isRecord(params)) handlers.onTurnEnded?.(params);
      });
    const tapped = tapStream(stream, {
      trace,
      onSessionUpdate: (params) => {
        if (!isRecord(params)) return;
        const sessionId = str(params["sessionId"]);
        if (sessionId !== undefined) handlers.onSessionUpdate(sessionId, params["update"]);
      },
    });
    this.connection = app.connect(tapped);
  }

  /** Resolves when the connection has closed, for any reason. */
  get closed(): Promise<void> {
    return this.connection.closed;
  }

  get isClosed(): boolean {
    return this.connection.signal.aborted;
  }

  close(): void {
    this.connection.close();
  }

  private async request<T>(method: string, params: Json): Promise<T> {
    try {
      return await this.connection.agent.request<T, Json>(method, params);
    } catch (error) {
      throw toEngineError(error);
    }
  }

  /** An extension request; `undefined` when the engine does not implement it. */
  private async extension<T>(method: string, params: Json): Promise<T | undefined> {
    try {
      return await this.request<T>(method, params);
    } catch (error) {
      if (error instanceof EngineError && error.code === METHOD_NOT_FOUND) return undefined;
      throw error;
    }
  }

  async initialize(clientVersion: string): Promise<AgentInfo> {
    const response = await this.request<Json>(methods.agent.initialize, {
      protocolVersion: 1,
      clientCapabilities: {
        fs: { readTextFile: false, writeTextFile: false },
        terminal: false,
        _meta: { locus: { askUser: true, secretInput: true, wake: true } },
      },
      clientInfo: { name: "locus-code-cli", title: "Locus Code", version: clientVersion },
    });
    const info = isRecord(response["agentInfo"]) ? response["agentInfo"] : {};
    const capabilities = isRecord(response["agentCapabilities"])
      ? response["agentCapabilities"]
      : {};
    const prompt = isRecord(capabilities["promptCapabilities"])
      ? capabilities["promptCapabilities"]
      : {};
    const sessions = isRecord(capabilities["sessionCapabilities"])
      ? capabilities["sessionCapabilities"]
      : {};
    const meta = locusMeta(capabilities);
    return {
      name: str(info["name"]) ?? "",
      version: str(info["version"]) ?? "",
      engine: str(meta["engine"]) ?? "",
      sdk: str(meta["sdk"]) ?? "",
      loadSession: capabilities["loadSession"] === true,
      listSessions: sessions["list"] !== undefined && sessions["list"] !== null,
      image: prompt["image"] === true,
    };
  }

  private opened(sessionId: string, response: unknown): SessionOpened {
    const result = isRecord(response) ? response : {};
    return {
      sessionId: str(result["sessionId"]) ?? sessionId,
      modes: result["modes"],
      configOptions: result["configOptions"],
      meta: locusMeta(result),
    };
  }

  async newSession(cwd: string, overrides?: SessionOverrides): Promise<SessionOpened> {
    const meta = overridesMeta(overrides);
    const response = await this.request<Json>(methods.agent.session.new, {
      cwd,
      mcpServers: [],
      ...(meta ? { _meta: meta } : {}),
    });
    const sessionId = str(response["sessionId"]);
    if (!sessionId) throw new EngineError("The engine opened a session without an id", null);
    return this.opened(sessionId, response);
  }

  /** Loads a session; the engine replays its conversation before answering. */
  async loadSession(
    sessionId: string,
    cwd: string,
    overrides?: SessionOverrides,
  ): Promise<SessionOpened> {
    const meta = overridesMeta(overrides);
    const response = await this.request<Json>(methods.agent.session.load, {
      sessionId,
      cwd,
      mcpServers: [],
      ...(meta ? { _meta: meta } : {}),
    });
    return this.opened(sessionId, response);
  }

  async resumeSession(
    sessionId: string,
    cwd: string,
    overrides?: SessionOverrides,
  ): Promise<SessionOpened> {
    const meta = overridesMeta(overrides);
    const response = await this.request<Json>(methods.agent.session.resume, {
      sessionId,
      cwd,
      ...(meta ? { _meta: meta } : {}),
    });
    return this.opened(sessionId, response);
  }

  async listSessions(cwd: string): Promise<SessionSummary[]> {
    const response = await this.request<Json>(methods.agent.session.list, { cwd });
    const sessions: SessionSummary[] = [];
    for (const entry of arr(response["sessions"])) {
      if (!isRecord(entry)) continue;
      const sessionId = str(entry["sessionId"]);
      if (!sessionId) continue;
      const meta = locusMeta(entry);
      sessions.push({
        sessionId,
        cwd: str(entry["cwd"]) ?? cwd,
        title: str(entry["title"]) ?? "",
        updatedAt: str(entry["updatedAt"]) ?? null,
        model: str(meta["model"]) ?? null,
        turns: num(meta["turns"]) ?? null,
      });
    }
    return sessions;
  }

  /**
   * Closes the session. Returns what the engine has to say as it ends
   * (`_meta.locus.farewell`): lines for the terminal, such as a worktree
   * that is kept.
   */
  async closeSession(sessionId: string): Promise<string[]> {
    const response = await this.request<Json>(methods.agent.session.close, { sessionId });
    const meta =
      isRecord(response) && isRecord(response["_meta"]) ? response["_meta"]["locus"] : undefined;
    const lines = isRecord(meta) ? meta["farewell"] : undefined;
    return Array.isArray(lines)
      ? lines.filter((line): line is string => typeof line === "string")
      : [];
  }

  async setMode(sessionId: string, modeId: string): Promise<void> {
    await this.request<Json>(methods.agent.session.setMode, { sessionId, modeId });
  }

  /** Returns the engine's new `configOptions`. */
  async setConfigOption(sessionId: string, configId: string, value: string): Promise<unknown> {
    const response = await this.request<Json>(methods.agent.session.setConfigOption, {
      sessionId,
      configId,
      value,
    });
    return isRecord(response) ? response["configOptions"] : undefined;
  }

  /**
   * Runs a turn. With `wake`, the turn is one the engine asked for with
   * `_locus/wake`: the engine supplies what it runs, and `prompt` is empty.
   */
  async prompt(sessionId: string, prompt: ContentBlock[], wake?: string): Promise<PromptOutcome> {
    const response = await this.request<Json>(methods.agent.session.prompt, {
      sessionId,
      prompt,
      ...(wake ? { _meta: { locus: { wake } } } : {}),
    });
    const result = isRecord(response) ? response : {};
    return {
      stopReason: str(result["stopReason"]) ?? "end_turn",
      error: str(locusMeta(result)["error"]) ?? null,
    };
  }

  /** Asks the engine to stop the running turn. A notification: no answer. */
  async cancel(sessionId: string): Promise<void> {
    try {
      await this.connection.agent.notify(methods.agent.session.cancel, { sessionId });
    } catch {
      // The connection is gone; there is nothing left to cancel.
    }
  }

  /**
   * Says how many messages the person typed while the agent works. The engine
   * asks for them (`_locus/typed`) at its next step. A notification: no answer.
   */
  async waiting(sessionId: string, count: number): Promise<void> {
    try {
      await this.connection.agent.notify("_locus/waiting", { sessionId, count });
    } catch {
      // The connection is gone: the messages stay queued.
    }
  }

  status(sessionId: string): Promise<Json | undefined> {
    return this.extension<Json>("_locus/status", { sessionId });
  }

  async files(sessionId: string, query: string, limit: number): Promise<string[] | undefined> {
    const response = await this.extension<Json>("_locus/files", { sessionId, query, limit });
    if (response === undefined) return undefined;
    return arr(response["files"]).filter((file): file is string => typeof file === "string");
  }

  async shell(sessionId: string, command: string): Promise<ShellResult | undefined> {
    const response = await this.extension<Json>("_locus/shell", { sessionId, command });
    if (response === undefined) return undefined;
    return {
      exitCode: num(response["exitCode"]) ?? null,
      output: str(response["output"]) ?? "",
      timedOut: response["timedOut"] === true,
    };
  }

  async compact(sessionId: string, instructions?: string): Promise<CompactResult | undefined> {
    const response = await this.extension<Json>("_locus/compact", {
      sessionId,
      ...(instructions ? { instructions } : {}),
    });
    if (response === undefined) return undefined;
    const reason = response["reason"];
    return {
      before: num(response["before"]) ?? null,
      after: num(response["after"]) ?? null,
      compacted: response["compacted"] !== false,
      ...(typeof reason === "string" && reason ? { reason } : {}),
    };
  }

  async audit(sessionId: string): Promise<AuditResult | undefined> {
    const response = await this.extension<Json>("_locus/audit", { sessionId });
    if (response === undefined) return undefined;
    // `records` is the list of decisions; an engine may also send just a count.
    const records = response["records"];
    const signedBy = str(response["signedBy"]);
    const signed = num(response["signed"]);
    return {
      records: Array.isArray(records) ? records.length : (num(records) ?? null),
      verified: typeof response["verified"] === "boolean" ? response["verified"] : null,
      path: str(response["path"]) ?? null,
      ...(signedBy !== undefined ? { signedBy } : {}),
      ...(signed !== undefined ? { signed } : {}),
    };
  }
}
