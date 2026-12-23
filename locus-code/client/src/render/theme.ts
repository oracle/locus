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

export const glyphs = {
  bullet: "●",
  bulletHollow: "○",
  result: "⎿",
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
} as const;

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
