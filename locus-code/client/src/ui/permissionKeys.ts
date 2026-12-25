// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * The keys of the permission dialog.
 */
import { EMPTY_EDITOR, type EditorState } from "../input/buffer";
import { type KeyEvent, digitOf } from "../input/keys";
import type { PermissionRequest } from "../state/types";
import { applyEditKey } from "./editKeys";
import { DIALOG_PAGE_ROWS, type PermissionUi, permissionUiFor, takesFeedback } from "./state";
import type { TypeAhead } from "./typeAhead";
import type { UiContext } from "./uiContext";

export class PermissionKeys {
  /** How far the body of the open dialog scrolls, as the view laid it out. */
  private bodyScroll = { max: 0, page: DIALOG_PAGE_ROWS };

  constructor(
    private readonly ui: UiContext,
    private readonly guard: TypeAhead,
  ) {}

  /** How far the open dialog's body scrolls and how many rows a page is, from the view. */
  setScroll(max: number, page: number): void {
    this.bodyScroll = { max: Math.max(0, max), page: Math.max(1, page) };
  }

  /** Another dialog has the keyboard: its body starts at the top. */
  resetScroll(): void {
    this.bodyScroll = { max: 0, page: DIALOG_PAGE_ROWS };
  }

  key(ev: KeyEvent, request: PermissionRequest): void {
    const ui = permissionUiFor(this.ui.state, request);
    const count = request.options.length;
    const option = request.options[ui.selected];

    if (ui.feedback) {
      this.fieldKey(ev, request, ui, ui.feedback);
      return;
    }

    if (ev.name === "escape") {
      this.ui.set({ permission: null });
      this.ui.controller.answerPermission(request.id, { outcome: { outcome: "cancelled" } });
      return;
    }
    if (this.scrollKey(ev, ui)) return;
    if (ev.name === "up" || ev.name === "down") {
      const delta = ev.name === "up" ? -1 : 1;
      this.ui.set({ permission: { ...ui, selected: (ui.selected + delta + count) % count } });
      return;
    }
    const digit = digitOf(ev);
    if (this.guard.blocks(ev, digit !== null && digit <= count)) return;
    if (digit !== null && digit <= count) {
      // A number picks the option. On "no, and say what to do instead" it
      // also opens the text entry: that choice is not complete without it.
      const picked = request.options[digit - 1]!;
      this.ui.set({
        permission: {
          ...ui,
          selected: digit - 1,
          feedback: takesFeedback(picked.kind) ? EMPTY_EDITOR : null,
        },
      });
      return;
    }
    if (ev.name === "tab" && !ev.shift && option?.kind.startsWith("reject")) {
      this.ui.set({ permission: { ...ui, feedback: EMPTY_EDITOR } });
      return;
    }
    if (ev.name === "enter" && option) {
      if (takesFeedback(option.kind)) {
        this.ui.set({ permission: { ...ui, feedback: EMPTY_EDITOR } });
        return;
      }
      this.ui.set({ permission: null });
      this.ui.controller.answerPermission(request.id, {
        outcome: { outcome: "selected", optionId: option.optionId },
      });
    }
  }

  /** A key while the text entry is open: what the agent should do instead. */
  private fieldKey(
    ev: KeyEvent,
    request: PermissionRequest,
    ui: PermissionUi,
    field: EditorState,
  ): void {
    const option = request.options[ui.selected];
    if (ev.name === "escape") {
      // Back to the options; nothing is answered yet.
      this.ui.set({ permission: { ...ui, feedback: null } });
      return;
    }
    if (ev.name === "enter" && !ev.shift && !ev.alt && option) {
      // With text the agent is told what to do instead and the turn goes
      // on; an empty entry declines and ends the turn.
      const feedback = field.text.trim();
      this.ui.set({ permission: null });
      this.ui.controller.answerPermission(request.id, {
        outcome: { outcome: "selected", optionId: option.optionId },
        ...(feedback ? { _meta: { locus: { feedback } } } : {}),
      });
      return;
    }
    const edited = applyEditKey(field, ev);
    if (edited && edited !== field) this.ui.set({ permission: { ...ui, feedback: edited } });
  }

  /** A body taller than the dialog (a long diff, a plan) scrolls. True when the key scrolled it. */
  private scrollKey(ev: KeyEvent, ui: PermissionUi): boolean {
    const scrolls =
      ev.name === "pagedown" ||
      ev.name === "pageup" ||
      (ev.shift && (ev.name === "down" || ev.name === "up"));
    if (scrolls) {
      const forward = ev.name === "pagedown" || ev.name === "down";
      const scroll = Math.max(
        0,
        Math.min(
          this.bodyScroll.max,
          ui.scroll + (forward ? this.bodyScroll.page : -this.bodyScroll.page),
        ),
      );
      if (scroll !== ui.scroll) this.ui.set({ permission: { ...ui, scroll } });
      return true;
    }
    return false;
  }
}
