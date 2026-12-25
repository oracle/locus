// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

import { resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { describe, expect, it } from "vitest";
import type { EngineConnection, PromptOutcome } from "../src/acp/connection";
import { Controller } from "../src/app/controller";

type Json = Record<string, unknown>;
interface Block {
  type: string;
  text?: string;
  uri?: string;
}

interface Fake {
  controller: Controller;
  prompts: Block[][];
  moved(params: Json): void;
  farewell: string[];
}

/** A controller on a connection that answers every turn at once. */
async function fake(status: Json = {}): Promise<Fake> {
  const prompts: Block[][] = [];
  const farewell: string[] = [];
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
      meta: opened === 1 ? status : {},
    }),
    listSessions: async () => [],
    closeSession: async () => farewell,
    cancel: async () => {},
    files: async () => ["src/calc.py"],
    prompt: async (_sessionId: string, blocks: Block[]): Promise<PromptOutcome> => {
      prompts.push(blocks);
      return { stopReason: "end_turn", error: null };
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
  await controller.start({});
  return {
    controller,
    prompts,
    farewell,
    moved: (params) => controller.handlers.onMoved?.({ sessionId: "s1", ...params }),
  };
}

const settle = (): Promise<void> => new Promise((resolve) => setTimeout(resolve, 0));

describe("a session that moves to another folder", () => {
  it("is shown from the folder it works in", async () => {
    const f = await fake();
    expect(f.controller.getState().cwd).toBe("/work");

    f.moved({ cwd: "/work/.locus/worktrees/side" });
    expect(f.controller.getState().cwd).toBe("/work/.locus/worktrees/side");

    f.moved({ cwd: "/work" });
    expect(f.controller.getState().cwd).toBe("/work");
  });

  it("ignores a move of another session, and one that names no folder", async () => {
    const f = await fake();
    f.moved({ sessionId: "other", cwd: "/elsewhere" });
    f.moved({});
    expect(f.controller.getState().cwd).toBe("/work");
  });

  it("names a mentioned file in the folder it moved to", async () => {
    const f = await fake();
    f.moved({ cwd: "/work/.locus/worktrees/side" });
    await f.controller.requestFiles("calc");

    f.controller.submit("look at @src/calc.py");
    await settle();

    const link = f.prompts[0]!.find((block) => block.type === "resource_link");
    // On Windows the folder is on the drive the test runs on: file:///D:/work/...
    expect(link?.uri).toBe(pathToFileURL(resolve("/work/.locus/worktrees/side/src/calc.py")).href);
    expect(link?.uri).toMatch(
      /^file:\/\/\/(?:[A-Za-z]:\/)?work\/\.locus\/worktrees\/side\/src\/calc\.py$/,
    );
  });

  it("forgets the files of the folder it left", async () => {
    const f = await fake();
    await f.controller.requestFiles("calc");
    f.moved({ cwd: "/work/.locus/worktrees/side" });

    f.controller.submit("look at @src/calc.py");
    await settle();

    // Not offered since the move: the name is sent as the words it is.
    expect(f.prompts[0]!.filter((block) => block.type === "resource_link")).toEqual([]);
  });

  it("opens a resumed session in the worktree it was left in", async () => {
    const f = await fake({ cwd: "/work/.locus/worktrees/side" });
    expect(f.controller.getState().cwd).toBe("/work/.locus/worktrees/side");
  });

  it("starts the next session in the folder the client was started in", async () => {
    const f = await fake();
    f.moved({ cwd: "/work/.locus/worktrees/side" });
    f.farewell.push(
      "Worktree side is kept: /work/.locus/worktrees/side",
      "  branch worktree-side: 1 file not committed",
    );

    await f.controller.clearSession();

    const state = f.controller.getState();
    expect(state.cwd).toBe("/work");
    const said = state.items.find((item) => item.type === "notice");
    expect(said).toMatchObject({
      title: "Worktree side is kept: /work/.locus/worktrees/side",
      description: "branch worktree-side: 1 file not committed",
    });
  });

  it("hands what the engine says at the end to the terminal", async () => {
    const f = await fake();
    f.farewell.push("Worktree side removed: nothing was changed in it.");
    expect(await f.controller.shutdown()).toEqual([
      "Worktree side removed: nothing was changed in it.",
    ]);
    expect(await f.controller.shutdown()).toEqual([]);
  });
});
