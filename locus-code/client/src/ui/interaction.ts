// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * Interface state and key handling, outside React: the composer, its menus,
 * and the dialogs that take its place. Keys come in as decoded events; the
 * controller is told what the user decided. The Ink component only subscribes
 * and draws.
 */
import type { Controller, PickerItem, PickerRequest, UiHooks } from "../app/controller";
import { CLIENT_COMMANDS } from "../app/commands";
import {
  attachedImages,
  backspace,
  composeMessage,
  deleteForward,
  deleteWordBackward,
  deleteWordBackwardAlnum,
  deleteWordForward,
  editorFromText,
  editorWithImages,
  EMPTY_EDITOR,
  imageLabels,
  insertImage,
  insertText,
  isEmpty,
  killToEnd,
  killToStart,
  moveDown,
  moveLeft,
  moveLineEnd,
  moveLineStart,
  moveRight,
  moveUp,
  moveWordLeft,
  moveWordRight,
  pasteText,
  yank,
  type EditorImage,
  type EditorState,
} from "../input/buffer";
import { historyNext, historyPrevious, NO_HISTORY, type HistoryCursor, type HistoryStore } from "../input/history";
import type { KeyEvent } from "../input/keys";
import { mentionAt, quoteMention } from "../input/mention";
import { formatBytes, PICTURES_PER_MESSAGE, type PictureReader } from "../input/pictures";
import { currentModel } from "../state/selectors";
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
  answers: Array<string | undefined>;
  /** The state each question was left in, by position. */
  saved: Array<QuestionChoice | undefined>;
}

export function newPermissionUi(id: string): PermissionUi {
  return { id, selected: 0, feedback: null, scroll: 0 };
}

