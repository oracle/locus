// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * What the engine is waiting on the person for: permission requests and
 * questions. Each stays open until the interface answers it, or until the
 * turn it belongs to is stopped.
 */
import type { PermissionReply } from "../acp/connection";
import {
  arr,
  bool,
  isRecord,
  locusMeta,
  str,
  type AskQuestion,
  type AskUserResult,
  type Json,
} from "../acp/types";
import { parseToolContent } from "../state/parse";
import type { PermissionRequest, QuestionRequest } from "../state/types";
import type { Context } from "./context";

export class Dialogs {
  private readonly permissionResolvers = new Map<string, (reply: PermissionReply) => void>();
  private readonly questionResolvers = new Map<string, (result: AskUserResult) => void>();

  constructor(private readonly ctx: Context) {}

  permissionRequested(params: Json): Promise<PermissionReply> {
    const toolCall = isRecord(params["toolCall"]) ? params["toolCall"] : {};
    const meta = locusMeta(toolCall);
    const options = arr(params["options"]).flatMap((option) => {
      if (!isRecord(option)) return [];
      const optionId = str(option["optionId"]);
      if (!optionId) return [];
      return [{ optionId, name: str(option["name"]) ?? optionId, kind: str(option["kind"]) ?? "" }];
    });
    if (options.length === 0) return Promise.resolve({ outcome: { outcome: "cancelled" } });
    const id = this.ctx.nextId("p");
    const request: PermissionRequest = {
      id,
      toolCallId: str(toolCall["toolCallId"]) ?? "",
      title: str(toolCall["title"]) ?? "",
      kind: str(toolCall["kind"]) ?? "other",
      tool: str(meta["tool"]) ?? null,
      rawInput: toolCall["rawInput"],
      content: parseToolContent(toolCall["content"]),
      reason: str(meta["reason"]) ?? null,
      options,
    };
    return new Promise((resolve) => {
      this.permissionResolvers.set(id, resolve);
      this.ctx.dispatch({ type: "permission_requested", request });
    });
  }

  askRequested(params: Json): Promise<AskUserResult> {
    const questions: AskQuestion[] = [];
    for (const entry of arr(params["questions"])) {
      if (!isRecord(entry)) continue;
      const question = str(entry["question"]);
      if (!question) continue;
      questions.push({
        question,
        header: str(entry["header"]) ?? "",
        multiSelect: bool(entry["multiSelect"]) ?? false,
        secret: bool(entry["secret"]) ?? false,
        options: arr(entry["options"]).flatMap((option) => {
          if (!isRecord(option)) return [];
          const label = str(option["label"]);
          return label ? [{ label, description: str(option["description"]) ?? "" }] : [];
        }),
      });
    }
    if (questions.length === 0) return Promise.resolve({ cancelled: true });
    const id = this.ctx.nextId("q");
    const request: QuestionRequest = { id, toolCallId: str(params["toolCallId"]) ?? "", questions };
    return new Promise((resolve) => {
      this.questionResolvers.set(id, resolve);
      this.ctx.dispatch({ type: "question_requested", request });
    });
  }

  answerPermission(id: string, reply: PermissionReply): void {
    const resolve = this.permissionResolvers.get(id);
    this.permissionResolvers.delete(id);
    this.ctx.dispatch({
      type: "permission_resolved",
      id,
      feedback: reply._meta?.locus.feedback,
      now: this.ctx.now(),
    });
    resolve?.(reply);
  }

  answerQuestion(id: string, result: AskUserResult): void {
    const resolve = this.questionResolvers.get(id);
    this.questionResolvers.delete(id);
    this.ctx.dispatch({ type: "question_resolved", id });
    resolve?.(result);
  }

  /** Answers every open dialog as cancelled: the turn is being stopped. */
  cancelAll(): void {
    for (const id of [...this.permissionResolvers.keys()])
      this.answerPermission(id, { outcome: { outcome: "cancelled" } });
    for (const id of [...this.questionResolvers.keys()])
      this.answerQuestion(id, { cancelled: true });
  }

  /** The engine is gone: nobody waits for these answers any more. */
  forget(): void {
    this.permissionResolvers.clear();
    this.questionResolvers.clear();
  }
}
