// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

import { describe, expect, it } from "vitest";
import { parseArgs, UsageError } from "../src/args";

describe("parseArgs", () => {
  it("has defaults", () => {
    expect(parseArgs([])).toEqual({
      prompt: "",
      engine: null,
      cwd: null,
      model: null,
      mode: null,
      resume: false,
      continueLast: false,
      atExit: null,
      notice: null,
      debug: false,
      version: false,
      help: false,
    });
  });

  it("reads options in both spellings", () => {
    const options = parseArgs([
      "--engine",
      "python -m e",
      "--cwd=/tmp/w",
      "--model",
      "oci:x",
      "--mode=plan",
      "--debug",
    ]);
    expect(options.engine).toBe("python -m e");
    expect(options.cwd).toBe("/tmp/w");
    expect(options.model).toBe("oci:x");
    expect(options.mode).toBe("plan");
    expect(options.debug).toBe(true);
  });

  it("takes the command line to run once the session has closed", () => {
    expect(parseArgs(["--engine", "e"]).atExit).toBeNull();
    expect(
      parseArgs(["--engine", "e", "--at-exit", "python -m locus_code worktree finish /w"]).atExit,
    ).toBe("python -m locus_code worktree finish /w");
    expect(() => parseArgs(["--engine", "e", "--at-exit"])).toThrow("--at-exit needs a value");
  });

  it("takes a line to show when the session opens", () => {
    expect(parseArgs(["--engine", "e"]).notice).toBeNull();
    expect(parseArgs(["--engine", "e", "--notice", "Locus Code 0.2.0 is available"]).notice).toBe(
      "Locus Code 0.2.0 is available",
    );
  });

  it("joins positional words into the first prompt", () => {
    expect(parseArgs(["fix", "the", "test", "--engine", "e"]).prompt).toBe("fix the test");
    expect(parseArgs(["--engine", "e", "--", "--not-an-option", "x"]).prompt).toBe(
      "--not-an-option x",
    );
  });

  it("takes the engine from the environment when the flag is absent", () => {
    expect(parseArgs([], { LOCUS_CODE_ENGINE: "node engine.js" }).engine).toBe("node engine.js");
    expect(parseArgs(["--engine", "flag"], { LOCUS_CODE_ENGINE: "env" }).engine).toBe("flag");
    expect(parseArgs([], { LOCUS_CODE_ENGINE: "  " }).engine).toBeNull();
  });

  it("treats --resume with and without an id", () => {
    expect(parseArgs(["--resume"]).resume).toBe(true);
    expect(parseArgs(["--resume", "abc123"]).resume).toBe("abc123");
    expect(parseArgs(["--resume=abc123"]).resume).toBe("abc123");
    expect(parseArgs(["--resume", "--debug"]).resume).toBe(true);
    expect(parseArgs(["-r"]).resume).toBe(true);
    expect(parseArgs(["--continue"]).continueLast).toBe(true);
    expect(parseArgs(["-c"]).continueLast).toBe(true);
  });

  it("reads --version and --help", () => {
    expect(parseArgs(["--version"]).version).toBe(true);
    expect(parseArgs(["-v"]).version).toBe(true);
    expect(parseArgs(["--help"]).help).toBe(true);
    expect(parseArgs(["-h"]).help).toBe(true);
  });

  it("rejects bad input", () => {
    expect(() => parseArgs(["--engine"])).toThrow(UsageError);
    expect(() => parseArgs(["--engine="])).toThrow(UsageError);
    expect(() => parseArgs(["--nope"])).toThrow(/unknown option/);
    expect(() => parseArgs(["--debug=1"])).toThrow(/does not take a value/);
    expect(() => parseArgs(["--resume", "--continue"])).toThrow(/cannot be combined/);
  });
});
