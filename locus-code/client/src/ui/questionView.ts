// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * The dialog for the questions the agent asks.
 */

import type { AskQuestion } from "../acp/types";
import {
  BLANK,
  type Line,
  type Segment,
  lineText,
  sanitize,
  textWidth,
  truncateLine,
  wrapLine,
} from "../render/text";
import { S, colors } from "../render/theme";
import type { QuestionRequest } from "../state/types";
import { boxLines } from "./itemParts";
import type { QuestionUi } from "./state";
import {
  type Cursor,
  type FrameContext,
  OPTION_ROWS,
  type Widget,
  compactDialog,
  cutRows,
  hintLine,
  optionRows,
  secretField,
  textField,
  windowRows,
} from "./widgets";

/** What the row for an answer of the person's own reads. */
function otherLabel(question: AskQuestion, ui: QuestionUi): string {
  if (question.secret) return "Paste or type it. It is not shown.";
  if (question.options.length === 0) return "Type the answer";
  return ui.otherText && !ui.other ? `Other: ${ui.otherText}` : "Other…";
}

/** The rows to choose from: each option, then the row for an answer of the person's own. */
function choiceLabels(question: AskQuestion, ui: QuestionUi): Segment[][] {
  const tick = (index: number): Segment[] =>
    question.multiSelect ? [{ text: ui.checked.includes(index) ? "[x] " : "[ ] " }] : [];
  const labelWidth = Math.min(
    24,
    Math.max(6, ...question.options.map((option) => textWidth(option.label))),
  );
  const labels: Segment[][] = question.options.map((option, index) => {
    const label = sanitize(option.label);
    const row: Segment[] = [
      ...tick(index),
      { text: option.description ? label.padEnd(labelWidth) : label },
    ];
    if (option.description) row.push({ text: `  ${sanitize(option.description)}`, style: S.dim });
    return row;
  });
  labels.push([...tick(question.options.length), { text: otherLabel(question, ui) }]);
  return labels;
}

/** One name per question when there are several, the open one marked and the answered ones ticked. */
function questionTabs(request: QuestionRequest, ui: QuestionUi, room: number): Line[] {
  if (request.questions.length <= 1) return [];
  const names: Segment[] = [];
  request.questions.forEach((entry, index) => {
    const name = sanitize(entry.header) || `Question ${index + 1}`;
    const done = ui.answers[index] !== undefined && index !== ui.index;
    if (index > 0) names.push({ text: "  " });
    names.push({
      text: `${done ? "✓ " : ""}${name}`,
      style: index === ui.index ? { fg: colors.accent, bold: true, underline: true } : S.dim,
    });
  });
  return [truncateLine(names, room)];
}

/** The rows inside the box, fitted into `inner` rows. */
function fitQuestion(
  tabs: Line[],
  asked: Line[],
  labels: Segment[][],
  selected: number,
  room: number,
  inner: number,
): Line[] {
  for (const perOption of [OPTION_ROWS, 2, 1]) {
    const options = optionRows(labels, selected, room, perOption);
    if (tabs.length * 2 + asked.length + 1 + options.length > inner) continue;
    return [...tabs, ...(tabs.length > 0 ? [BLANK] : []), ...asked, BLANK, ...options];
  }
  // No blank rows and one row per option. The tabs go before any row of the
  // question does; the options keep three rows, then scroll.
  const options = optionRows(labels, selected, room, 1);
  const least = Math.min(options.length, 3);
  const tabRows = tabs.length + asked.length + least > inner ? 0 : tabs.length;
  const askedRows = Math.max(1, Math.min(asked.length, inner - tabRows - least));
  const optionRoom = Math.max(1, inner - tabRows - askedRows);
  return [
    ...tabs.slice(0, tabRows),
    ...cutRows(asked, askedRows, room),
    ...windowRows(options, selected, optionRoom),
  ];
}

/** The keys that act now, for the row under the box. */
function questionHints(question: AskQuestion, ui: QuestionUi): string {
  if (ui.other)
    return `enter to confirm · esc to ${question.options.length === 0 ? "cancel" : "go back"}`;
  const back = ui.index > 0 ? " · ← previous question" : "";
  return question.multiSelect
    ? `space to toggle · enter to confirm · esc to cancel${back}`
    : `enter to choose · esc to cancel${back}`;
}

/**
 * The question dialog, fitted into `maxRows` rows. The question and the row
 * under the pointer always show: long option texts are cut first, then the
 * blank rows go, then the options scroll around the pointer.
 */
export function questionView(
  request: QuestionRequest,
  ui: QuestionUi,
  ctx: FrameContext,
  maxRows = Number.POSITIVE_INFINITY,
): Widget {
  const width = ctx.width;
  const room = Math.max(10, width - 4);
  const question = request.questions[ui.index] ?? request.questions[0]!;
  const total = request.questions.length;

  const head: Segment[] = [];
  if (question.header && total === 1)
    head.push({ text: `[${sanitize(question.header)}] `, style: S.accentBold });
  head.push({ text: sanitize(question.question), style: S.bold });
  const asked = wrapLine(head, room);
  const otherIndex = question.options.length;
  const labels = choiceLabels(question, ui);

  const fieldFor = question.secret ? secretField : textField;
  const field = ui.other ? fieldFor(ui.other, room - 5, "› ") : null;
  const inner = maxRows - 3 - (field ? 1 : 0);
  if (inner < 2) {
    const entry = {
      label: lineText(labels[ui.selected] ?? labels[0]!),
      index: Math.min(ui.selected, otherIndex),
      total: otherIndex + 1,
    };
    return compactDialog(
      asked[0] ?? [],
      entry,
      ui.other ? fieldFor(ui.other, width - 2, "› ") : null,
      width,
      maxRows,
    );
  }

  const tabs = questionTabs(request, ui, room);
  const content = fitQuestion(tabs, asked, labels, ui.selected, room, inner);
  let cursor: Cursor | null = null;
  if (field) {
    content.push([{ text: "     " }, ...field.line]);
    cursor = { x: 2 + 5 + field.x, y: content.length };
  }
  const title: Segment[] = [
    { text: total > 1 ? `Question ${ui.index + 1} of ${total}` : "Question", style: S.accentBold },
  ];
  const lines = boxLines(content, width, S.accent, title);
  lines.push(hintLine(questionHints(question, ui), width));
  return { lines, cursor, hintRow: lines.length - 1 };
}
