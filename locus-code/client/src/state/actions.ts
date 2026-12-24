// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * Everything that can happen to the state: what the engine reports, what the
 * person does, and what the client itself decides.
 */

import type {
  PermissionRequest,
  PromptImage,
  QuestionRequest,
  RecentSession,
  Severity,
} from "./types";

export type Action =
  | {
      type: "agent_info";
      name: string;
      version: string;
      engine: string;
      sdk: string;
      image?: boolean;
    }
  | { type: "session_reset" }
  | { type: "client_closing"; now: number }
  | { type: "moved"; cwd: string }
  | { type: "replay_started" }
  | { type: "recent_sessions"; sessions: RecentSession[] }
  | {
      type: "session_opened";
      sessionId: string;
      modes: unknown;
      configOptions: unknown;
      meta: unknown;
      resumed: boolean;
      now: number;
    }
  | { type: "session_update"; update: unknown; now: number }
  | { type: "prompt_started"; text: string; now: number; echo?: boolean }
  | { type: "prompt_finished"; stopReason: string; error: string | null; now: number }
  | { type: "prompt_failed"; message: string; now: number }
  | { type: "cancel_requested" }
  | { type: "suggestion"; text: string }
  | { type: "permission_requested"; request: PermissionRequest }
  | { type: "permission_resolved"; id: string; feedback?: string | undefined; now?: number }
  | { type: "question_requested"; request: QuestionRequest }
  | { type: "question_resolved"; id: string }
  | { type: "queue_push"; text: string; shell: boolean; images?: PromptImage[] }
  | { type: "queue_shift" }
  | { type: "queue_pop" }
  | { type: "queue_take"; count: number; now: number }
  | { type: "mode_changed"; modeId: string }
  | { type: "config_options"; configOptions: unknown }
  | { type: "status"; status: unknown }
  | { type: "toggle_detail" }
  | { type: "add_notice"; severity: Severity; title: string; description?: string }
  | { type: "add_error"; message: string; detail?: string }
  | { type: "add_info"; title: string; rows?: [string, string][]; text?: string }
  | { type: "shell_started"; key: string; command: string }
  | {
      type: "shell_finished";
      key: string;
      output: string;
      exitCode: number | null;
      error: string | null;
    }
  | {
      type: "engine_exited";
      code: number | null;
      signal: string | null;
      stderr: string;
      now: number;
    };
