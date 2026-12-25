// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

import { afterEach, describe, expect, it } from "vitest";
import { fontDraws } from "../src/fonts";
import { textWidth } from "../src/render/text";
import { fitGlyphs, glyphs, RARE_GLYPHS } from "../src/render/theme";
import { resultPrefix } from "../src/ui/itemParts";

afterEach(() => {
  fitGlyphs({});
});

describe("the marks few fonts have", () => {
  it("are drawn as they are where nothing is known about the fonts", () => {
    fitGlyphs({});
    expect([glyphs.result, glyphs.modeOn, glyphs.modePaused]).toEqual(["⎿", "⏵", "⏸"]);
  });

  it("give way, one by one, to a stand-in where no font draws them", () => {
    fitGlyphs({}, (glyph) => glyph !== "⎿");
    expect([glyphs.result, glyphs.modeOn, glyphs.modePaused]).toEqual(["└", "⏵", "⏸"]);
    expect(resultPrefix()[0]?.text).toBe("  └  ");
    fitGlyphs({}, () => false);
    expect([glyphs.result, glyphs.modeOn, glyphs.modePaused]).toEqual(["└", "►", "‖"]);
  });

  it("follow LOCUS_CODE_GLYPHS before the fonts", () => {
    fitGlyphs({ LOCUS_CODE_GLYPHS: "common" }, () => true);
    expect(glyphs.result).toBe("└");
    fitGlyphs({ LOCUS_CODE_GLYPHS: "FULL" }, () => false);
    expect(glyphs.result).toBe("⎿");
  });

  it("stand in with one cell each, so no row changes its width", () => {
    for (const [mark, standIn] of Object.values(RARE_GLYPHS)) {
      expect(textWidth(standIn)).toBe(textWidth(mark));
    }
  });
});

describe("asking fontconfig", () => {
  const asked: string[] = [];
  const list = (answer: string | null) => (pattern: string) => {
    asked.push(pattern);
    return answer;
  };

  it("says yes for a font found, no for none, by the character's code", () => {
    asked.length = 0;
    expect(fontDraws("⎿", {}, "linux", list("DejaVu Sans\n"))).toBe(true);
    expect(fontDraws("⎿", {}, "linux", list("\n"))).toBe(false);
    expect(asked).toEqual([":charset=23bf", ":charset=23bf"]);
  });

  it("does not count a font that draws it as a picture", () => {
    expect(fontDraws("⏸", {}, "linux", list("Noto Color Emoji\n"))).toBe(false);
    expect(fontDraws("⏸", {}, "linux", list("Noto Color Emoji\nSymbola\n"))).toBe(true);
  });

  it("knows nothing when fontconfig does not answer", () => {
    expect(fontDraws("⎿", {}, "linux", list(null))).toBeNull();
  });

  it("knows nothing where the terminal's fonts are not this machine's", () => {
    asked.length = 0;
    expect(fontDraws("⎿", { SSH_CONNECTION: "1 2 3 4" }, "linux", list(""))).toBeNull();
    expect(fontDraws("⎿", { WSL_DISTRO_NAME: "Ubuntu" }, "linux", list(""))).toBeNull();
    expect(fontDraws("⎿", {}, "darwin", list(""))).toBeNull();
    expect(fontDraws("⎿", {}, "win32", list(""))).toBeNull();
    expect(asked).toEqual([]);
  });
});
