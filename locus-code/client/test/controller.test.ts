// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

import { describe, expect, it, vi } from "vitest";
import type { EngineConnection } from "../src/acp/connection";
import { Controller } from "../src/app/controller";
import type { ErrorItem, Item } from "../src/state/types";

interface Fake {
  controller: Controller;
  calls: string[];
  errors(): string[];
  types(): string[];
}

/**
 * A controller on a scripted engine: `listed` are the sessions it offers to
 * resume, `broken` the ones it then refuses to load.
 */
function fake(listed: string[], broken: Record<string, string> = {}): Fake {
  const calls: string[] = [];
  let opened = 0;
  const session = (sessionId: string) => ({
    sessionId,
    modes: null,
    configOptions: null,
    meta: {},
  });
  const connection = {
    closed: new Promise<void>(() => {}),
    isClosed: false,
    close: () => {},
    initialize: async () => ({ name: "fake", version: "1", engine: "", sdk: "" }),
    newSession: async () => {
      calls.push("new");
      return session(`new-${(opened += 1)}`);
    },
    loadSession: async (sessionId: string) => {
      calls.push(`load ${sessionId}`);
      if (sessionId in broken) throw new Error(broken[sessionId]);
      if (!listed.includes(sessionId) && !sessionId.startsWith("new-"))
        throw new Error(
          `[Errno 2] No such file or directory: '/home/dev/.locus/sessions/${sessionId}.json'`,
        );
      return session(sessionId);
    },
    listSessions: async () =>
      listed.map((sessionId) => ({
        sessionId,
        cwd: "/work",
        title: sessionId,
        updatedAt: null,
        model: null,
        turns: 1,
      })),
    closeSession: async (sessionId: string) => {
      calls.push(`close ${sessionId}`);
    },
    cancel: async () => {},
  };
  const controller = new Controller({
    cwd: "/work",
    clientVersion: "0.1.0",
    schedule: (flush) => {
      flush();
    },
  });
  controller.attach(connection as unknown as EngineConnection);
  const items = (): Item[] => controller.getState().items;
  return {
    controller,
    calls,
    errors: () =>
      items()
        .filter((item): item is ErrorItem => item.type === "error")
        .map((item) => item.message),
    types: () => items().map((item) => item.type),
  };
}

describe("/resume <id> inside a session", () => {
  it("leaves the session, the transcript and the screen alone when the id names no session", async () => {
    const f = fake(["alpha-1", "beta-2"]);
    await f.controller.start({});
    f.controller.dispatch({
      type: "add_notice",
      severity: "info",
      title: "something said earlier",
    });
    const before = f.controller.getState();
    f.calls.length = 0;

    f.controller.submit("/resume no-such-session");
    await vi.waitFor(() => {
      expect(f.errors()).toEqual(["No session no-such-session in this directory"]);
    });
    const after = f.controller.getState();
    expect(after.session.id).toBe("new-1");
    expect(after.epoch).toBe(before.epoch);
    expect(f.types()).toEqual(["banner", "notice", "error"]);
    // The engine was asked nothing but its list.
    expect(f.calls).toEqual([]);
  });

  it("does not interrupt a running turn or drop what is queued for an id that names no session", async () => {
    const f = fake(["alpha-1"]);
    await f.controller.start({});
    f.controller.dispatch({ type: "prompt_started", text: "work", now: 1 });
    f.controller.dispatch({ type: "queue_push", text: "next", shell: false });
    f.controller.submit("/resume nope");
    await vi.waitFor(() => {
      expect(f.errors()).toHaveLength(1);
    });
    expect(f.controller.getState().turn.running).toBe(true);
    expect(f.controller.getState().queue.map((entry) => entry.text)).toEqual(["next"]);
  });

  it("opens the session an id or its only prefix names", async () => {
    const f = fake(["alpha-1", "beta-2"]);
    await f.controller.start({});
    f.calls.length = 0;
    f.controller.submit("/resume bet");
    await vi.waitFor(() => {
      expect(f.controller.getState().session.id).toBe("beta-2");
    });
    expect(f.calls).toEqual(["close new-1", "load beta-2"]);
    expect(f.errors()).toEqual([]);
  });

  it("refuses a prefix that names two sessions", async () => {
    const f = fake(["alpha-1", "alpha-2"]);
    await f.controller.start({});
    f.calls.length = 0;
    f.controller.submit("/resume alpha");
    await vi.waitFor(() => {
      expect(f.errors()).toEqual(["No session alpha in this directory"]);
    });
    expect(f.calls).toEqual([]);
  });

  it("says so when the session is the open one", async () => {
    const f = fake(["alpha-1"]);
    await f.controller.start({ resume: "alpha-1" });
    f.calls.length = 0;
    f.controller.submit("/resume alpha-1");
    await vi.waitFor(() => {
      expect(f.types()).toContain("notice");
    });
    expect(f.calls).toEqual([]);
    expect(f.controller.getState().session.id).toBe("alpha-1");
  });

  it("goes back to the session that was open when a listed session does not load", async () => {
    const f = fake(["alpha-1", "beta-2"], { "beta-2": "the session file is damaged" });
    await f.controller.start({ resume: "alpha-1" });
    f.calls.length = 0;
    f.controller.submit("/resume beta-2");
    await vi.waitFor(() => {
      expect(f.errors()).toEqual(["Could not load session beta-2: the session file is damaged"]);
    });
    expect(f.calls).toEqual(["close alpha-1", "load beta-2", "load alpha-1"]);
    expect(f.controller.getState().session.id).toBe("alpha-1");
    // The error is the last thing on the restored transcript.
    expect(f.types().slice(-2)).toEqual(["rule", "error"]);
  });
});

