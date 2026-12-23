// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * The keys of the dialog for the agent's questions.
 */
import type { AskQuestion } from "../acp/types";
import { EMPTY_EDITOR, type EditorState, editorFromText } from "../input/buffer";
import { type KeyEvent, digitOf } from "../input/keys";
import type { QuestionRequest } from "../state/types";
import { applyEditKey } from "./editKeys";
import { type QuestionUi, moveToQuestion, questionUiFor } from "./state";
import type { TypeAhead } from "./typeAhead";
import type { UiContext } from "./uiContext";

export class QuestionKeys {
  constructor(
    private readonly ui: UiContext,
    private readonly guard: TypeAhead,
  ) {}

  key(ev: KeyEvent, request: QuestionRequest): void {
    const ui = questionUiFor(this.ui.state, request);
    const question = request.questions[ui.index];
    if (!question) return;
    if (ui.other) {
      this.fieldKey(ev, request, ui, question, ui.other);
      return;
    }
    if (this.moveKey(ev, request, ui, question)) return;
    if (this.choiceKey(ev, ui, question)) return;
    if (ev.name === "enter") this.confirm(request, ui, question);
  }

  /** A key while the free answer is being typed. */
  private fieldKey(
    ev: KeyEvent,
    request: QuestionRequest,
    ui: QuestionUi,
    question: AskQuestion,
    field: EditorState,
  ): void {
    const otherIndex = question.options.length;
    if (ev.name === "escape") {
      if (question.options.length === 0) {
        // The field is the whole question: leaving it leaves the question.
        this.ui.set({ question: null });
        this.ui.controller.answerQuestion(request.id, { cancelled: true });
        return;
      }
      this.ui.set({ question: { ...ui, other: null } });
      return;
    }
    if (ev.name === "enter") {
      const text = field.text.trim();
      if (question.multiSelect) {
        const checked = text
          ? [...new Set([...ui.checked, otherIndex])]
          : ui.checked.filter((index) => index !== otherIndex);
        this.ui.set({ question: { ...ui, other: null, otherText: text, checked } });
      } else if (text) {
        this.answerQuestion(request, { ...ui, other: null, otherText: text }, text);
      }
      return;
    }
    const edited = applyEditKey(field, ev);
    if (edited && edited !== field) this.ui.set({ question: { ...ui, other: edited } });
  }

  /** Leaving the dialog, and moving among the choices and the questions. True when the key did one. */
  private moveKey(
    ev: KeyEvent,
    request: QuestionRequest,
    ui: QuestionUi,
    question: AskQuestion,
  ): boolean {
    const count = question.options.length + 1;
    if (ev.name === "escape") {
      this.ui.set({ question: null });
      this.ui.controller.answerQuestion(request.id, { cancelled: true });
      return true;
    }
    if (ev.name === "up" || ev.name === "down") {
      const delta = ev.name === "up" ? -1 : 1;
      this.ui.set({ question: { ...ui, selected: (ui.selected + delta + count) % count } });
      return true;
    }
    // Left goes back to the question before, as it was answered; Right returns
    // to the next one once this one has an answer.
    if (ev.name === "left" && ui.index > 0) {
      this.ui.set({ question: moveToQuestion(ui, ui.index - 1) });
      return true;
    }
    if (
      ev.name === "right" &&
      ui.index + 1 < request.questions.length &&
      ui.answers[ui.index] !== undefined
    ) {
      this.ui.set({ question: moveToQuestion(ui, ui.index + 1) });
      return true;
    }
    return false;
  }

  /** A number picks a choice; Space ticks one where several may be chosen. True when the key did one. */
  private choiceKey(ev: KeyEvent, ui: QuestionUi, question: AskQuestion): boolean {
    const otherIndex = question.options.length;
    const count = otherIndex + 1;
    const digit = digitOf(ev);
    const space =
      (ev.name === "text" && ev.text === " ") || (ev.name === "space" && !ev.ctrl && !ev.alt);
    if (
      this.guard.blocks(ev, (digit !== null && digit <= count) || (space && question.multiSelect))
    )
      return true;
    if (digit !== null && digit <= count) {
      this.ui.set({ question: { ...ui, selected: digit - 1 } });
      return true;
    }
    if (space && question.multiSelect) {
      if (ui.selected === otherIndex && !ui.checked.includes(otherIndex)) {
        this.ui.set({ question: { ...ui, other: editorFromText(ui.otherText) } });
        return true;
      }
      const checked = ui.checked.includes(ui.selected)
        ? ui.checked.filter((index) => index !== ui.selected)
        : [...ui.checked, ui.selected];
      this.ui.set({ question: { ...ui, checked } });
      return true;
    }
    return false;
  }

  /** Enter: answers with what is chosen, or opens the field for an answer of the person's own. */
  private confirm(request: QuestionRequest, ui: QuestionUi, question: AskQuestion): void {
    const otherIndex = question.options.length;
    if (question.multiSelect) {
      const chosen = ui.checked.length > 0 ? [...ui.checked].sort((a, b) => a - b) : [ui.selected];
      if (chosen.includes(otherIndex) && !ui.otherText) {
        this.ui.set({ question: { ...ui, other: EMPTY_EDITOR } });
        return;
      }
      const labels = chosen.map((index) =>
        index === otherIndex ? ui.otherText : question.options[index]!.label,
      );
      this.answerQuestion(request, ui, labels.join(", "));
      return;
    }
    if (ui.selected === otherIndex) {
      this.ui.set({ question: { ...ui, other: editorFromText(ui.otherText) } });
      return;
    }
    this.answerQuestion(request, ui, question.options[ui.selected]!.label);
  }

  private answerQuestion(request: QuestionRequest, ui: QuestionUi, answer: string): void {
    const answers = [...ui.answers];
    answers[ui.index] = answer;
    const answered: QuestionUi = { ...ui, answers };
    if (ui.index + 1 < request.questions.length) {
      this.ui.set({ question: moveToQuestion(answered, ui.index + 1) });
      return;
    }
    this.ui.set({ question: null });
    // One answer per question, in the order they were asked: two questions
    // with the same wording keep their own answers.
    this.ui.controller.answerQuestion(request.id, {
      answers: request.questions.map((_, index) => answers[index] ?? ""),
    });
  }
}
