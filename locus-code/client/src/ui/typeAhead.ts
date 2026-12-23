// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * Keeps what the person was typing from answering a dialog that opened under
 * their hands.
 */
import type { KeyEvent } from "../input/keys";
import type { UiContext } from "./uiContext";

/**
 * A dialog that opens while the person is typing must not take those keys as
 * its answer. Keys that confirm (Enter, a number, Space on a choice) are
 * ignored for this long after the dialog opened, and after any key typed into
 * a dialog that has no use for it.
 */
export const DIALOG_GUARD_MS = 500;

/** A key reached the composer this recently: the person is typing. */
export const TYPING_WINDOW_MS = 1000;

export class TypeAhead {
  /** The dialog that has the keyboard, and until when its confirming keys wait. */
  private dialogId: string | null = null;
  private guardUntil = 0;

  constructor(private readonly ui: UiContext) {}

  /**
   * Notes the dialog that now has the keyboard. One that opens while the
   * person is typing keeps its confirming keys off for a moment: the Enter
   * that ends their sentence is not an answer to a question they have not
   * read. Pickers are opened by the person and are not guarded.
   * True when the keyboard went to another dialog, or back to the composer.
   */
  note(): boolean {
    const app = this.ui.app();
    const id = app.questions[0]?.id ?? app.permissions[0]?.id ?? null;
    if (id === this.dialogId) return false;
    this.dialogId = id;
    if (id === null) return true;
    const now = this.ui.now();
    this.guardUntil = now - this.ui.typedAt < TYPING_WINDOW_MS ? now + DIALOG_GUARD_MS : 0;
    return true;
  }

  /**
   * True when a key in a dialog must be ignored as type-ahead. `shortcut` is
   * set for text the dialog acts on (a number, Space on a choice). Any other
   * text is dropped and counts as typing, which holds Enter off a little
   * longer; a held-off Enter does not, so pressing it again gets through.
   */
  blocks(ev: KeyEvent, shortcut: boolean): boolean {
    const text = ev.name === "text" || (ev.name === "space" && !ev.ctrl && !ev.alt);
    const confirms = ev.name === "enter" || (text && shortcut);
    if (!text && !confirms) return false;
    const now = this.ui.now();
    const guarded = now < this.guardUntil || now - this.ui.typedAt < DIALOG_GUARD_MS;
    if (text && (guarded || !shortcut)) this.ui.typedAt = now;
    if (confirms && guarded) {
      this.ui.hint("Ignored: this opened while you were typing");
      return true;
    }
    return text && !shortcut;
  }
}
