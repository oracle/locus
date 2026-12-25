// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * When the client gives up it prints why, and the last lines the engine wrote
 * to standard error, on the terminal the person returns to. That terminal
 * obeys escape sequences, so none is printed.
 */

import { describe, expect, it } from "vitest";
import { fatalReport } from "../src/client";

/** Escape and control characters; the lines are joined with newlines. */
// eslint-disable-next-line no-control-regex
const OBEYED = /[\u0000-\u0009\u000b-\u001f\u007f-\u009f]/;

describe("what the client prints when it gives up", () => {
  it("obeys nothing in the last lines of the engine", () => {
    const tail = [
      "Traceback (most recent call last):",
      "\u001b[2J\u001b[Hafter a clear",
      "\u001b]0;a window title\u0007ValueError: not ready\u0008\u0008",
      "\u009b31mred\u009b0m",
    ].join("\n");
    const lines = fatalReport("the engine stopped before it was ready (exit code 1)", tail, null);
    expect(lines.join("\n")).not.toMatch(OBEYED);
    expect(lines).toEqual([
      "locus: the engine stopped before it was ready (exit code 1)",
      "",
      "Engine output:",
      "  Traceback (most recent call last):",
      "  after a clear",
      "  ValueError: not ready",
      "  red",
    ]);
  });

  it("obeys nothing in the reason, which can quote the engine", () => {
    const lines = fatalReport(
      "could not open a session: \u001b]0;a window title\u0007no model\u001b[1m set",
      "",
      null,
    );
    expect(lines).toEqual(["locus: could not open a session: no model set"]);
  });

  it("reads the lines as a terminal shows them", () => {
    const lines = fatalReport("the engine stopped", "loading 10%\rloading 100%\n\tindented", null);
    expect(lines.slice(3)).toEqual(["  loading 100%", "      indented"]);
  });

  it("names the debug log, and has no heading over nothing", () => {
    expect(fatalReport("the engine stopped", "", "/home/dev/.locus/logs/client-1.log")).toEqual([
      "locus: the engine stopped",
      "",
      "Debug log: /home/dev/.locus/logs/client-1.log",
    ]);
    expect(fatalReport("the engine stopped", "\u001b[0m\u001b[?25h", null)).toEqual([
      "locus: the engine stopped",
    ]);
  });
});
