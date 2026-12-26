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
import { EMPTY_EDITOR, insertText, isEmpty, moveDown } from "../input/buffer";
import type { KeyEvent } from "../input/keys";
import { runningAgents } from "../state/selectors";
import type { AppState, ToolItem } from "../state/types";
import type { AgentScroll } from "./agentsView";
import { Composer } from "./composerKeys";
import { PermissionKeys } from "./permissionKeys";
import { PickerKeys } from "./pickerKeys";
import { QuestionKeys } from "./questionKeys";
import {
  type AgentsUi,
  type Focus,
  type UiState,
  focusOf,
  permissionUiFor,
  questionUiFor,
} from "./state";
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
  /** How far the calls of the opened subagent scroll, as the view last laid them out. */
  private agentScroll: AgentScroll | null = null;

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

  /** How far the calls of the opened subagent scroll, from the view; `null` when none is open. */
  setAgentScroll(scroll: AgentScroll | null): void {
    this.agentScroll = scroll;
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

  /**
   * The opened subagent, moved one row or one page: back through its calls,
   * or on towards the newest. Rows its calls have gained since it was last
   * moved are under the place it holds, so they do not move what is read.
   */
  private scrolled(ui: AgentsUi, back: boolean, page: boolean): AgentsUi {
    const view = this.agentScroll;
    if (view === null) return { ...ui, scroll: Math.max(0, ui.scroll + (back ? 1 : -1)) };
    const grown = ui.scroll > 0 ? Math.max(0, view.total - (ui.total ?? view.total)) : 0;
    const step = page ? view.page : 1;
    const scroll = Math.max(0, Math.min(view.max, ui.scroll + grown + (back ? step : -step)));
    const place = { selected: ui.selected, open: true };
    return scroll === 0 ? { ...place, scroll } : { ...place, scroll, total: view.total };
  }

  /** Down from the end of the prompt moves onto the subagents. True when the key did. */
  private ontoAgents(ev: KeyEvent, agents: readonly ToolItem[]): boolean {
    const first = agents[0];
    const state = this.ui.state;
    const enters =
      ev.name === "down" &&
      !ev.ctrl &&
      !ev.alt &&
      first !== undefined &&
      state.menu === null &&
      state.history.index === null &&
      !moveDown(state.editor, this.ui.options.textWidth?.() ?? 80).moved;
    if (enters) this.ui.set({ agents: { selected: first.toolCallId, open: false, scroll: 0 } });
    return enters;
  }

  /**
   * The subagents under the input: Down from the end of the prompt moves onto
   * them, Up and Down choose one, Enter shows its calls, Esc goes back. Any
   * other key is the prompt's, and takes the keyboard back to it.
   */
  private agentsKey(ev: KeyEvent, app: AppState): boolean {
    const agents = runningAgents(app);
    const ui = this.ui.state.agents ?? null;
    const at = ui ? agents.findIndex((agent) => agent.toolCallId === ui.selected) : -1;
    if (ui === null || at < 0) {
      // The one pointed at has reported: the keyboard is the prompt's again.
      if (ui !== null) this.ui.set({ agents: null });
      return this.ontoAgents(ev, agents);
    }
    if (ev.name === "escape") {
      this.ui.set({
        agents: ui.open ? { selected: ui.selected, open: false, scroll: 0 } : null,
      });
      return true;
    }
    const pages = ev.name === "pageup" || ev.name === "pagedown";
    if (ui.open && (pages || ev.name === "up" || ev.name === "down")) {
      // Up goes back through its calls, Down towards the newest; a page with PgUp, PgDn or Shift.
      const back = ev.name === "up" || ev.name === "pageup";
      this.ui.set({ agents: this.scrolled(ui, back, pages || ev.shift) });
      return true;
    }
    if (ev.name === "up" || ev.name === "down") {
      const delta = ev.name === "up" ? -1 : 1;
      if (at + delta < 0) {
        this.ui.set({ agents: null });
      } else {
        const next = agents[Math.min(agents.length - 1, at + delta)]!;
        this.ui.set({ agents: { selected: next.toolCallId, open: false, scroll: 0 } });
      }
      return true;
    }
    if (ev.name === "enter") {
      if (!ui.open) this.ui.set({ agents: { selected: ui.selected, open: true, scroll: 0 } });
      return true;
    }
    this.ui.set({ agents: null });
    return false;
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
        if (this.agentsKey(ev, app)) return;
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
