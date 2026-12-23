// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { homedir, tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { debugLogPath, historyPath, productHome } from "../src/engine";
import {
  fileHistory,
  HISTORY_LIMIT,
  historyNext,
  historyPrevious,
  memoryHistory,
  NO_HISTORY,
} from "../src/input/history";

describe("history cursor", () => {
  const entries = ["first", "second", "third"];

  it("walks back from the newest entry and keeps the draft", () => {
    const one = historyPrevious(entries, NO_HISTORY, "draft")!;
    expect(one.text).toBe("third");
    const two = historyPrevious(entries, one.cursor, one.text)!;
    expect(two.text).toBe("second");
    const three = historyPrevious(entries, two.cursor, two.text)!;
    expect(three.text).toBe("first");
    expect(historyPrevious(entries, three.cursor, three.text)).toBeNull();
    const back = historyNext(entries, three.cursor)!;
    expect(back.text).toBe("second");
    const newest = historyNext(entries, historyNext(entries, back.cursor)!.cursor)!;
    // Past the newest entry the draft comes back.
    expect(newest.text).toBe("draft");
    expect(newest.cursor).toEqual(NO_HISTORY);
    expect(historyNext(entries, NO_HISTORY)).toBeNull();
  });

  it("has nothing to offer when empty", () => {
    expect(historyPrevious([], NO_HISTORY, "x")).toBeNull();
  });
});

describe("memoryHistory", () => {
  it("skips blanks and immediate repeats", () => {
    const history = memoryHistory(["a"]);
    history.add("a");
    history.add("  ");
    history.add("b");
    expect(history.entries()).toEqual(["a", "b"]);
  });
});

describe("fileHistory", () => {
  let dir: string;
  beforeEach(() => {
    dir = mkdtempSync(join(tmpdir(), "locus-history-"));
  });
  afterEach(() => {
    rmSync(dir, { recursive: true, force: true });
  });

  it("keeps entries per project in one file", () => {
    const path = join(dir, "nested", "history.jsonl");
    const one = fileHistory(path, "/work/one");
    const two = fileHistory(path, "/work/two");
    one.add("fix the test");
    two.add("other project");
    one.add("multi\nline prompt");
    expect(fileHistory(path, "/work/one").entries()).toEqual([
      "fix the test",
      "multi\nline prompt",
    ]);
    expect(fileHistory(path, "/work/two").entries()).toEqual(["other project"]);
    const lines = readFileSync(path, "utf8").trim().split("\n");
    expect(lines).toHaveLength(3);
    expect(JSON.parse(lines[0]!)).toMatchObject({ project: "/work/one", text: "fix the test" });
  });

  it("returns the newest 500 of a project", () => {
    const path = join(dir, "history.jsonl");
    const lines = Array.from({ length: HISTORY_LIMIT + 50 }, (_, i) =>
      JSON.stringify({ project: "/p", text: `prompt ${i}`, ts: i }),
    );
    writeFileSync(path, `${lines.join("\n")}\n`);
    const entries = fileHistory(path, "/p").entries();
    expect(entries).toHaveLength(HISTORY_LIMIT);
    expect(entries[0]).toBe("prompt 50");
    expect(entries[entries.length - 1]).toBe(`prompt ${HISTORY_LIMIT + 49}`);
  });

  it("survives a damaged or missing file", () => {
    const path = join(dir, "history.jsonl");
    expect(fileHistory(path, "/p").entries()).toEqual([]);
    writeFileSync(path, `not json\n{"project":"/p","text":"ok","ts":1}\n{"project":"/p"}\n[1,2]\n`);
    expect(fileHistory(path, "/p").entries()).toEqual(["ok"]);
    // A directory that cannot be created never throws.
    expect(() => {
      fileHistory("/dev/null/nope/history.jsonl", "/p").add("x");
    }).not.toThrow();
  });
});

describe("where the product keeps its files", () => {
  it("uses ~/.locus unless LOCUS_CODE_HOME moves it", () => {
    expect(productHome({})).toMatch(/\.locus$/);
    expect(productHome({ LOCUS_CODE_HOME: "" })).toMatch(/\.locus$/);
    expect(productHome({ LOCUS_CODE_HOME: "/tmp/elsewhere" })).toBe("/tmp/elsewhere");
    // The parts are joined the way this system writes a path.
    expect(debugLogPath(42, { LOCUS_CODE_HOME: "/tmp/elsewhere" })).toBe(
      join("/tmp/elsewhere", "logs", "client-42.log"),
    );
    expect(debugLogPath(42, {})).toBe(join(homedir(), ".locus", "logs", "client-42.log"));
    expect(historyPath({ LOCUS_CODE_HOME: "/tmp/elsewhere" })).toBe(
      join("/tmp/elsewhere", "history.jsonl"),
    );
  });

  it("reads ~ in LOCUS_CODE_HOME as the home folder, with either slash", () => {
    expect(productHome({ LOCUS_CODE_HOME: "~" })).toBe(homedir());
    expect(productHome({ LOCUS_CODE_HOME: "~/elsewhere" })).toBe(join(homedir(), "elsewhere"));
    expect(productHome({ LOCUS_CODE_HOME: "~\\elsewhere" })).toBe(join(homedir(), "elsewhere"));
    expect(productHome({ LOCUS_CODE_HOME: "~elsewhere" })).toBe("~elsewhere");
  });
});
