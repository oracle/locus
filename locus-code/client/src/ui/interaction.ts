// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * Interface state and key handling, outside React: the composer, its menus,
 * and the dialogs that take its place. Keys come in as decoded events; the
 * controller is told what the user decided. The Ink component only subscribes
 * and draws.
 *
 * It is a front for its parts: whichever of the composer, the picker and the
 * two dialogs has the keyboard gets the key.
 */
import type { Controller } from "../app/controller";
import type { UiHooks } from "../app/types";
import { EMPTY_EDITOR, insertText, isEmpty } from "../input/buffer";
import type { KeyEvent } from "../input/keys";
import { Composer } from "./composerKeys";
import { PermissionKeys } from "./permissionKeys";
import { PickerKeys } from "./pickerKeys";
import { QuestionKeys } from "./questionKeys";
import { type Focus, type UiState, focusOf, permissionUiFor, questionUiFor } from "./state";
import { TypeAhead } from "./typeAhead";
import { HINT_MS, type InteractionOptions, UiContext } from "./uiContext";

const CLEAR_SCREEN = "\u001b[2J\u001b[3J\u001b[H";

export class Interaction {
  private readonly ui: UiContext;
  private readonly guard: TypeAhead;
  private readonly composer: Composer;
  private readonly picker: PickerKeys;
  private readonly permission: PermissionKeys;
  private readonly question: QuestionKeys;
  private lastCtrlC = 0;

  constructor(controller: Controller, options: InteractionOptions) {
    this.ui = new UiContext(controller, options);
    this.guard = new TypeAhead(this.ui);
    this.composer = new Composer(this.ui);
    this.picker = new PickerKeys(this.ui);
    this.permission = new PermissionKeys(this.ui, this.guard);
    this.question = new QuestionKeys(this.ui, this.guard);
    controller.setUi(this.hooks());
    controller.subscribe(() => {
      this.noteDialog();
    });
  }

  getState = (): UiState => this.ui.getState();

  subscribe = (listener: () => void): (() => void) => this.ui.subscribe(listener);

  /** Takes the live area off the screen before the client exits. */
  close(): void {
    this.ui.set({ closed: true, menu: null, picker: null });
  }

  /** The screen writer of the mounted view; it keeps the live area intact. */
  setWriter(writer: ((data: string) => void) | null): void {
    this.ui.setWriter(writer);
  }

  /** Width of the composer's text area, as the view lays it out. */
  setTextWidth(width: number): void {
    this.composer.setTextWidth(width);
  }

  /** How far the open dialog's body scrolls and how many rows a page is, from the view. */
  setBodyScroll(max: number, page: number): void {
    this.permission.setScroll(max, page);
  }

  private hooks(): UiHooks {
    return {
      openPicker: (request) => {
        this.ui.set({
          picker: {
            request,
            filter: EMPTY_EDITOR,
            selected: Math.max(
              0,
              request.items.findIndex((item) => item.id === request.current),
            ),
          },
        });
      },
      exit: () => this.ui.options.onExit?.(),
      // OSC 52: the terminal puts the text on the system clipboard.
      copy: (text) =>
        this.ui.write(`\u001b]52;c;${Buffer.from(text, "utf8").toString("base64")}\u0007`),
      hint: (text) => {
        this.ui.hint(text);
      },
      clearScreen: () => void this.ui.write(CLEAR_SCREEN),
    };
  }

  hint(text: string): void {
    this.ui.hint(text);
  }

  /** Clears the screen and prints the whole transcript again at the current width. */
  redraw(): void {
    this.ui.write(CLEAR_SCREEN);
    this.ui.set({ redraw: this.ui.state.redraw + 1 });
  }

  /** Notes which dialog has the keyboard now; a new one starts unscrolled. */
  private noteDialog(): void {
    if (this.guard.note()) this.permission.resetScroll();
  }

  // Keys ------------------------------------------------------------------------

  handlePaste(text: string): void {
    const app = this.ui.app();
    const focus = focusOf(app, this.ui.state);
    if (focus === "composer") {
      this.composer.paste(text);
      return;
    }
    const flat = text.replace(/\s*\r?\n\s*/g, " ");
    if (focus === "picker" && this.ui.state.picker) {
      this.ui.set({
        picker: {
          ...this.ui.state.picker,
          filter: insertText(this.ui.state.picker.filter, flat),
          selected: 0,
        },
      });
    } else if (focus === "permission") {
      const ui = permissionUiFor(this.ui.state, app.permissions[0]!);
      if (ui.feedback)
        this.ui.set({ permission: { ...ui, feedback: insertText(ui.feedback, flat) } });
    } else if (focus === "question") {
      const ui = questionUiFor(this.ui.state, app.questions[0]!);
      if (ui.other) this.ui.set({ question: { ...ui, other: insertText(ui.other, flat) } });
    }
  }

  handleKey(ev: KeyEvent): void {
    if (this.ui.state.closed) return;
    this.noteDialog();
    const app = this.ui.app();
    const focus = focusOf(app, this.ui.state);

    if (ev.ctrl && !ev.alt && ev.name === "c") {
      this.handleCtrlC(focus);
      return;
    }
    if (ev.ctrl && !ev.alt && ev.name === "o") {
      this.ui.controller.toggleDetail();
      return;
    }
    if (ev.ctrl && !ev.alt && ev.name === "l") {
      this.redraw();
      return;
    }
    if (ev.ctrl && !ev.alt && ev.name === "z") {
      this.ui.options.onSuspend?.();
      return;
    }
    switch (focus) {
      case "picker":
        this.picker.key(ev);
        return;
      case "question":
        this.question.key(ev, app.questions[0]!);
        return;
      case "permission":
        this.permission.key(ev, app.permissions[0]!);
        return;
      case "composer": {
        const before = this.ui.state.editor.text;
        this.composer.key(ev, app);
        // Text was added or changed: the person is typing. Sending it is not.
        const after = this.ui.state.editor.text;
        if (after !== before && after !== "") this.ui.typedAt = this.ui.now();
      }
    }
  }

  private handleCtrlC(focus: Focus): void {
    this.composer.stopWaiting();
    if (focus === "composer" && (!isEmpty(this.ui.state.editor) || this.ui.state.shellMode)) {
      this.lastCtrlC = 0;
      this.composer.clear();
      return;
    }
    const now = this.ui.now();
    if (this.lastCtrlC !== 0 && now - this.lastCtrlC <= HINT_MS) {
      this.ui.options.onExit?.();
      return;
    }
    this.lastCtrlC = now;
    this.ui.hint("Press Ctrl+C again to exit");
  }
}
