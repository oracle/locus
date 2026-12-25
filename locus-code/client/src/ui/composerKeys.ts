// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * The composer: the line being written, its keys, and what Enter sends.
 */
import {
  EMPTY_EDITOR,
  type EditorState,
  backspace,
  composeMessage,
  editorFromText,
  editorWithImages,
  insertText,
  isEmpty,
  moveDown,
  moveUp,
  pasteText,
} from "../input/buffer";
import { NO_HISTORY } from "../input/history";
import type { KeyEvent } from "../input/keys";
import type { AppState } from "../state/types";
import { ComposerMenu } from "./composerMenu";
import { applyEditKey } from "./editKeys";
import { PictureInput } from "./pictureInput";
import { PromptHistory } from "./promptHistory";
import { type MenuState, promptOffer, type UiState } from "./state";
import type { UiContext } from "./uiContext";

export class Composer {
  private readonly menu: ComposerMenu;
  private readonly history: PromptHistory;
  private readonly pictures: PictureInput;
  private widthOverride: number | null = null;

  constructor(private readonly ui: UiContext) {
    this.menu = new ComposerMenu(ui);
    this.history = new PromptHistory(ui);
    this.pictures = new PictureInput(
      ui,
      (editor) => {
        this.setEditor(editor);
      },
      () => {
        this.submit();
      },
    );
  }

  /** Width of the composer's text area, as the view lays it out. */
  setTextWidth(width: number): void {
    this.widthOverride = width;
  }

  /** Takes back an Enter that was waiting for a picture. */
  stopWaiting(): void {
    this.pictures.stopWaiting();
  }

  /** Empties the line and leaves shell mode. */
  clear(): void {
    this.menu.keepClosedFor(null);
    this.ui.set({
      editor: { ...EMPTY_EDITOR, kill: this.ui.state.editor.kill },
      shellMode: false,
      menu: null,
      history: NO_HISTORY,
    });
  }

  paste(text: string): void {
    this.ui.typedAt = this.ui.now();
    if (!this.ui.state.shellMode && this.ui.options.pictures) {
      // A terminal with nothing to paste as text (the clipboard holds a
      // picture) may send an empty paste: look for the picture.
      if (text === "") {
        void this.pictures.pasteClipboardPicture(true);
        return;
      }
      // A picture file dragged into the terminal arrives as its path.
      const dragged = this.ui.options.pictures.dragged(text);
      if (dragged) {
        void this.pictures.attachFiles(dragged);
        return;
      }
    }
    // A pasted "!command" on an empty line is a shell command, as when typed.
    if (text.startsWith("!") && isEmpty(this.ui.state.editor) && !this.ui.state.shellMode) {
      this.ui.set({ shellMode: true, menu: null });
      const rest = text.slice(1);
      if (rest !== "") this.setEditor(pasteText(this.ui.state.editor, rest));
      return;
    }
    this.setEditor(pasteText(this.ui.state.editor, text));
  }

  key(ev: KeyEvent, app: AppState): void {
    if (this.sessionKey(ev)) return;
    if (this.menuKey(ev)) return;
    if (this.exampleKey(ev, app)) return;
    if (this.lineKey(ev, app)) return;
    if (this.arrowKey(ev, app)) return;
    if (this.shellModeKey(ev)) return;
    const { editor } = this.ui.state;
    const edited = applyEditKey(editor, ev);
    if (edited && edited !== editor) this.setEditor(edited);
  }

  /** Keys that are not about the text: the mode, leaving, a picture from the clipboard. */
  private sessionKey(ev: KeyEvent): boolean {
    const { editor } = this.ui.state;
    if (ev.name === "tab" && ev.shift) {
      this.ui.controller.cycleMode();
      return true;
    }
    if (ev.ctrl && !ev.alt && ev.name === "d" && isEmpty(editor)) {
      this.ui.options.onExit?.();
      return true;
    }
    // Enter was held for a picture still being read; any other key takes it back.
    if (ev.name !== "enter") this.pictures.stopWaiting();
    // Ctrl+V, or Alt+V where the terminal keeps Ctrl+V for its own paste.
    if (ev.ctrl !== ev.alt && ev.name === "v") {
      void this.pictures.pasteClipboardPicture(false);
      return true;
    }
    return false;
  }

  /**
   * Tab or → on an empty prompt: the guess or the example it shows becomes the
   * message, to send or to change. Nothing is sent by itself.
   */
  private exampleKey(ev: KeyEvent, app: AppState): boolean {
    if ((ev.name !== "tab" && ev.name !== "right") || ev.shift || ev.ctrl || ev.alt) return false;
    const { editor, shellMode } = this.ui.state;
    if (!isEmpty(editor) || shellMode || app.phase === "crashed") return false;
    this.setEditor(editorFromText(promptOffer(app, this.ui.state).text, editor));
    return true;
  }

  /** Keys the open menu takes before the line does. */
  private menuKey(ev: KeyEvent): boolean {
    const { editor, menu } = this.ui.state;
    if (menu && menu.items.length > 0) {
      if (ev.name === "up" || ev.name === "down") {
        const delta = ev.name === "up" ? -1 : 1;
        const selected = (menu.selected + delta + menu.items.length) % menu.items.length;
        this.ui.set({ menu: { ...menu, selected } });
        return true;
      }
      if (ev.name === "tab" && !ev.shift) {
        this.acceptMenu(menu, false);
        return true;
      }
      if (ev.name === "enter" && !ev.shift && !ev.alt) {
        this.acceptMenu(menu, true);
        return true;
      }
      if (ev.name === "escape") {
        this.menu.keepClosedFor(editor.text);
        this.ui.set({ menu: null });
        return true;
      }
    }
    return false;
  }

