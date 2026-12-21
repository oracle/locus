// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * The menu under the composer: the `/` commands, and the files after `@`.
 */
import { editorFromText } from "../input/buffer";
import { mentionAt, quoteMention } from "../input/mention";
import { type MenuState, commandEntries, filterCommands } from "./state";
import type { UiContext } from "./uiContext";

export class ComposerMenu {
  /** The line the menu was closed on: it stays closed until the line changes. */
  private closedFor: string | null = null;
  private fileTimer = 0;

  constructor(private readonly ui: UiContext) {}

  /** Keeps the menu closed while the line reads `text`; null lets it open again. */
  keepClosedFor(text: string | null): void {
    this.closedFor = text;
  }

  /**
   * Takes the highlighted entry into the line. True when it is a command to
   * run as it stands: the caller sends it.
   */
  accept(menu: MenuState, run: boolean): boolean {
    const entry = menu.items[menu.selected];
    if (!entry) return false;
    const { editor } = this.ui.state;
    if (menu.kind === "file") {
      const insert = `@${quoteMention(entry.value)} `;
      const text = editor.text.slice(0, menu.from) + insert + editor.text.slice(menu.to);
      this.ui.controller.cancelFileRequests();
      this.closedFor = text;
      this.ui.set({
        editor: { ...editor, text, cursor: menu.from + insert.length, goalColumn: null },
        menu: null,
      });
      return false;
    }
    if (run && !entry.needsArgument) {
      this.ui.set({ editor: editorFromText(`/${entry.value}`, editor), menu: null });
      return true;
    }
    const text = `/${entry.value} `;
    this.closedFor = text;
    this.ui.set({ editor: editorFromText(text, editor), menu: null });
    return false;
  }

  /** Recomputes the menu from the composer text: `/` commands or `@` files. */
  refresh(): void {
    const { editor, shellMode } = this.ui.state;
    const text = editor.text;
    if (this.closedFor !== null && this.closedFor !== text) this.closedFor = null;
    if (shellMode || this.closedFor === text) {
      if (this.ui.state.menu) this.ui.set({ menu: null });
      return;
    }
    const head = text.slice(0, editor.cursor);
    if (text.startsWith("/") && !/\s/.test(head)) {
      const items = filterCommands(commandEntries(this.ui.app()), head.slice(1));
      const previous =
        this.ui.state.menu?.kind === "slash"
          ? this.ui.state.menu.items[this.ui.state.menu.selected]?.value
          : undefined;
      // A name typed in full is what enter runs, whatever was highlighted before.
      const typedInFull = items[0]?.value.toLowerCase() === head.slice(1).toLowerCase();
      const selected = typedInFull
        ? 0
        : Math.max(
            0,
            items.findIndex((item) => item.value === previous),
          );
      this.ui.set({
        menu:
          items.length > 0 ? { kind: "slash", items, selected, from: 0, to: editor.cursor } : null,
      });
      return;
    }
    const mention = mentionAt(text, editor.cursor);
    if (mention) {
      this.requestFiles(mention.from, mention.query);
      return;
    }
    this.ui.controller.cancelFileRequests();
    if (this.ui.state.menu) this.ui.set({ menu: null });
  }

  private requestFiles(from: number, query: string): void {
    const ticket = (this.fileTimer += 1);
    const run = (): void => {
      if (ticket !== this.fileTimer) return;
      void this.ui.controller.requestFiles(query).then((files) => {
        if (files === null || ticket !== this.fileTimer) return;
        const { editor } = this.ui.state;
        const mention = mentionAt(editor.text, editor.cursor);
        if (mention?.from !== from || mention.query !== query) return;
        const items = files.map((file) => ({ value: file, label: file, detail: "" }));
        this.ui.set({
          menu:
            items.length > 0 ? { kind: "file", items, selected: 0, from, to: editor.cursor } : null,
        });
      });
    };
    const wait = this.ui.options.fileDebounceMs ?? 80;
    if (wait <= 0) run();
    else this.ui.later(run, wait);
  }
}
