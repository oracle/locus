// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * What the interface itself holds, beside the session: the editor, the menu,
 * the picker, and how far each open dialog has been answered. Plain data and
 * the functions that read it; the keys that change it are in `interaction`.
 */

import { CLIENT_COMMANDS } from "../app/commands";
import type { PickerItem, PickerRequest } from "../app/types";
import { type EditorState, editorFromText } from "../input/buffer";
import type { HistoryCursor } from "../input/history";
import { mentionAt } from "../input/mention";
import type { AppState, PermissionRequest, QuestionRequest } from "../state/types";

export interface MenuEntry {
  value: string;
  label: string;
  detail: string;
  /** Slash menu: the command waits for an argument, so Enter completes it. */
  needsArgument?: boolean;
}

export interface MenuState {
  kind: "slash" | "file";
  items: MenuEntry[];
  selected: number;
  /** The range of the composer text that the chosen entry replaces. */
  from: number;
  to: number;
}

export interface PickerState {
  request: PickerRequest;
  filter: EditorState;
  selected: number;
}

export interface PermissionUi {
  id: string;
  selected: number;
  /** The feedback being typed for a rejection, or null. */
  feedback: EditorState | null;
  /** First row shown of a body (a long diff, a plan) taller than the dialog. */
  scroll: number;
}

/** How a question looked when it was left, so going back shows it again. */
export interface QuestionChoice {
  selected: number;
  checked: number[];
  otherText: string;
}

export interface QuestionUi {
  id: string;
  index: number;
  selected: number;
  /** Indexes ticked in a multi-select question; the last index is "Other". */
  checked: number[];
  /** The "Other" text field while it is being edited. */
  other: EditorState | null;
  otherText: string;
  /** The answer given to each question, by position; undefined until given. */
  answers: (string | undefined)[];
  /** The state each question was left in, by position. */
  saved: (QuestionChoice | undefined)[];
}

export function newPermissionUi(id: string): PermissionUi {
  return { id, selected: 0, feedback: null, scroll: 0 };
}

export function newQuestionUi(id: string): QuestionUi {
  return {
    id,
    index: 0,
    selected: 0,
    checked: [],
    other: null,
    otherText: "",
    answers: [],
    saved: [],
  };
}

/**
 * A question with no suggested answers is its text field: there is nothing to
 * choose first, so the field is open from the start.
 */
export function withOpenField(ui: QuestionUi, request: QuestionRequest): QuestionUi {
  const question = request.questions[ui.index];
  if (!question || question.options.length > 0 || ui.other) return ui;
  return { ...ui, selected: 0, other: editorFromText(ui.otherText) };
}

/** The keyboard is on the subagents under the input, not on the prompt. */
export interface AgentsUi {
  /** The call id of the subagent the pointer is on. */
  selected: string;
  /** Its calls are shown in place of the transcript's last rows. */
  open: boolean;
  /** Rows the open view is scrolled back from its newest row; 0 follows the newest. */
  scroll: number;
  /** The rows its calls took when it was scrolled: rows added since are under that place. */
  total?: number;
}

export interface UiState {
  /** Set while the subagents under the input have the keyboard. */
  agents?: AgentsUi | null;
  editor: EditorState;
  shellMode: boolean;
  history: HistoryCursor;
  menu: MenuState | null;
  picker: PickerState | null;
  permission: PermissionUi | null;
  question: QuestionUi | null;
  hint: { text: string; until: number } | null;
  /** Bumped to clear the screen and print the transcript again. */
  redraw: number;
  /** Messages sent so far: which example the empty prompt shows next. */
  placeholder: number;
  /** Where the client's own examples start, so that one launch is not like the last. */
  exampleSeed: number;
  /** The client is leaving: the live area is taken off the screen. */
  closed: boolean;
}

export { mentionAt };

export type Focus = "picker" | "question" | "permission" | "composer";

/** Rows a long dialog body moves per PageUp or PageDown. */
export const DIALOG_PAGE_ROWS = 10;

/**
 * Examples shown in the empty prompt. Each is a message that can be sent as
 * it is: Tab puts the one shown into the prompt.
 */
export const PLACEHOLDERS = [
  "explain this codebase",
  "find and fix a failing test",
  "review my uncommitted changes",
  "what does this project do, and how is it built?",
  "find where the main entry point is defined",
];