  /** Escape, a new line, and Enter. */
  private lineKey(ev: KeyEvent, app: AppState): boolean {
    const { editor } = this.ui.state;
    if (ev.name === "escape") {
      if (app.turn.running) this.ui.controller.cancel();
      else if (this.ui.state.shellMode && isEmpty(editor)) this.ui.set({ shellMode: false });
      return true;
    }

    const newline =
      (ev.name === "enter" && (ev.shift || ev.alt)) || (ev.ctrl && !ev.alt && ev.name === "j");
    if (newline) {
      this.setEditor(insertText(editor, "\n"));
      return true;
    }
    if (ev.name === "enter") {
      // A backslash right before the cursor continues the line.
      if (editor.cursor > 0 && editor.text[editor.cursor - 1] === "\\") {
        this.setEditor(insertText(backspace(editor), "\n"));
        return true;
      }
      this.submit();
      return true;
    }
    return false;
  }

  /** Up and Down: within the text first, then through the queue and the history. */
  private arrowKey(ev: KeyEvent, app: AppState): boolean {
    const { editor } = this.ui.state;
    if (ev.name === "up") {
      if (isEmpty(editor) && app.queue.length > 0) {
        const queued = this.ui.controller.popQueued();
        if (queued)
          this.setEditor(editorWithImages(queued.text, queued.images, editor), {
            shellMode: queued.shell,
          });
        return true;
      }
      const moved = moveUp(editor, this.textWidth());
      if (moved.moved) {
        this.ui.set({ editor: moved.state });
        return true;
      }
      this.walkHistory(-1);
      return true;
    }
    if (ev.name === "down") {
      const moved = moveDown(editor, this.textWidth());
      if (moved.moved) {
        this.ui.set({ editor: moved.state });
        return true;
      }
      this.walkHistory(1);
      return true;
    }
    return false;
  }

  /** Into shell mode with `!` on an empty line, and out of it with Backspace. */
  private shellModeKey(ev: KeyEvent): boolean {
    const { editor } = this.ui.state;
    if (
      ev.name === "text" &&
      ev.text.startsWith("!") &&
      isEmpty(editor) &&
      !this.ui.state.shellMode
    ) {
      // "!" on an empty line switches to shell mode. Keys typed fast, or while
      // the client was busy, arrive as one chunk ("!ls -la"): the rest of the
      // chunk is the command.
      this.ui.set({ shellMode: true, menu: null });
      const rest = ev.text.slice(1);
      if (rest !== "") this.setEditor(insertText(this.ui.state.editor, rest));
      return true;
    }
    if (ev.name === "backspace" && isEmpty(editor) && this.ui.state.shellMode) {
      this.ui.set({ shellMode: false });
      return true;
    }
    return false;
  }

  private textWidth(): number {
    return Math.max(10, this.widthOverride ?? this.ui.options.textWidth?.() ?? 76);
  }

  private setEditor(editor: EditorState, extra: Partial<UiState> = {}): void {
    this.ui.set({ editor, ...extra });
    this.menu.refresh();
  }

  private acceptMenu(menu: MenuState, run: boolean): void {
    if (this.menu.accept(menu, run)) this.submit();
  }

  private walkHistory(direction: -1 | 1): void {
    const text = this.history.walk(direction);
    // A line the history brought back does not open the menu.
    if (text !== null) this.menu.keepClosedFor(text);
  }

  private submit(): void {
    if (this.pictures.holdSubmit()) return;
    const { editor } = this.ui.state;
    const composed = composeMessage(editor);
    let text = composed.text;
    let shell = this.ui.state.shellMode;
    // What is sent decides, not how it was typed: a line that starts with "!"
    // is a shell command even when the mode switch never saw a lone "!".
    if (!shell && text.startsWith("!")) {
      shell = true;
      text = text.slice(1);
    }
    if (text.trim() === "") {
      if (shell && !this.ui.state.shellMode)
        this.ui.set({
          editor: { ...EMPTY_EDITOR, kill: editor.kill, nextPaste: editor.nextPaste },
          shellMode: true,
          menu: null,
        });
      return;
    }
    // A shell command is words only.
    const images = shell ? [] : composed.images;
    const entry = shell ? `!${text}` : text;
    this.ui.options.history.add(entry);
    this.history.remember(entry, images);
    this.menu.keepClosedFor(null);
    this.ui.typedAt = Number.NEGATIVE_INFINITY;
    this.history.dropDraft();
    this.ui.controller.cancelFileRequests();
    this.ui.set({
      editor: { ...EMPTY_EDITOR, kill: editor.kill, nextPaste: editor.nextPaste },
      shellMode: false,
      history: NO_HISTORY,
      menu: null,
      // The next example after each message; read modulo the list shown.
      placeholder: this.ui.state.placeholder + 1,
    });
    this.ui.controller.submit(text, { shell, images });
  }
}
