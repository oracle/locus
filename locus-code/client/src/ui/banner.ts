// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * The banner a session opens with: the name, the SDK it is part of, what the
 * session runs on, and what a person may want to do first. Pure: the same
 * state and context always give the same lines, none wider than `ctx.width`.
 */

import { tildify } from "../render/format";
import { MARK_WIDTH, markLines } from "../render/mark";
import {
  BLANK,
  type Line,
  indentLines,
  textWidth,
  truncate,
  truncateStart,
  wrapText,
} from "../render/text";
import { S, glyphs } from "../render/theme";
import { currentEffort, currentModel, modeName } from "../state/selectors";
import type { AppState } from "../state/types";
import { type RenderContext, boxLines } from "./itemParts";

/** The approved short name of the SDK that Locus Code is part of. */
export const OFFICIAL_NAME = "Oracle Generative AI – Multi-Agent Locus SDK";
/** The line under the box. The terminal tests wait for it: it says a session is open. */
export const BANNER_HINT = "/help for commands · @ to mention a file · ! to run a command";
/** Saved sessions the banner lists. */
export const RECENT_SHOWN = 3;

/** Cells between the mark and the text beside it. */
const MARK_GAP = 2;
const KEY_WIDTH = 6;
const WHEN_WIDTH = 10;

/** The model, and how hard it thinks where that is set and there is room to say it. */
function modelFact(state: AppState, room: number): string {
  const model = currentModel(state);
  const effort = currentEffort(state);
  if (!model || !effort) return model;
  const both = `${model} · ${effort} effort`;
  return textWidth(both) <= room ? both : model;
}

/** The official name on one line, or broken at its dash where one line has no room. */
function officialName(room: number): Line[] {
  if (textWidth(OFFICIAL_NAME) <= room) return [[{ text: OFFICIAL_NAME, style: S.dim }]];
  const [first = "", second = ""] = OFFICIAL_NAME.split(" – ");
  return [`${first} –`, second].flatMap((part) => wrapText(part, room, S.dim));
}

/** The mark at the left, at `frame` of its turn, and the text beside it, centred against its rows. */
function besideMark(text: Line[], frame = 0): Line[] {
  const mark = markLines(frame);
  const first = Math.max(0, Math.floor((mark.length - text.length) / 2));
  const noMark: Line = [{ text: " ".repeat(MARK_WIDTH) }];
  return Array.from({ length: Math.max(mark.length, text.length) }, (_, index): Line => [
    ...(mark[index] ?? noMark),
    { text: " ".repeat(MARK_GAP) },
    ...(text[index - first] ?? []),
  ]);
}

/** Without the mark: a bullet before the name, and the rest in line with it. */
function underBullet(text: Line[]): Line[] {
  return text.map((line, index): Line => {
    if (line.length === 0) return BLANK;
    return [index === 0 ? { text: `${glyphs.bullet} `, style: S.accent } : { text: "  " }, ...line];
  });
}

/** What is worth knowing before the first prompt. Nothing when there is nothing to say. */
function tips(state: AppState, ctx: RenderContext): string[] {
  if (state.cwd === ctx.home)
    return ["This is your home folder. Start locus inside a project instead."];
  // An engine that does not say which instructions it read is not taken to have none.
  if (state.session.status.instructions?.length === 0)
    return ["/init writes AGENTS.md, the agent's notes on this project."];
  return [];
}

function section(title: string, rows: Line[]): Line[] {
  return rows.length === 0 ? [] : [BLANK, [{ text: title, style: S.bold }], ...rows];
}

/** The rows under the facts: tips, and the sessions this folder already has. */
function extras(state: AppState, ctx: RenderContext, room: number): Line[] {
  const recent = state.recent
    .filter((session) => session.id !== state.session.id)
    .slice(0, RECENT_SHOWN)
    .map((session): Line => [
      { text: session.when.padEnd(WHEN_WIDTH), style: S.dim },
      { text: truncate(session.title, Math.max(4, room - WHEN_WIDTH)) },
    ]);
  if (recent.length > 0) recent.push([{ text: "/resume opens one of them", style: S.dim }]);
  const advice = tips(state, ctx).flatMap((tip) => wrapText(tip, room, S.dim));
  return [...section("Tips for getting started", advice), ...section("Recent sessions", recent)];
}

function boxWidthOf(ctx: RenderContext): number {
  return Math.max(30, Math.min(ctx.width, 68));
}

/** The name, the official name and the facts of the session; `known` is false before it opens. */
function headText(state: AppState, ctx: RenderContext, room: number, known: boolean): Line[] {
  const name: Line = [
    { text: "Locus Code", style: S.accentBold },
    { text: `  v${state.clientVersion}`, style: S.dim },
  ];
  const facts: [string, string][] = [
    ["model", known ? modelFact(state, room - KEY_WIDTH) : currentModel(state)],
    ["mode", known ? modeName(state) : ""],
    ["cwd", tildify(state.cwd, ctx.home)],
  ];
  const label = ([key, value]: [string, string]): Line => [
    { text: key.padEnd(KEY_WIDTH), style: S.dim },
    { text: truncateStart(value || "…", Math.max(4, room - KEY_WIDTH)), style: S.dim },
  ];
  return [name, ...officialName(room), BLANK, ...facts.map(label)];
}

export function renderBanner(state: AppState, ctx: RenderContext): Line[] {
  const boxWidth = boxWidthOf(ctx);
  const inner = boxWidth - 4;
  const withMark = ctx.mark === true;
  // Beside the mark the text has less room than under the name.
  const room = Math.max(4, inner - (withMark ? MARK_WIDTH + MARK_GAP : 2));
  const text = headText(state, ctx, room, true);
  const head = withMark ? besideMark(text) : underBullet(text);
  const footer = indentLines(wrapText(BANNER_HINT, Math.max(10, ctx.width - 2), S.dim), 2);
  return [...boxLines([...head, ...extras(state, ctx, inner)], boxWidth, S.accent), ...footer];
}

/**
 * The banner while the engine starts: the same box, with the mark turning and
 * the facts still to come. It stands where the banner is printed once the
 * session is open, so the mark comes to rest in place. Nothing where the
 * terminal draws no mark: there the working line says that it starts.
 */
export function renderOpening(state: AppState, ctx: RenderContext): Line[] {
  if (ctx.mark !== true) return [];
  const boxWidth = boxWidthOf(ctx);
  const room = Math.max(4, boxWidth - 4 - MARK_WIDTH - MARK_GAP);
  const head = besideMark(headText(state, ctx, room, false), Math.max(0, ctx.frame));
  return boxLines(head, boxWidth, S.accent);
}
