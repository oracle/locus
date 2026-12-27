// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * The `/` commands the client runs itself. Any other goes to the engine as
 * a prompt.
 */
import { formatTokens, modelShortName } from "../render/format";
import {
  currentModel,
  effortOption,
  lastAssistantText,
  suggestionsOption,
} from "../state/selectors";
import type { Context } from "./context";
import { auditRows, costRows, helpRows, statusRows } from "./report";
import type { Sessions } from "./sessions";
import type { Settings } from "./settings";
import { messageOf } from "./support";
import type { Turns } from "./turns";

export class ClientCommands {
  constructor(
    private readonly ctx: Context,
    private readonly sessions: Sessions,
    private readonly turns: Turns,
    private readonly settings: Settings,
  ) {}

  /** Runs a client command. False when `name` is not one (it goes to the engine). */
  run(name: string, args: string): boolean {
    switch (name) {
      case "help":
        this.ctx.dispatch({
          type: "add_info",
          title: "Locus Code help",
          rows: helpRows(this.ctx.state.commands),
        });
        return true;
      case "exit":
      case "quit":
        this.ctx.ui.exit();
        return true;
      case "copy": {
        const text = lastAssistantText(this.ctx.state);
        if (!text)
          this.ctx.dispatch({ type: "add_notice", severity: "info", title: "Nothing to copy yet" });
        else if (this.ctx.ui.copy(text))
          this.ctx.dispatch({
            type: "add_notice",
            severity: "info",
            title: "Copied the last answer",
            description: `${text.length} characters`,
          });
        else
          this.ctx.dispatch({
            type: "add_notice",
            severity: "warning",
            title: "Could not reach the clipboard",
          });
        return true;
      }
    }
    if (this.ctx.state.phase === "crashed") return false;
    switch (name) {
      case "clear":
      case "new":
        void this.sessions.clearSession();
        return true;
      case "resume":
        if (args) void this.sessions.switchSession(args);
        else void this.sessions.pickSession();
        return true;
      case "model":
        if (args) void this.settings.setModel(args);
        else this.pickModel();
        return true;
      case "mode":
        if (args) void this.settings.setMode(args);
        else this.pickMode();
        return true;
      case "effort":
        // With a level, or on a model without the setting, the engine answers.
        if (args || effortOption(this.ctx.state) === undefined) return false;
        this.pickEffort();
        return true;
      case "suggest":
        // With a model or "off", or from an engine without the option, the engine answers.
        if (args || suggestionsOption(this.ctx.state) === undefined) return false;
        this.pickSuggestions();
        return true;
      case "status":
        void this.showStatus();
        return true;
      case "cost":
        void this.showCost();
        return true;
      case "audit":
        void this.showAudit();
        return true;
      case "compact":
        void this.compact(args);
        return true;
      default:
        return false;
    }
  }

  private pickModel(): void {
    const option = this.ctx.state.session.configOptions.find((o) => o.id === "model");
    this.ctx.ui.openPicker({
      title: "Select a model",
      empty: "This engine offers no model choice",
      current: option?.currentValue ?? null,
      items: (option?.choices ?? []).map((choice) => ({
        id: choice.value,
        label: choice.name === choice.value ? choice.value : `${choice.name}  ${choice.value}`,
        detail: choice.description,
      })),
      onSelect: (id) => void this.settings.setModel(id),
    });
  }

  private pickEffort(): void {
    const option = effortOption(this.ctx.state);
    const model = modelShortName(currentModel(this.ctx.state));
    this.ctx.ui.openPicker({
      title: model ? `Effort for ${model}` : "Select an effort level",
      empty: "This model has no effort setting",
      current: option?.currentValue ?? null,
      items: (option?.choices ?? []).map((choice) => ({
        id: choice.value,
        label: choice.name,
        detail: choice.description,
      })),
      onSelect: (id) => void this.settings.setEffort(id),
    });
  }

  private pickSuggestions(): void {
    const option = suggestionsOption(this.ctx.state);
    this.ctx.ui.openPicker({
      title: "Model that suggests your next message",
      empty: "This engine offers no suggestions",
      current: option?.currentValue ?? null,
      // The engine says what suggestions cost, in the option's description.
      ...(option?.description ? { note: option.description } : {}),
      items: (option?.choices ?? []).map((choice) => ({
        id: choice.value,
        label: choice.name,
        detail: choice.description,
      })),
      onSelect: (id) => void this.settings.setSuggestions(id),
    });
  }

  private pickMode(): void {
    this.ctx.ui.openPicker({
      title: "Select a mode",
      empty: "This engine offers no modes",
      current: this.ctx.state.session.modeId,
      items: this.ctx.state.session.modes.map((mode) => ({
        id: mode.id,
        label: mode.name,
        detail: mode.description,
      })),
      onSelect: (id) => void this.settings.setMode(id),
    });
  }

  private async showStatus(): Promise<void> {
    await this.ctx.refreshStatus();
    this.ctx.dispatch({
      type: "add_info",
      title: "Status",
      rows: statusRows(this.ctx.state, this.ctx.sessionId),
    });
  }

  private async showCost(): Promise<void> {
    await this.ctx.refreshStatus();
    this.ctx.dispatch({
      type: "add_info",
      title: "Session cost",
      rows: costRows(this.ctx.state.usage, this.ctx.state.session.status.budget),
    });
  }

  private async showAudit(): Promise<void> {
    if (!this.ctx.sessionId) return;
    try {
      const audit = await this.ctx.require().audit(this.ctx.sessionId);
      if (!audit) {
        this.ctx.dispatch({
          type: "add_notice",
          severity: "warning",
          title: "Audit",
          description: "this engine keeps no audit log",
        });
        return;
      }
      this.ctx.dispatch({
        type: "add_info",
        title: "Audit log",
        rows: auditRows(audit),
      });
    } catch (error) {
      this.ctx.dispatch({ type: "add_error", message: `Audit failed: ${messageOf(error)}` });
    }
  }

  private async compact(instructions: string): Promise<void> {
    if (!this.ctx.sessionId) return;
    if (this.ctx.state.turn.running) {
      this.ctx.ui.hint("Wait for the turn to end before compacting");
      return;
    }
    this.turns.compacting = true;
    try {
      const result = await this.ctx
        .require()
        .compact(this.ctx.sessionId, instructions || undefined)
        .finally(() => {
          this.turns.compacting = false;
        });
      if (!result) {
        // No extension: the engine may still offer it as a command.
        void this.turns.sendPrompt(instructions ? `/compact ${instructions}` : "/compact");
        return;
      }
      if (!result.compacted) {
        this.ctx.dispatch({
          type: "add_notice",
          severity: "info",
          title: "Nothing to compact",
          description: result.reason ?? "",
        });
        return;
      }
      const before = result.before === null ? "?" : formatTokens(result.before);
      const after = result.after === null ? "?" : formatTokens(result.after);
      this.ctx.dispatch({
        type: "add_notice",
        severity: "info",
        title: "Compacted the conversation",
        description: `${before} → ${after} tokens`,
      });
      await this.ctx.refreshStatus();
    } catch (error) {
      this.ctx.dispatch({ type: "add_error", message: `Compaction failed: ${messageOf(error)}` });
    } finally {
      // What was typed, or asked for by the engine, while it ran.
      this.turns.drainQueue();
    }
  }
}
