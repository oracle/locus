// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * Colours and glyphs. Foreground colours are mid-tones that keep a contrast of
 * at least 3:1 against both black and white, so one palette serves light and
 * dark terminals. Secondary text uses the `dim` attribute, never a fixed grey.
 * Meaning never rides on colour alone: every state also has its own glyph or
 * word, which is what remains under NO_COLOR.
 */

/** Text attributes of a run of characters. Colours are hex or ANSI names. */
export interface Style {
  fg?: string;
  bg?: string;
  bold?: boolean;
  dim?: boolean;
  italic?: boolean;
  underline?: boolean;
  strike?: boolean;
  inverse?: boolean;
}

export const colors = {
  /** Oracle red: the product name, the prompt marker, the active selection. */
  accent: "#C74634",
  success: "#2E9E4B",
  warning: "#B8860B",
  error: "#D9433B",
  info: "#4F8FD9",
  code: "#4F8FD9",
  keyword: "#B05FCF",
  string: "#2E9E4B",
  number: "#B8860B",
  shell: "#B05FCF",
} as const;

export type Background = "dark" | "light";

/** Diff tints set both foreground and background, so they read on any terminal. */
export const diffTints: Record<
  Background,
  { addBg: string; addFg: string; delBg: string; delFg: string }
> = {
  dark: { addBg: "#143D22", addFg: "#D6F5DE", delBg: "#4A1A1A", delFg: "#F8D7D5" },
  light: { addBg: "#D7F5DD", addFg: "#0F3D1E", delBg: "#FBDAD7", delFg: "#5A1410" },
};

/** Best guess of the terminal background; `LOCUS_CODE_THEME` overrides it. */
export function detectBackground(
  env: Record<string, string | undefined> = process.env,
): Background {
  const forced = env["LOCUS_CODE_THEME"]?.toLowerCase();
  if (forced === "light" || forced === "dark") return forced;
  // COLORFGBG is "fg;bg" (sometimes "fg;default;bg") with ANSI colour indexes.
  const fgbg = env["COLORFGBG"];
  if (fgbg) {
    const bg = Number(fgbg.split(";").pop());
    if (Number.isInteger(bg)) return bg === 7 || bg === 15 ? "light" : "dark";
  }
  return "dark";
}

/**
 * The marks no common font is sure to have, each with the one that stands in
 * for it where no installed font draws it.
 */
export const RARE_GLYPHS = {
  result: ["⎿", "└"],
  modeOn: ["⏵", "►"],
  modePaused: ["⏸", "‖"],
} as const;

export type RareGlyph = keyof typeof RARE_GLYPHS;

interface Glyphs {
  /** Under a call or a command: the row its result is on. */
  result: string;
  /** Repeated once per step a permission mode goes past asking. */
  modeOn: string;
  /** The mode in which nothing is changed. */
  modePaused: string;
}

const rare: Glyphs = {
  result: RARE_GLYPHS.result[0],
  modeOn: RARE_GLYPHS.modeOn[0],
  modePaused: RARE_GLYPHS.modePaused[0],
};

/**
 * Which of the rare marks to draw. `LOCUS_CODE_GLYPHS=common` takes the
 * stand-in of each, `full` the mark itself; otherwise `drawn` says, mark by
 * mark, whether this machine can draw it, and no answer keeps the mark.
 */
export function fitGlyphs(
  env: Record<string, string | undefined> = process.env,
  drawn: (glyph: string) => boolean | null = () => null,
): void {
  const forced = env["LOCUS_CODE_GLYPHS"]?.toLowerCase();
  for (const name of Object.keys(RARE_GLYPHS) as RareGlyph[]) {
    const [mark, standIn] = RARE_GLYPHS[name];
    const missing = forced === "common" || (forced !== "full" && drawn(mark) === false);
    rare[name] = missing ? standIn : mark;
  }
}

export const glyphs = {
  bullet: "●",
  bulletHollow: "○",
  get result(): string {
    return rare.result;
  },
  get modeOn(): string {
    return rare.modeOn;
  },
  get modePaused(): string {
    return rare.modePaused;
  },
  prompt: ">",
  shellPrompt: "!",
  thinking: "∴",
  pointer: "❯",
  ellipsis: "…",
  planPending: "☐",
  planActive: "◐",
  planDone: "☒",
  noticeInfo: "ℹ",
  noticeWarning: "⚠",
  noticeError: "✖",
  checkOn: "◉",
  checkOff: "◯",
  rule: "─",
  bar: "│",
};

export const SPINNER_FRAMES = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"] as const;

export const S = {
  accent: { fg: colors.accent } as Style,
  accentBold: { fg: colors.accent, bold: true } as Style,
  dim: { dim: true } as Style,
  bold: { bold: true } as Style,
  italic: { italic: true } as Style,
  dimItalic: { dim: true, italic: true } as Style,
  success: { fg: colors.success } as Style,
  warning: { fg: colors.warning } as Style,
  error: { fg: colors.error } as Style,
  info: { fg: colors.info } as Style,
  code: { fg: colors.code } as Style,
  shell: { fg: colors.shell } as Style,
  plain: {} as Style,
} as const;
