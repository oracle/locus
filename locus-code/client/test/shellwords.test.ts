// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

import { describe, expect, it } from "vitest";
import { ShellWordsError, splitCommandLine } from "../src/input/shellwords";

describe("splitCommandLine", () => {
  it("splits on whitespace", () => {
    expect(splitCommandLine("python -m locus_code.engine")).toEqual([
      "python",
      "-m",
      "locus_code.engine",
    ]);
    expect(splitCommandLine("  a\t b \n c  ")).toEqual(["a", "b", "c"]);
    expect(splitCommandLine("")).toEqual([]);
    expect(splitCommandLine("   ")).toEqual([]);
  });

  it("keeps quoted words together", () => {
    expect(splitCommandLine(`node "my engine.js" --flag`)).toEqual([
      "node",
      "my engine.js",
      "--flag",
    ]);
    expect(splitCommandLine(`sh -c 'echo "hi there"'`)).toEqual(["sh", "-c", 'echo "hi there"']);
    expect(splitCommandLine(`a"b c"d`)).toEqual(["ab cd"]);
  });

  it("keeps empty quoted words", () => {
    expect(splitCommandLine(`run "" x`)).toEqual(["run", "", "x"]);
    expect(splitCommandLine(`run '' x`)).toEqual(["run", "", "x"]);
  });

  it("handles backslashes", () => {
    expect(splitCommandLine("my\\ engine --x")).toEqual(["my engine", "--x"]);
    expect(splitCommandLine(`"a \\"quoted\\" word"`)).toEqual(['a "quoted" word']);
    // Inside single quotes a backslash is literal.
    expect(splitCommandLine(`'a\\b'`)).toEqual(["a\\b"]);
    // Inside double quotes a backslash stays unless it escapes ", \\, $ or `.
    expect(splitCommandLine(`"C:\\dir\\file"`)).toEqual(["C:\\dir\\file"]);
  });

  it("does not expand variables, globs or tildes", () => {
    expect(splitCommandLine("$HOME/bin/x *.py ~/y")).toEqual(["$HOME/bin/x", "*.py", "~/y"]);
  });

  it("rejects an unterminated quote or a trailing backslash", () => {
    expect(() => splitCommandLine(`node "engine.js`)).toThrow(ShellWordsError);
    expect(() => splitCommandLine(`node 'engine.js`)).toThrow(ShellWordsError);
    expect(() => splitCommandLine("node engine.js\\")).toThrow(ShellWordsError);
  });
});