describe("/resume <id> on an engine that cannot list its sessions", () => {
  it("tries the load and comes back to the open session when it fails", async () => {
    const f = fake(["alpha-1"]);
    await f.controller.start({ resume: "alpha-1" });
    vi.spyOn(
      f.controller as unknown as { listSessions(): Promise<unknown[]> },
      "listSessions",
    ).mockRejectedValue(new Error("Method not found"));
    f.calls.length = 0;
    f.controller.submit("/resume gone");
    await vi.waitFor(() => {
      expect(f.errors()).toHaveLength(1);
    });
    expect(f.errors()[0]).toContain("Could not load session gone:");
    expect(f.calls).toEqual(["close alpha-1", "load gone", "load alpha-1"]);
    expect(f.controller.getState().session.id).toBe("alpha-1");
  });
});

describe("--resume <id> at start", () => {
  it("reports an id that names no session in the client's words and starts a new one", async () => {
    const f = fake(["alpha-1"]);
    const id = "x".repeat(300);
    await f.controller.start({ resume: id });
    expect(f.controller.getState().session.id).toBe("new-1");
    expect(f.errors()).toEqual([`No session ${"x".repeat(40)}… in this directory`]);
    // Nothing of the engine's file-system error reaches the screen.
    expect(f.errors().join("")).not.toContain("/");
  });

  it("still tries an id the list does not show, and passes on why a listed one failed", async () => {
    const unlisted = fake([]);
    vi.spyOn(
      unlisted.controller as unknown as { listSessions(): Promise<unknown[]> },
      "listSessions",
    ).mockRejectedValue(new Error("no list"));
    await unlisted.controller.start({ resume: "new-7" });
    expect(unlisted.calls).toEqual(["load new-7"]);
    expect(unlisted.controller.getState().session.id).toBe("new-7");

    const damaged = fake(["alpha-1"], { "alpha-1": "the session file is damaged" });
    await damaged.controller.start({ resume: "alpha-1" });
    expect(damaged.errors()).toEqual([
      "Could not load session alpha-1: the session file is damaged",
    ]);
    expect(damaged.controller.getState().session.id).toBe("new-1");
  });
});

describe("the sessions the banner lists", () => {
  const list = (f: Fake) =>
    vi.spyOn(f.controller as unknown as { listSessions(): Promise<unknown[]> }, "listSessions");

  it("are asked for before the session opens, so the new one is not among them", async () => {
    const f = fake(["alpha-1", "beta-2"]);
    await f.controller.start({});

    const state = f.controller.getState();
    expect(state.session.id).toBe("new-1");
    expect(state.recent.map((session) => session.id)).toEqual(["alpha-1", "beta-2"]);
    expect(state.recent.map((session) => session.title)).toEqual(["alpha-1", "beta-2"]);
  });

  it("keep one more than the banner shows, and none that was never used", async () => {
    const f = fake(["a-1", "b-2", "c-3", "d-4", "e-5", "f-6"]);
    const summary = (sessionId: string, turns: number, title = sessionId) => ({
      sessionId,
      cwd: "/work",
      title,
      updatedAt: null,
      model: null,
      turns,
    });
    list(f).mockResolvedValue([
      summary("a-1", 0),
      summary("b-2", 2, ""),
      ...["c-3", "d-4", "e-5", "f-6", "g-7"].map((id) => summary(id, 1)),
    ]);
    await f.controller.start({});

    const ids = f.controller.getState().recent.map((session) => session.id);
    expect(ids).toEqual(["c-3", "d-4", "e-5", "f-6"]);
  });

  it("are not waited for long: a list that never comes does not hold the start", async () => {
    vi.useFakeTimers();
    try {
      const f = fake(["alpha-1"]);
      list(f).mockImplementation(() => new Promise(() => {}));
      const started = f.controller.start({});
      await vi.advanceTimersByTimeAsync(400);
      await started;

      expect(f.controller.getState().session.id).toBe("new-1");
      expect(f.controller.getState().recent).toEqual([]);
    } finally {
      vi.useRealTimers();
    }
  });

  it("are left out when the engine cannot list them", async () => {
    const f = fake(["alpha-1"]);
    list(f).mockRejectedValue(new Error("Method not found"));
    await f.controller.start({});

    expect(f.controller.getState().session.id).toBe("new-1");
    expect(f.controller.getState().recent).toEqual([]);
    expect(f.errors()).toEqual([]);
  });
});

describe("--notice at start", () => {
  it("shows the line once the session is open, and nothing without it", async () => {
    const plain = fake(["alpha-1"]);
    await plain.controller.start({});
    expect(plain.types()).toEqual(["banner"]);

    const told = fake(["alpha-1"]);
    await told.controller.start({ notice: "Locus Code 0.2.0 is available. Run: locus upgrade" });
    expect(told.types()).toEqual(["banner", "notice"]);
    expect(JSON.stringify(told.controller.getState())).toContain(
      "Locus Code 0.2.0 is available. Run: locus upgrade",
    );
  });
});
