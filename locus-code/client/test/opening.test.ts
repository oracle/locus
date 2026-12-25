// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

import { describe, expect, it } from "vitest";
import { Controller } from "../src/app/controller";
import { memoryHistory } from "../src/input/history";
import { MARK_ROWS, MARK_TURN_FRAMES, MARK_WIDTH, markLines } from "../src/render/mark";
import { graphemes, lineText, lineWidth, textWidth } from "../src/render/text";
import { colors } from "../src/render/theme";
import { initialState, reduce } from "../src/state/reducer";
import type { AppState } from "../src/state/types";
import { BANNER_HINT, OFFICIAL_NAME, renderBanner, renderOpening } from "../src/ui/banner";
import { Interaction } from "../src/ui/interaction";
import type { UiState } from "../src/ui/state";
import { renderLive } from "../src/ui/views";
import type { FrameContext } from "../src/ui/widgets";

const BRAILLE = /[\u2800-\u28ff]/;

function ctx(extra: Partial<FrameContext> = {}): FrameContext {
  return {
    width: 80,
    rows: 30,
    detail: false,
    color: true,
    tint: true,
    background: "dark",
    home: "/home/dev",
    frame: 0,
    now: 0,
    awaiting: new Set(),
    mark: true,
    ...extra,
  };
}

function starting(): AppState {
  return initialState({ cwd: "/home/dev/project", clientVersion: "0.1.0" });
}

function opened(): AppState {
  return reduce(starting(), {
    type: "session_opened",
    sessionId: "s1",
    modes: {
      currentModeId: "default",
      availableModes: [{ id: "default", name: "Ask before changes" }],
    },
    configOptions: [
      {
        id: "model",
        category: "model",
        currentValue: "oci:openai.gpt-4.1",
        options: [{ value: "oci:openai.gpt-4.1", name: "GPT-4.1" }],
      },
    ],
    meta: {},
    resumed: false,
    now: 0,
  });
}

function uiFor(app: AppState): UiState {
  const controller = new Controller({ cwd: app.cwd, clientVersion: "0.1.0" });
  return new Interaction(controller, { history: memoryHistory() }).getState();
}

/** The cells of a frame that hold a dot, as one string of `#` and spaces for each row. */
function drawn(frame: number): string[] {
  return markLines(frame).map((line) =>
    graphemes(lineText(line))
      .map((cell) => (BRAILLE.test(cell) ? "#" : " "))
      .join(""),
  );
}

describe("the mark turning", () => {
  it("is the mark at rest at frame 0, and again after a whole turn", () => {
    const rest = markLines(0).map(lineText);
    expect(rest).toEqual(MARK_ROWS.map((row) => row.text));
    expect(markLines().map(lineText)).toEqual(rest);
    expect(markLines(MARK_TURN_FRAMES).map(lineText)).toEqual(rest);
    expect(markLines(MARK_TURN_FRAMES * 3 + 2)).toEqual(markLines(2));
  });

  it("keeps its size in every frame, so nothing beside it moves", () => {
    for (let frame = 0; frame < MARK_TURN_FRAMES; frame += 1) {
      const lines = markLines(frame);
      expect(lines).toHaveLength(MARK_ROWS.length);
      for (const line of lines) expect(lineWidth(line)).toBe(MARK_WIDTH);
    }
  });

  it("narrows to a line seen edge-on, a quarter of the way round", () => {
    const edge = drawn(MARK_TURN_FRAMES / 4);
    const middle = " ".repeat(MARK_WIDTH / 2 - 1) + "##" + " ".repeat(MARK_WIDTH / 2 - 1);
    expect(edge).toEqual(MARK_ROWS.map(() => middle));
    // Narrower with each frame on the way there.
    const widths = [0, 1, 2, 3].map((frame) =>
      Math.max(...drawn(frame).map((r) => r.trim().length)),
    );
    expect(widths).toEqual([...widths].sort((a, b) => b - a));
    expect(new Set(widths).size).toBe(widths.length);
  });

  it("shows its back half-way round: the same outline, the other way about", () => {
    const back = drawn(MARK_TURN_FRAMES / 2);
    expect(back).toEqual(drawn(0).map((row) => row.split("").reverse().join("")));
    expect(markLines(MARK_TURN_FRAMES / 2).map(lineText)).not.toEqual(markLines(0).map(lineText));
  });

  it("comes back the way it went: the second half of a turn mirrors the first in time", () => {
    for (let frame = 1; frame < MARK_TURN_FRAMES / 2; frame += 1) {
      expect(drawn(MARK_TURN_FRAMES - frame)).toEqual(drawn(frame));
    }
  });

  it("keeps Oracle red for the figure inside and the outline in the terminal's foreground", () => {
    for (let frame = 0; frame < MARK_TURN_FRAMES; frame += 1) {
      const segments = markLines(frame).flat();
      for (const segment of segments) {
        if (segment.style) expect(segment.style).toEqual({ fg: colors.accent });
      }
      expect(segments.some((segment) => segment.style !== undefined)).toBe(true);
    }
  });
});

