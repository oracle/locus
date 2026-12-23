// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

import { existsSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { KILL_GRACE_MS, spawnEngine, type EngineProcess } from "../src/engine";

/**
 * A stand-in for the engine: it says when it is up, and when its input ends
 * it takes a moment to close, leaves a file to show that it did, and exits.
 */
const CLOSES_ON_END_OF_INPUT = `
  const { writeFileSync } = require("node:fs");
  process.stdin.resume();
  process.stdin.on("end", () => {
    setTimeout(() => {
      writeFileSync(process.argv[1], "closed");
      process.exit(0);
    }, 300);
  });
  process.stderr.write("up\\n");
`;

/** One that never leaves by itself: it does not even look at its input. */
const NEVER_LEAVES = `
  setInterval(() => {}, 1000);
  process.stderr.write("up\\n");
`;

describe("stopping the engine", () => {
  let dir: string;
  let closed: string;
  let engine: EngineProcess | undefined;

  beforeEach(() => {
    dir = mkdtempSync(join(tmpdir(), "locus-engine-"));
    closed = join(dir, "closed");
  });
  afterEach(() => {
    engine?.killNow();
    rmSync(dir, { recursive: true, force: true });
  });

  /** Starts the stand-in as the client would on `platform`, and waits until it is up. */
  async function started(script: string, platform: NodeJS.Platform): Promise<EngineProcess> {
    let up = (): void => {};
    const ready = new Promise<void>((resolve) => {
      up = resolve;
    });
    const said = (): void => {
      up();
    };
    engine = spawnEngine([process.execPath, "-e", script, closed], dir, said, platform);
    await ready;
    return engine;
  }

  it("lets the engine close by itself on Windows, where a kill is immediate", async () => {
    const running = await started(CLOSES_ON_END_OF_INPUT, "win32");
    await running.stop();
    const exit = await running.exited;
    // It left by itself, after closing what it had open: nothing killed it.
    expect(exit).toEqual({ code: 0, signal: null, spawnError: null });
    expect(existsSync(closed)).toBe(true);
  });

  it("kills an engine on Windows that has not left after the grace period", async () => {
    const running = await started(NEVER_LEAVES, "win32");
    const began = Date.now();
    await running.stop();
    const exit = await running.exited;
    expect(exit.signal).toBe("SIGKILL");
    expect(Date.now() - began).toBeGreaterThanOrEqual(KILL_GRACE_MS - 100);
  });

  it("asks the engine to stop at once everywhere else", async () => {
    const running = await started(CLOSES_ON_END_OF_INPUT, "linux");
    const began = Date.now();
    await running.stop();
    const exit = await running.exited;
    expect(exit.signal).toBe("SIGTERM");
    expect(Date.now() - began).toBeLessThan(KILL_GRACE_MS);
    expect(existsSync(closed)).toBe(false);
  });
});
