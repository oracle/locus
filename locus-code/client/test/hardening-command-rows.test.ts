// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * The rows of the transcript that name a command show every character of it:
 * the row of a call that waits for an answer is read before the answer is
 * given. The commands here only print words.
 */

import { describe, expect, it } from "vitest";
import { lineText } from "../src/render/text";
import type { Action } from "../src/state/actions";
import { initialState, reduce } from "../src/state/reducer";
import { partition } from "../src/state/selectors";
import type { AppState } from "../src/state/types";
import type { RenderContext } from "../src/ui/itemParts";
import { renderBlock } from "../src/ui/items";

/** An operating system command: an escape sequence whose text a terminal does not draw. */
const UNDRAWN = "\u001b]0;echo hidden-part\u0007";

function opened(): AppState {
  return reduce(initialState({ cwd: "/home/dev/project", clientVersion: "0.1.0" }), {
    type: "session_opened",
    sessionId: "s1",
    modes: null,
    configOptions: null,
    meta: {},
    resumed: false,
    now: 1000,
  });
}

describe("a command in the transcript", () => {
  function context(detail: boolean): RenderContext {
    return {
      width: 100,
      detail,
      color: false,
      tint: false,
      background: "dark",
      home: "/home/dev",
      frame: -1,
      now: 60_000,
      awaiting: new Set(),
    };
  }

  /** The rows of one finished `bash` call. */
  function rows(title: string, rawInput: Record<string, unknown>, detail = false): string[] {
    const update = (payload: Record<string, unknown>): Action => ({
      type: "session_update",
      update: payload,
      now: 2000,
    });
    const actions: Action[] = [
      { type: "prompt_started", text: "go", now: 1000 },
      update({
        sessionUpdate: "tool_call",
        toolCallId: "b",
        title,
        kind: "execute",
        status: "in_progress",
        rawInput,
        _meta: { locus: { tool: "bash" } },
      }),
      update({
        sessionUpdate: "tool_call_update",
        toolCallId: "b",
        status: "completed",
        content: [{ type: "content", content: { type: "text", text: "10%\r100%\n" } }],
        _meta: { locus: { tool: "bash", summary: "exit 0" } },
      }),
      { type: "prompt_finished", stopReason: "end_turn", error: null, now: 9000 },
    ];
    const app = actions.reduce(reduce, opened());
    return partition(app)
      .fixed.flatMap((block) => renderBlock(block, app, context(detail)))
      .map(lineText);
  }

  it("is whole in the title row", () => {
    const shown = rows("Bash(echo first-part\recho second-part)", {
      command: "echo first-part\recho second-part",
    });
    expect(shown).toContain("● Bash(echo first-part␍echo second-part)");
  });

  it("is whole in the row under its description", () => {
    const input = {
      command: `echo first-part\recho second-part ${UNDRAWN} \u202ethird`,
      description: "Print some words",
    };
    const wanted = "$ echo first-part␍echo second-part ␛]0;echo hidden-part␇ ‹U+202E›third";
    expect(rows("Bash(Print some words)", input).join("\n")).toContain(wanted);
    expect(rows("Bash(Print some words)", input, true).join("\n")).toContain(wanted);
  });

  it("leaves what the command printed as a terminal shows it", () => {
    const shown = rows("Bash(echo done)", { command: "echo done" }).join("\n");
    expect(shown).toContain("100%");
    expect(shown).not.toContain("10%");
    expect(shown).not.toContain("␍");
  });
});