describe("the banner while the engine starts", () => {
  it("is the banner's box with the mark turning and the facts still to come", () => {
    const rows = renderOpening(starting(), ctx({ frame: 2 })).map(lineText);
    expect(rows).toHaveLength(MARK_ROWS.length + 2);
    expect(rows[0]!.startsWith("╭")).toBe(true);
    expect(rows.at(-1)!.startsWith("╰")).toBe(true);
    for (const row of rows) expect(textWidth(row)).toBe(68);
    expect(rows[1]).toContain("Locus Code  v0.1.0");
    expect(rows[2]).toContain(OFFICIAL_NAME);
    expect(rows[4]).toMatch(/model\s+…/);
    expect(rows[5]).toMatch(/mode\s+…/);
    expect(rows[6]).toContain("~/project");
    expect(rows.join("\n")).not.toContain(BANNER_HINT);
    markLines(2).forEach((line, index) => {
      expect(rows[index + 1]).toContain(lineText(line));
    });
  });

  it("stands where the banner is printed: the same rows, so the mark comes to rest in place", () => {
    const before = renderOpening(starting(), ctx({ frame: 0 })).map(lineText);
    const after = renderBanner(opened(), ctx({ frame: -1 })).map(lineText);
    for (const row of [0, 1, 2, 3, 6]) expect(before[row]).toBe(after[row]);
    expect(after[4]).toContain("oci:openai.gpt-4.1");
  });

  it("moves with the frame counter", () => {
    const at = (frame: number): string[] => renderOpening(starting(), ctx({ frame })).map(lineText);
    expect(at(1)).not.toEqual(at(0));
    expect(at(MARK_TURN_FRAMES)).toEqual(at(0));
  });

  it("is nothing where the terminal draws no mark", () => {
    expect(renderOpening(starting(), ctx({ mark: false }))).toEqual([]);
    const { mark: _unset, ...unsaid } = ctx();
    expect(renderOpening(starting(), unsaid)).toEqual([]);
  });

  it("is in the live area until the session opens, above the line that says it starts", () => {
    const app = starting();
    const frame = renderLive(app, uiFor(app), [], ctx({ frame: 1 })).lines.map(lineText);
    const top = frame.findIndex((row) => row.startsWith("╭"));
    const working = frame.findIndex((row) => row.includes("Starting the engine…"));
    expect(top).toBe(0);
    expect(working).toBeGreaterThan(top + MARK_ROWS.length);
    expect(frame.join("\n")).not.toContain(BANNER_HINT);

    const open = opened();
    const live = renderLive(open, uiFor(open), [], ctx({ frame: 1 })).lines.map(lineText);
    expect(live.join("\n")).not.toContain("Locus Code  v0.1.0");
  });

  it("is left out of a window too short to hold it whole", () => {
    const app = starting();
    const frame = renderLive(app, uiFor(app), [], ctx({ rows: 9 })).lines.map(lineText);
    expect(frame.join("\n")).not.toContain("Locus Code  v0.1.0");
    expect(frame.join("\n")).toContain("Starting the engine…");
  });
});