/**
 * The example the empty prompt shows now: one of the engine's, made from the
 * project's git (`status.examples`), or of the client's own where it sent none.
 */
export function exampleShown(
  ui: Pick<UiState, "placeholder"> & Partial<Pick<UiState, "exampleSeed">>,
  app?: Pick<AppState, "session">,
): string {
  const own = app?.session.status.examples ?? [];
  // The engine's come most relevant first: the first is shown first.
  if (own.length > 0) return own[ui.placeholder % own.length]!;
  return PLACEHOLDERS[(ui.placeholder + (ui.exampleSeed ?? 0)) % PLACEHOLDERS.length]!;
}

/**
 * What the empty prompt offers: after a turn, the engine's guess at the next
 * message (`guessed`); before the first one, or when there is no guess, an example.
 */
export function promptOffer(
  app: Pick<AppState, "suggestion" | "session">,
  ui: Pick<UiState, "placeholder"> & Partial<Pick<UiState, "exampleSeed">>,
): { text: string; guessed: boolean } {
  return app.suggestion
    ? { text: app.suggestion, guessed: true }
    : { text: exampleShown(ui, app), guessed: false };
}

/** Commands for the slash menu: the exact name first, then prefix matches, then substring matches. */
export function filterCommands(entries: readonly MenuEntry[], typed: string): MenuEntry[] {
  const needle = typed.toLowerCase();
  const exact = entries.filter((entry) => entry.value.toLowerCase() === needle);
  const starts = entries.filter(
    (entry) => entry.value.toLowerCase() !== needle && entry.value.toLowerCase().startsWith(needle),
  );
  const contains = entries.filter(
    (entry) =>
      !entry.value.toLowerCase().startsWith(needle) && entry.value.toLowerCase().includes(needle),
  );
  return [...exact, ...starts, ...contains];
}

export function commandEntries(state: AppState): MenuEntry[] {
  const entries: MenuEntry[] = CLIENT_COMMANDS.map((command) => ({
    value: command.name,
    label: `/${command.name}${command.hint ? ` ${command.hint}` : ""}`,
    detail: command.description,
    needsArgument: command.needsArgument === true,
  }));
  for (const command of state.commands) {
    if (entries.some((entry) => entry.value === command.name)) continue;
    entries.push({
      value: command.name,
      label: `/${command.name}${command.hint ? ` ${command.hint}` : ""}`,
      detail: command.description,
      // "[focus]" is optional; "<file>" or a bare word must be typed.
      needsArgument: command.hint !== "" && !command.hint.startsWith("["),
    });
  }
  return entries;
}

export function pickerMatches(picker: PickerState): PickerItem[] {
  const needle = picker.filter.text.trim().toLowerCase();
  if (needle === "") return picker.request.items;
  return picker.request.items.filter((item) =>
    `${item.label} ${item.detail}`.toLowerCase().includes(needle),
  );
}

/** The permission dialog's state for the request at the head of the queue. */
export function permissionUiFor(ui: UiState, request: PermissionRequest): PermissionUi {
  return ui.permission?.id === request.id ? ui.permission : newPermissionUi(request.id);
}

/** The question dialog's state for the request at the head of the queue. */
export function questionUiFor(ui: UiState, request: QuestionRequest): QuestionUi {
  return withOpenField(
    ui.question?.id === request.id ? ui.question : newQuestionUi(request.id),
    request,
  );
}

export function focusOf(app: AppState, ui: UiState): Focus {
  if (ui.picker) return "picker";
  if (app.questions.length > 0) return "question";
  if (app.permissions.length > 0) return "permission";
  return "composer";
}

/**
 * True for the option that declines this once: choosing it opens a text entry
 * for what the agent should do instead. The engine's options are data, so the
 * decision rides on the option's kind, not on its id or its label.
 */
export function takesFeedback(kind: string): boolean {
  return kind === "reject_once";
}

/** Leaves the current question as it stands and shows another as it was left. */
export function moveToQuestion(ui: QuestionUi, index: number): QuestionUi {
  const saved = [...ui.saved];
  saved[ui.index] = { selected: ui.selected, checked: ui.checked, otherText: ui.otherText };
  const next = saved[index] ?? { selected: 0, checked: [], otherText: "" };
  return {
    ...ui,
    index,
    selected: next.selected,
    checked: next.checked,
    other: null,
    otherText: next.otherText,
    answers: ui.answers,
    saved,
  };
}
