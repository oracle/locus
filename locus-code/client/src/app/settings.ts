// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * The session's mode and model.
 */
import { modelShortName } from "../render/format";
import { currentModel, nextMode } from "../state/selectors";
import type { Context } from "./context";
import { messageOf } from "./support";

export class Settings {
  constructor(private readonly ctx: Context) {}

  cycleMode(): void {
    const next = nextMode(this.ctx.state);
    if (next) void this.setMode(next);
  }

  async setMode(modeId: string): Promise<void> {
    if (!this.ctx.sessionId) return;
    const previous = this.ctx.state.session.modeId;
    // Optimistic: the engine's current_mode_update corrects it if needed.
    this.ctx.dispatch({ type: "mode_changed", modeId });
    try {
      await this.ctx.require().setMode(this.ctx.sessionId, modeId);
    } catch (error) {
      this.ctx.dispatch({ type: "mode_changed", modeId: previous });
      this.ctx.dispatch({
        type: "add_error",
        message: `Could not switch to mode ${modeId}: ${messageOf(error)}`,
      });
    }
  }

  /** Changes how hard the model thinks. The engine says what now holds. */
  async setEffort(value: string): Promise<void> {
    if (!this.ctx.sessionId) return;
    try {
      const configOptions = await this.ctx
        .require()
        .setConfigOption(this.ctx.sessionId, "effort", value);
      this.ctx.dispatch({ type: "config_options", configOptions });
      await this.ctx.refreshStatus();
    } catch (error) {
      this.ctx.dispatch({
        type: "add_error",
        message: `Could not change the effort level: ${messageOf(error)}`,
      });
    }
  }

  /** Chooses the model that guesses the next message, or "off". The engine says what holds. */
  async setSuggestions(value: string): Promise<void> {
    if (!this.ctx.sessionId) return;
    try {
      const configOptions = await this.ctx
        .require()
        .setConfigOption(this.ctx.sessionId, "suggestions", value);
      this.ctx.dispatch({ type: "config_options", configOptions });
      await this.ctx.refreshStatus();
    } catch (error) {
      this.ctx.dispatch({
        type: "add_error",
        message: `Could not change the suggestions: ${messageOf(error)}`,
      });
    }
  }

  async setModel(value: string): Promise<void> {
    if (!this.ctx.sessionId) return;
    const option = this.ctx.state.session.configOptions.find((o) => o.id === "model");
    const wanted = value.toLowerCase();
    const choice = option?.choices.find(
      (c) =>
        c.value.toLowerCase() === wanted ||
        c.name.toLowerCase() === wanted ||
        modelShortName(c.value).toLowerCase() === wanted,
    );
    const target = choice?.value ?? value;
    try {
      const configOptions = await this.ctx
        .require()
        .setConfigOption(this.ctx.sessionId, option?.id ?? "model", target);
      this.ctx.dispatch({ type: "config_options", configOptions });
      this.ctx.dispatch({
        type: "add_notice",
        severity: "info",
        title: "Model",
        description: currentModel(this.ctx.state) || target,
      });
      // Whether the model can see pictures is part of the status.
      await this.ctx.refreshStatus();
    } catch (error) {
      this.ctx.dispatch({
        type: "add_error",
        message: `Could not switch to model ${target}: ${messageOf(error)}`,
      });
    }
  }
}