export function newQuestionUi(id: string): QuestionUi {
  return { id, index: 0, selected: 0, checked: [], other: null, otherText: "", answers: [], saved: [] };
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

export interface UiState {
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
  placeholder: number;
  /** The client is leaving: the live area is taken off the screen. */
  closed: boolean;
}

export { mentionAt };

export type Focus = "picker" | "question" | "permission" | "composer";

export interface InteractionOptions {
  history: HistoryStore;
  now?: () => number;
  /** Width of the composer's text area, for vertical movement. */
  textWidth?: () => number;
  /** Writes raw bytes to the terminal (clipboard, clear screen). */
  write?: (data: string) => void;
  onExit?: () => void;
  /** Ctrl+Z: hand the terminal back to the shell and stop. */
  onSuspend?: () => void;
  setTimeout?: (fn: () => void, ms: number) => unknown;
  /** Debounce of `@` completion requests, in milliseconds. */
  fileDebounceMs?: number;
  /** Reads pictures from the clipboard and from dragged files; without it none can be attached. */
  pictures?: PictureReader;
}

const HINT_MS = 2000;
/** Pictures of the messages sent in this run are kept for the history, up to this much. */
const REMEMBERED_PICTURE_BYTES = 32 * 1024 * 1024;
/**
 * A dialog that opens while the person is typing must not take those keys as
 * its answer. Keys that confirm (Enter, a number, Space on a choice) are
 * ignored for this long after the dialog opened, and after any key typed into
 * a dialog that has no use for it.
 */
export const DIALOG_GUARD_MS = 500;
/** A key reached the composer this recently: the person is typing. */
export const TYPING_WINDOW_MS = 1000;
/** Rows a long dialog body moves per PageUp or PageDown. */
export const DIALOG_PAGE_ROWS = 10;
const CLEAR_SCREEN = "\u001b[2J\u001b[3J\u001b[H";
export const PLACEHOLDERS = [
  "Ask Locus Code to explain this codebase",
  "Ask Locus Code to fix a failing test",
  "Ask Locus Code to review your changes",
  "Ask Locus Code to write a script",
  "Ask Locus Code to find where something is defined",
];

/** Applies an editing key to a text buffer; null when the key is not an editing key. */
export function applyEditKey(editor: EditorState, ev: KeyEvent): EditorState | null {
  if (ev.name === "text") return insertText(editor, ev.text);
  if (ev.name === "space" && !ev.ctrl && !ev.alt) return insertText(editor, " ");
  const word = ev.ctrl || ev.alt;
  switch (ev.name) {
    case "left":
      return word ? moveWordLeft(editor) : moveLeft(editor);
    case "right":
      return word ? moveWordRight(editor) : moveRight(editor);
    case "home":
      return moveLineStart(editor);
    case "end":
      return moveLineEnd(editor);
    case "backspace":
      return word ? deleteWordBackwardAlnum(editor) : backspace(editor);
    case "delete":
      return word ? deleteWordForward(editor) : deleteForward(editor);
  }
  if (ev.alt && !ev.ctrl) {
    if (ev.name === "b") return moveWordLeft(editor);
    if (ev.name === "f") return moveWordRight(editor);
    if (ev.name === "d") return deleteWordForward(editor);
    return null;
  }
  if (ev.ctrl && !ev.alt) {
    switch (ev.name) {
      case "a":
        return moveLineStart(editor);
      case "e":
        return moveLineEnd(editor);
      case "b":
        return moveLeft(editor);
      case "f":
        return moveRight(editor);
      case "d":
        return deleteForward(editor);
      case "h":
        return backspace(editor);
      case "w":
        return deleteWordBackward(editor);
      case "k":
        return killToEnd(editor);
      case "u":
        return killToStart(editor);
      case "y":
        return yank(editor);
    }
  }
  return null;
}

/** Commands for the slash menu: the exact name first, then prefix matches, then substring matches. */
export function filterCommands(entries: readonly MenuEntry[], typed: string): MenuEntry[] {
  const needle = typed.toLowerCase();
  const exact = entries.filter((entry) => entry.value.toLowerCase() === needle);
  const starts = entries.filter((entry) => entry.value.toLowerCase() !== needle && entry.value.toLowerCase().startsWith(needle));
  const contains = entries.filter((entry) => !entry.value.toLowerCase().startsWith(needle) && entry.value.toLowerCase().includes(needle));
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
  return picker.request.items.filter((item) => `${item.label} ${item.detail}`.toLowerCase().includes(needle));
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

function digitOf(ev: KeyEvent): number | null {
  return ev.name === "text" && /^[1-9]$/.test(ev.text) ? Number(ev.text) : null;
}

export class Interaction {
  private state: UiState;
  private readonly listeners = new Set<() => void>();
  private readonly now: () => number;
  private readonly later: (fn: () => void, ms: number) => unknown;
  private lastCtrlC = 0;
  private fileTimer = 0;
  private menuClosedFor: string | null = null;
  private writer: ((data: string) => void) | null = null;
  private widthOverride: number | null = null;
  /** When a key last added to what is being typed; -Infinity when nothing is. */
  private typedAt = Number.NEGATIVE_INFINITY;
  /** The dialog that has the keyboard, and until when its confirming keys wait. */
  private dialogId: string | null = null;
  private guardUntil = 0;
  /** How far the body of the open dialog scrolls, as the view laid it out. */
  private bodyScroll = { max: 0, page: DIALOG_PAGE_ROWS };
  /** Pictures still being read from the clipboard or a file. */
  private picturesPending = 0;
  /** Enter was pressed while a picture was being read: send once it is in. */
  private submitWaiting = false;
  /** The pictures of messages sent in this run, by the text sent, for the history. */
  private readonly sentPictures = new Map<string, EditorImage[]>();
  /** The pictures of the draft that a walk through the history set aside. */
  private draftPictures: Pick<EditorState, "images" | "nextImage"> | null = null;

  constructor(
    private readonly controller: Controller,
    private readonly options: InteractionOptions,
  ) {
    this.now = options.now ?? Date.now;
    this.later = options.setTimeout ?? ((fn, ms) => setTimeout(fn, ms));
    this.state = {
      editor: EMPTY_EDITOR,
      shellMode: false,
      history: NO_HISTORY,
      menu: null,
      picker: null,
      permission: null,
      question: null,
      hint: null,
      redraw: 0,
      placeholder: Math.floor(this.now() / 1000) % PLACEHOLDERS.length,
      closed: false,
    };
    controller.setUi(this.hooks());
    controller.subscribe(() => this.noteDialog());
  }

  getState = (): UiState => this.state;

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  private set(patch: Partial<UiState>): void {
    this.state = { ...this.state, ...patch };
    for (const listener of [...this.listeners]) listener();
  }

  /** Takes the live area off the screen before the client exits. */
  close(): void {
    this.set({ closed: true, menu: null, picker: null });
  }

  /** The screen writer of the mounted view; it keeps the live area intact. */
  setWriter(writer: ((data: string) => void) | null): void {
    this.writer = writer;
  }

  /** Width of the composer's text area, as the view lays it out. */
  setTextWidth(width: number): void {
    this.widthOverride = width;
  }

  /** How far the open dialog's body scrolls and how many rows a page is, from the view. */
  setBodyScroll(max: number, page: number): void {
    this.bodyScroll = { max: Math.max(0, max), page: Math.max(1, page) };
  }

  private write(data: string): boolean {
    const writer = this.writer ?? this.options.write;
    if (!writer) return false;
    writer(data);
    return true;
  }

  private hooks(): UiHooks {
    return {
      openPicker: (request) => this.set({ picker: { request, filter: EMPTY_EDITOR, selected: Math.max(0, request.items.findIndex((item) => item.id === request.current)) } }),
      exit: () => this.options.onExit?.(),
      // OSC 52: the terminal puts the text on the system clipboard.
      copy: (text) => this.write(`\u001b]52;c;${Buffer.from(text, "utf8").toString("base64")}\u0007`),
      hint: (text) => this.hint(text),
      clearScreen: () => void this.write(CLEAR_SCREEN),
    };
  }

  hint(text: string): void {
    const until = this.now() + HINT_MS;
    this.set({ hint: { text, until } });
    this.later(() => {
      if (this.state.hint && this.state.hint.until <= this.now()) this.set({ hint: null });
    }, HINT_MS + 20);
  }

  /** Clears the screen and prints the whole transcript again at the current width. */
  redraw(): void {
    this.write(CLEAR_SCREEN);
    this.set({ redraw: this.state.redraw + 1 });
  }

  private app(): AppState {
    return this.controller.getState();
  }

  // Dialog state follows the head of each queue --------------------------------

  /** The permission dialog state for the request at the head of the queue. */
  permissionUi(request: PermissionRequest): PermissionUi {
    const current = this.state.permission;
    return current && current.id === request.id ? current : newPermissionUi(request.id);
  }

  questionUi(request: QuestionRequest): QuestionUi {
    const current = this.state.question;
    return withOpenField(current && current.id === request.id ? current : newQuestionUi(request.id), request);
  }

  // Type-ahead guard ----------------------------------------------------------

  /**
   * Notes the dialog that now has the keyboard. One that opens while the
   * person is typing keeps its confirming keys off for a moment: the Enter
   * that ends their sentence is not an answer to a question they have not
   * read. Pickers are opened by the person and are not guarded.
   */
  private noteDialog(): void {
    const app = this.app();
    const id = app.questions[0]?.id ?? app.permissions[0]?.id ?? null;
    if (id === this.dialogId) return;
    this.dialogId = id;
    this.bodyScroll = { max: 0, page: DIALOG_PAGE_ROWS };
    if (id === null) return;
    const now = this.now();
    this.guardUntil = now - this.typedAt < TYPING_WINDOW_MS ? now + DIALOG_GUARD_MS : 0;
  }

  /**
   * True when a key in a dialog must be ignored as type-ahead. `shortcut` is
   * set for text the dialog acts on (a number, Space on a choice). Any other
   * text is dropped and counts as typing, which holds Enter off a little
   * longer; a held-off Enter does not, so pressing it again gets through.
   */
  private typeAhead(ev: KeyEvent, shortcut: boolean): boolean {
    const text = ev.name === "text" || (ev.name === "space" && !ev.ctrl && !ev.alt);
    const confirms = ev.name === "enter" || (text && shortcut);
    if (!text && !confirms) return false;
    const now = this.now();
    const guarded = now < this.guardUntil || now - this.typedAt < DIALOG_GUARD_MS;
    if (text && (guarded || !shortcut)) this.typedAt = now;
    if (confirms && guarded) {
      this.hint("Ignored: this opened while you were typing");
      return true;
    }
    return text && !shortcut;
  }

  // Keys ------------------------------------------------------------------------

  handlePaste(text: string): void {
    const app = this.app();
    const focus = focusOf(app, this.state);
    if (focus === "composer") {
      this.typedAt = this.now();
      if (!this.state.shellMode && this.options.pictures) {
        // A terminal with nothing to paste as text (the clipboard holds a
        // picture) may send an empty paste: look for the picture.
        if (text === "") {
          void this.pasteClipboardPicture(true);
          return;
        }
        // A picture file dragged into the terminal arrives as its path.
        const dragged = this.options.pictures.dragged(text);
        if (dragged) {
          void this.attachFiles(dragged);
          return;
        }
      }
      // A pasted "!command" on an empty line is a shell command, as when typed.
      if (text.startsWith("!") && isEmpty(this.state.editor) && !this.state.shellMode) {
        this.set({ shellMode: true, menu: null });
        const rest = text.slice(1);
        if (rest !== "") this.setEditor(pasteText(this.state.editor, rest));
        return;
      }
      this.setEditor(pasteText(this.state.editor, text));
      return;
    }
    const flat = text.replace(/\s*\r?\n\s*/g, " ");
    if (focus === "picker" && this.state.picker) {
      this.set({ picker: { ...this.state.picker, filter: insertText(this.state.picker.filter, flat), selected: 0 } });
    } else if (focus === "permission") {
      const ui = this.permissionUi(app.permissions[0]!);
      if (ui.feedback) this.set({ permission: { ...ui, feedback: insertText(ui.feedback, flat) } });
    } else if (focus === "question") {
      const ui = this.questionUi(app.questions[0]!);
      if (ui.other) this.set({ question: { ...ui, other: insertText(ui.other, flat) } });
    }
  }

  handleKey(ev: KeyEvent): void {
    if (this.state.closed) return;
    this.noteDialog();
    const app = this.app();
    const focus = focusOf(app, this.state);

    if (ev.ctrl && !ev.alt && ev.name === "c") {
      this.handleCtrlC(focus);
      return;
    }
    if (ev.ctrl && !ev.alt && ev.name === "o") {
      this.controller.toggleDetail();
      return;
    }
    if (ev.ctrl && !ev.alt && ev.name === "l") {
      this.redraw();
      return;
    }
    if (ev.ctrl && !ev.alt && ev.name === "z") {
      this.options.onSuspend?.();
      return;
    }
    switch (focus) {
      case "picker":
        this.pickerKey(ev);
        return;
      case "question":
        this.questionKey(ev, app.questions[0]!);
        return;
      case "permission":
        this.permissionKey(ev, app.permissions[0]!);
        return;
      case "composer": {
        const before = this.state.editor.text;
        this.composerKey(ev, app);
        // Text was added or changed: the person is typing. Sending it is not.
        const after = this.state.editor.text;
        if (after !== before && after !== "") this.typedAt = this.now();
      }
    }
  }

  private handleCtrlC(focus: Focus): void {
    this.submitWaiting = false;
    if (focus === "composer" && (!isEmpty(this.state.editor) || this.state.shellMode)) {
      this.lastCtrlC = 0;
      this.menuClosedFor = null;
      this.set({ editor: { ...EMPTY_EDITOR, kill: this.state.editor.kill }, shellMode: false, menu: null, history: NO_HISTORY });
      return;
    }
    const now = this.now();
    if (this.lastCtrlC !== 0 && now - this.lastCtrlC <= HINT_MS) {
      this.options.onExit?.();
      return;
    }
    this.lastCtrlC = now;
    this.hint("Press Ctrl+C again to exit");
  }

  // Composer --------------------------------------------------------------------

  private textWidth(): number {
    return Math.max(10, this.widthOverride ?? this.options.textWidth?.() ?? 76);
  }

  private setEditor(editor: EditorState, extra: Partial<UiState> = {}): void {
    this.set({ editor, ...extra });
    this.refreshMenu();
  }

  private composerKey(ev: KeyEvent, app: AppState): void {
    const { editor, menu } = this.state;

    if (ev.name === "tab" && ev.shift) {
      this.controller.cycleMode();
      return;
    }
    if (ev.ctrl && !ev.alt && ev.name === "d" && isEmpty(editor)) {
      this.options.onExit?.();
      return;
    }
    // Enter was held for a picture still being read; any other key takes it back.
    if (this.submitWaiting && ev.name !== "enter") this.submitWaiting = false;
    // Ctrl+V, or Alt+V where the terminal keeps Ctrl+V for its own paste.
    if (ev.ctrl !== ev.alt && ev.name === "v") {
      void this.pasteClipboardPicture(false);
      return;
    }

    if (menu && menu.items.length > 0) {
      if (ev.name === "up" || ev.name === "down") {
        const delta = ev.name === "up" ? -1 : 1;
        const selected = (menu.selected + delta + menu.items.length) % menu.items.length;
        this.set({ menu: { ...menu, selected } });
        return;
      }
      if (ev.name === "tab" && !ev.shift) {
        this.acceptMenu(menu, false);
        return;
      }
      if (ev.name === "enter" && !ev.shift && !ev.alt) {
        this.acceptMenu(menu, true);
        return;
      }
      if (ev.name === "escape") {
        this.menuClosedFor = editor.text;
        this.set({ menu: null });
        return;
      }
    }

    if (ev.name === "escape") {
      if (app.turn.running) this.controller.cancel();
      else if (this.state.shellMode && isEmpty(editor)) this.set({ shellMode: false });
      return;
    }

    const newline = (ev.name === "enter" && (ev.shift || ev.alt)) || (ev.ctrl && !ev.alt && ev.name === "j");
    if (newline) {
      this.setEditor(insertText(editor, "\n"));
      return;
    }
    if (ev.name === "enter") {
      // A backslash right before the cursor continues the line.
      if (editor.cursor > 0 && editor.text[editor.cursor - 1] === "\\") {
        this.setEditor(insertText(backspace(editor), "\n"));
        return;
      }
      this.submit();
      return;
    }

    if (ev.name === "up") {
      if (isEmpty(editor) && app.queue.length > 0) {
        const queued = this.controller.popQueued();
        if (queued) this.setEditor(editorWithImages(queued.text, queued.images, editor), { shellMode: queued.shell });
        return;
      }
      const moved = moveUp(editor, this.textWidth());
      if (moved.moved) {
        this.set({ editor: moved.state });
        return;
      }
      this.walkHistory(-1);
      return;
    }
    if (ev.name === "down") {
      const moved = moveDown(editor, this.textWidth());
      if (moved.moved) {
        this.set({ editor: moved.state });
        return;
      }
      this.walkHistory(1);
      return;
    }

    if (ev.name === "text" && ev.text.startsWith("!") && isEmpty(editor) && !this.state.shellMode) {
      // "!" on an empty line switches to shell mode. Keys typed fast, or while
      // the client was busy, arrive as one chunk ("!ls -la"): the rest of the
      // chunk is the command.
      this.set({ shellMode: true, menu: null });
      const rest = ev.text.slice(1);
      if (rest !== "") this.setEditor(insertText(this.state.editor, rest));
      return;
    }
    if (ev.name === "backspace" && isEmpty(editor) && this.state.shellMode) {
      this.set({ shellMode: false });
      return;
    }

    const edited = applyEditKey(editor, ev);
    if (edited && edited !== editor) this.setEditor(edited);
  }

  private walkHistory(direction: -1 | 1): void {
    const entries = this.options.history.entries();
    const { editor, history, shellMode } = this.state;
    const current = shellMode ? `!${editor.text}` : editor.text;
    const step = direction === -1 ? historyPrevious(entries, history, current) : historyNext(entries, history);
    if (!step) return;
    const shell = step.text.startsWith("!");
    const text = shell ? step.text.slice(1) : step.text;
    // The draft keeps its pictures while the history is walked; an earlier
    // message shows with its own, when it was sent in this run. A label never
    // comes to mean a picture of another message.
    if (history.index === null) this.draftPictures = { images: editor.images, nextImage: editor.nextImage };
    let next: EditorState;
    if (step.cursor.index === null) {
      next = { ...editorFromText(text, editor), ...(this.draftPictures ?? { images: {}, nextImage: 1 }) };
      this.draftPictures = null;
    } else {
      const pictures = shell ? [] : (this.sentPictures.get(step.text) ?? []);
      next = editorWithImages(text, pictures, editor);
      if (!shell && pictures.length === 0 && imageLabels(text).length > 0) this.hint("The pictures of this message are no longer attached");
    }
    // Walking back lands on the first row so the next Up keeps walking.
    this.menuClosedFor = text;
    this.set({ editor: next, history: step.cursor, shellMode: shell, menu: null });
  }

  // Pictures --------------------------------------------------------------------

  /** Whether a picture can go into the message now; says why when it cannot. */
  private takesPictures(): boolean {
    const app = this.app();
    if (this.state.shellMode) {
      this.hint("A shell command takes no pictures");
      return false;
    }
    if (app.agent.image === false) {
      this.controller.dispatch({ type: "add_notice", severity: "warning", title: "Picture not attached", description: "This engine does not take pictures." });
      return false;
    }
    if (app.session.status.vision === false) {
      const model = currentModel(app) || "This model";
      this.controller.dispatch({
        type: "add_notice",
        severity: "warning",
        title: "Picture not attached",
        description: `${model} cannot see pictures. Choose another model with /model.`,
      });
      return false;
    }
    return true;
  }

  /** Puts a picture into the message at the cursor. False when the message is full. */
  private addPicture(picture: EditorImage): boolean {
    const { editor } = this.state;
    if (attachedImages(editor) >= PICTURES_PER_MESSAGE) {
      this.hint(`A message takes up to ${PICTURES_PER_MESSAGE} pictures`);
      return false;
    }
    this.typedAt = this.now();
    this.setEditor(insertImage(editor, picture));
    return true;
  }

  /** Runs a picture read; a message sent meanwhile waits for it. */
  private async reading(read: () => Promise<void>): Promise<void> {
    this.picturesPending += 1;
    try {
      await read();
    } catch {
      this.hint("Could not read the picture");
    } finally {
      this.picturesPending -= 1;
      if (this.picturesPending === 0 && this.submitWaiting) {
        this.submitWaiting = false;
        this.submit();
      }
    }
  }

  /** Ctrl+V: attaches the picture on the system clipboard. `quiet` says nothing when there is none. */
  private async pasteClipboardPicture(quiet: boolean): Promise<void> {
    const pictures = this.options.pictures;
    if (!pictures) {
      if (!quiet) this.hint("Pictures cannot be pasted here");
      return;
    }
    if (quiet) {
      if (this.state.shellMode || this.app().agent.image === false || this.app().session.status.vision === false) return;
    } else if (!this.takesPictures()) {
      return;
    }
    await this.reading(async () => {
      const read = await pictures.clipboard();
      if (this.state.closed) return;
      if (!read.ok) {
        if (!quiet) this.refused(read.message);
        return;
      }
      if (this.addPicture(read.picture)) this.hint(`Picture attached (${formatBytes(read.picture.bytes)})`);
    });
  }

  /** Picture files dragged into the terminal: each becomes a picture of the message. */
  private async attachFiles(paths: string[]): Promise<void> {
    const pictures = this.options.pictures;
    if (!pictures || !this.takesPictures()) return;
    await this.reading(async () => {
      let attached = 0;
      for (const path of paths) {
        const read = await pictures.file(path);
        if (this.state.closed) return;
        if (!read.ok) this.refused(read.message);
        else if (this.addPicture(read.picture)) attached += 1;
        else break;
      }
      if (attached > 0) this.hint(attached === 1 ? "Picture attached" : `${attached} pictures attached`);
    });
  }

  /** Says why a picture was not attached: briefly when there was none, on the record otherwise. */
  private refused(message: string): void {
    if (/^No picture\b/.test(message)) this.hint(message);
    else this.controller.dispatch({ type: "add_notice", severity: "warning", title: "Picture not attached", description: message });
  }

  private submit(): void {
    if (this.picturesPending > 0) {
      // The picture belongs to this message: it goes once the picture is in.
      this.submitWaiting = true;
      this.hint("Adding the picture…");
      return;
    }
    const { editor } = this.state;
    const composed = composeMessage(editor);
    let text = composed.text;
    let shell = this.state.shellMode;
    // What is sent decides, not how it was typed: a line that starts with "!"
    // is a shell command even when the mode switch never saw a lone "!".
    if (!shell && text.startsWith("!")) {
      shell = true;
      text = text.slice(1);
    }
    if (text.trim() === "") {
      if (shell && !this.state.shellMode) this.set({ editor: { ...EMPTY_EDITOR, kill: editor.kill, nextPaste: editor.nextPaste }, shellMode: true, menu: null });
      return;
    }
    // A shell command is words only.
    const images = shell ? [] : composed.images;
    const entry = shell ? `!${text}` : text;
    this.options.history.add(entry);
    this.rememberPictures(entry, images);
    this.menuClosedFor = null;
    this.typedAt = Number.NEGATIVE_INFINITY;
    this.draftPictures = null;
    this.controller.cancelFileRequests();
    this.set({
      editor: { ...EMPTY_EDITOR, kill: editor.kill, nextPaste: editor.nextPaste },
      shellMode: false,
      history: NO_HISTORY,
      menu: null,
      placeholder: (this.state.placeholder + 1) % PLACEHOLDERS.length,
    });
    this.controller.submit(text, { shell, images });
  }

  /** Keeps the pictures of a sent message for when the history brings it back, newest first, within a budget. */
  private rememberPictures(entry: string, images: EditorImage[]): void {
    this.sentPictures.delete(entry);
    if (images.length === 0) return;
    this.sentPictures.set(entry, images);
    let total = 0;
    for (const held of this.sentPictures.values()) for (const image of held) total += image.bytes;
    for (const [oldest, held] of this.sentPictures) {
      if (total <= REMEMBERED_PICTURE_BYTES || oldest === entry) break;
      for (const image of held) total -= image.bytes;
      this.sentPictures.delete(oldest);
    }
  }

  private acceptMenu(menu: MenuState, run: boolean): void {
    const entry = menu.items[menu.selected];
    if (!entry) return;
    const { editor } = this.state;
    if (menu.kind === "file") {
      const insert = `@${quoteMention(entry.value)} `;
      const text = editor.text.slice(0, menu.from) + insert + editor.text.slice(menu.to);
      this.controller.cancelFileRequests();
      this.menuClosedFor = text;
      this.set({ editor: { ...editor, text, cursor: menu.from + insert.length, goalColumn: null }, menu: null });
      return;
    }
    if (run && !entry.needsArgument) {
      this.set({ editor: editorFromText(`/${entry.value}`, editor), menu: null });
      this.submit();
      return;
    }
    const text = `/${entry.value} `;
    this.menuClosedFor = text;
    this.set({ editor: editorFromText(text, editor), menu: null });
  }

  /** Recomputes the menu from the composer text: `/` commands or `@` files. */
  private refreshMenu(): void {
    const { editor, shellMode } = this.state;
    const text = editor.text;
    if (this.menuClosedFor !== null && this.menuClosedFor !== text) this.menuClosedFor = null;
    if (shellMode || this.menuClosedFor === text) {
      if (this.state.menu) this.set({ menu: null });
      return;
    }
    const head = text.slice(0, editor.cursor);
    if (text.startsWith("/") && !/\s/.test(head)) {
      const items = filterCommands(commandEntries(this.app()), head.slice(1));
      const previous = this.state.menu?.kind === "slash" ? this.state.menu.items[this.state.menu.selected]?.value : undefined;
      // A name typed in full is what enter runs, whatever was highlighted before.
      const typedInFull = items[0]?.value.toLowerCase() === head.slice(1).toLowerCase();
      const selected = typedInFull ? 0 : Math.max(0, items.findIndex((item) => item.value === previous));
      this.set({ menu: items.length > 0 ? { kind: "slash", items, selected, from: 0, to: editor.cursor } : null });
      return;
    }
    const mention = mentionAt(text, editor.cursor);
    if (mention) {
      this.requestFiles(mention.from, mention.query);
      return;
    }
    this.controller.cancelFileRequests();
    if (this.state.menu) this.set({ menu: null });
  }

  private requestFiles(from: number, query: string): void {
    const ticket = (this.fileTimer += 1);
    const run = (): void => {
      if (ticket !== this.fileTimer) return;
      void this.controller.requestFiles(query).then((files) => {
        if (files === null || ticket !== this.fileTimer) return;
        const { editor } = this.state;
        const mention = mentionAt(editor.text, editor.cursor);
        if (!mention || mention.from !== from || mention.query !== query) return;
        const items = files.map((file) => ({ value: file, label: file, detail: "" }));
        this.set({ menu: items.length > 0 ? { kind: "file", items, selected: 0, from, to: editor.cursor } : null });
      });
    };
    const wait = this.options.fileDebounceMs ?? 80;
    if (wait <= 0) run();
    else this.later(run, wait);
  }

  // Picker ----------------------------------------------------------------------

  private pickerKey(ev: KeyEvent): void {
    const picker = this.state.picker;
    if (!picker) return;
    const matches = pickerMatches(picker);
    if (ev.name === "escape") {
      this.set({ picker: null });
      picker.request.onCancel?.();
      return;
    }
    if (ev.name === "enter") {
      const chosen = matches[picker.selected];
      if (!chosen) return;
      this.set({ picker: null });
      picker.request.onSelect(chosen.id);
      return;
    }
    if (ev.name === "up" || ev.name === "down") {
      if (matches.length === 0) return;
      const delta = ev.name === "up" ? -1 : 1;
      this.set({ picker: { ...picker, selected: (picker.selected + delta + matches.length) % matches.length } });
      return;
    }
    const filter = applyEditKey(picker.filter, ev);
    if (filter && filter !== picker.filter) {
      this.set({ picker: { ...picker, filter: { ...filter, text: filter.text.replace(/\n/g, " ") }, selected: 0 } });
    }
  }

  // Permission dialog -----------------------------------------------------------

  private permissionKey(ev: KeyEvent, request: PermissionRequest): void {
    const ui = this.permissionUi(request);
    const count = request.options.length;
    const option = request.options[ui.selected];

    if (ui.feedback) {
      if (ev.name === "escape") {
        // Back to the options; nothing is answered yet.
        this.set({ permission: { ...ui, feedback: null } });
        return;
      }
      if (ev.name === "enter" && !ev.shift && !ev.alt && option) {
        // With text the agent is told what to do instead and the turn goes
        // on; an empty entry declines and ends the turn.
        const feedback = ui.feedback.text.trim();
        this.set({ permission: null });
        this.controller.answerPermission(request.id, {
          outcome: { outcome: "selected", optionId: option.optionId },
          ...(feedback ? { _meta: { locus: { feedback } } } : {}),
        });
        return;
      }
      const edited = applyEditKey(ui.feedback, ev);
      if (edited && edited !== ui.feedback) this.set({ permission: { ...ui, feedback: edited } });
      return;
    }

    if (ev.name === "escape") {
      this.set({ permission: null });
      this.controller.answerPermission(request.id, { outcome: { outcome: "cancelled" } });
      return;
    }
    // A body taller than the dialog (a long diff, a plan) scrolls.
    const scrolls = ev.name === "pagedown" || ev.name === "pageup" || (ev.shift && (ev.name === "down" || ev.name === "up"));
    if (scrolls) {
      const forward = ev.name === "pagedown" || ev.name === "down";
      const scroll = Math.max(0, Math.min(this.bodyScroll.max, ui.scroll + (forward ? this.bodyScroll.page : -this.bodyScroll.page)));
      if (scroll !== ui.scroll) this.set({ permission: { ...ui, scroll } });
      return;
    }
    if (ev.name === "up" || ev.name === "down") {
      const delta = ev.name === "up" ? -1 : 1;
      this.set({ permission: { ...ui, selected: (ui.selected + delta + count) % count } });
      return;
    }
    const digit = digitOf(ev);
    if (this.typeAhead(ev, digit !== null && digit <= count)) return;
    if (digit !== null && digit <= count) {
      // A number picks the option. On "no, and say what to do instead" it
      // also opens the text entry: that choice is not complete without it.
      const picked = request.options[digit - 1]!;
      this.set({ permission: { ...ui, selected: digit - 1, feedback: takesFeedback(picked.kind) ? EMPTY_EDITOR : null } });
      return;
    }
    if (ev.name === "tab" && !ev.shift && option && option.kind.startsWith("reject")) {
      this.set({ permission: { ...ui, feedback: EMPTY_EDITOR } });
      return;
    }
    if (ev.name === "enter" && option) {
      if (takesFeedback(option.kind)) {
        this.set({ permission: { ...ui, feedback: EMPTY_EDITOR } });
        return;
      }
      this.set({ permission: null });
      this.controller.answerPermission(request.id, { outcome: { outcome: "selected", optionId: option.optionId } });
    }
  }

  // Question dialog -------------------------------------------------------------

  private questionKey(ev: KeyEvent, request: QuestionRequest): void {
    const ui = this.questionUi(request);
    const question = request.questions[ui.index];
    if (!question) return;
    const otherIndex = question.options.length;
    const count = otherIndex + 1;

    if (ui.other) {
      if (ev.name === "escape") {
        if (question.options.length === 0) {
          // The field is the whole question: leaving it leaves the question.
          this.set({ question: null });
          this.controller.answerQuestion(request.id, { cancelled: true });
          return;
        }
        this.set({ question: { ...ui, other: null } });
        return;
      }
      if (ev.name === "enter") {
        const text = ui.other.text.trim();
        if (question.multiSelect) {
          const checked = text ? [...new Set([...ui.checked, otherIndex])] : ui.checked.filter((index) => index !== otherIndex);
          this.set({ question: { ...ui, other: null, otherText: text, checked } });
        } else if (text) {
          this.answerQuestion(request, { ...ui, other: null, otherText: text }, text);
        }
        return;
      }
      const edited = applyEditKey(ui.other, ev);
      if (edited && edited !== ui.other) this.set({ question: { ...ui, other: edited } });
      return;
    }

    if (ev.name === "escape") {
      this.set({ question: null });
      this.controller.answerQuestion(request.id, { cancelled: true });
      return;
    }
    if (ev.name === "up" || ev.name === "down") {
      const delta = ev.name === "up" ? -1 : 1;
      this.set({ question: { ...ui, selected: (ui.selected + delta + count) % count } });
      return;
    }
    // Left goes back to the question before, as it was answered; Right returns
    // to the next one once this one has an answer.
    if (ev.name === "left" && ui.index > 0) {
      this.set({ question: moveToQuestion(ui, ui.index - 1) });
      return;
    }
    if (ev.name === "right" && ui.index + 1 < request.questions.length && ui.answers[ui.index] !== undefined) {
      this.set({ question: moveToQuestion(ui, ui.index + 1) });
      return;
    }
    const digit = digitOf(ev);
    const space = (ev.name === "text" && ev.text === " ") || (ev.name === "space" && !ev.ctrl && !ev.alt);
    if (this.typeAhead(ev, (digit !== null && digit <= count) || (space && question.multiSelect))) return;
    if (digit !== null && digit <= count) {
      this.set({ question: { ...ui, selected: digit - 1 } });
      return;
    }
    if (space && question.multiSelect) {
      if (ui.selected === otherIndex && !ui.checked.includes(otherIndex)) {
        this.set({ question: { ...ui, other: editorFromText(ui.otherText) } });
        return;
      }
      const checked = ui.checked.includes(ui.selected) ? ui.checked.filter((index) => index !== ui.selected) : [...ui.checked, ui.selected];
      this.set({ question: { ...ui, checked } });
      return;
    }
    if (ev.name !== "enter") return;

    if (question.multiSelect) {
      const chosen = ui.checked.length > 0 ? [...ui.checked].sort((a, b) => a - b) : [ui.selected];
      if (chosen.includes(otherIndex) && !ui.otherText) {
        this.set({ question: { ...ui, other: EMPTY_EDITOR } });
        return;
      }
      const labels = chosen.map((index) => (index === otherIndex ? ui.otherText : question.options[index]!.label));
      this.answerQuestion(request, ui, labels.join(", "));
      return;
    }
    if (ui.selected === otherIndex) {
      this.set({ question: { ...ui, other: editorFromText(ui.otherText) } });
      return;
    }
    this.answerQuestion(request, ui, question.options[ui.selected]!.label);
  }

  private answerQuestion(request: QuestionRequest, ui: QuestionUi, answer: string): void {
    const answers = [...ui.answers];
    answers[ui.index] = answer;
    const answered: QuestionUi = { ...ui, answers };
    if (ui.index + 1 < request.questions.length) {
      this.set({ question: moveToQuestion(answered, ui.index + 1) });
      return;
    }
    this.set({ question: null });
    // One answer per question, in the order they were asked: two questions
    // with the same wording keep their own answers.
    this.controller.answerQuestion(request.id, { answers: request.questions.map((_, index) => answers[index] ?? "") });
  }
}

/** Leaves the current question as it stands and shows another as it was left. */
function moveToQuestion(ui: QuestionUi, index: number): QuestionUi {
  const saved = [...ui.saved];
  saved[ui.index] = { selected: ui.selected, checked: ui.checked, otherText: ui.otherText };
  const next = saved[index] ?? { selected: 0, checked: [], otherText: "" };
  return { ...ui, index, selected: next.selected, checked: next.checked, other: null, otherText: next.otherText, answers: ui.answers, saved };
}
