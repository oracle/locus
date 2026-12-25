// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * Reads what the engine sends into the shapes of the view model. Everything
 * is read defensively: a field that is missing or of another type gives the
 * empty value, never an exception.
 */

import { type StatusObject, arr, isRecord, parseTokens, str } from "../acp/types";
import type {
  CommandInfo,
  ConfigOption,
  ModeInfo,
  PlanEntry,
  Severity,
  ToolContent,
  ToolStatus,
  Usage,
} from "./types";

const TOOL_STATUSES = new Set<string>(["pending", "in_progress", "completed", "failed"]);

export function toolStatus(value: unknown): ToolStatus | undefined {
  return typeof value === "string" && TOOL_STATUSES.has(value) ? (value as ToolStatus) : undefined;
}

/** Text of a content block; non-text blocks become a short placeholder. */
export function contentText(block: unknown): string {
  if (!isRecord(block)) return "";
  const type = str(block["type"]);
  if (type === "text" || type === undefined) return str(block["text"]) ?? "";
  if (type === "resource_link") return `@${str(block["name"]) ?? str(block["uri"]) ?? "file"}`;
  if (type === "resource") {
    const resource = block["resource"];
    return isRecord(resource)
      ? (str(resource["text"]) ?? `[${str(resource["uri"]) ?? "resource"}]`)
      : "[resource]";
  }
  return `[${type}]`;
}

export function parseToolContent(value: unknown): ToolContent[] {
  const out: ToolContent[] = [];
  for (const entry of arr(value)) {
    if (!isRecord(entry)) continue;
    const type = str(entry["type"]);
    if (type === "diff") {
      const path = str(entry["path"]) ?? "";
      const newText = str(entry["newText"]) ?? "";
      const oldText = typeof entry["oldText"] === "string" ? entry["oldText"] : null;
      out.push({ type: "diff", path, oldText, newText });
    } else if (type === "content") {
      const text = contentText(entry["content"]);
      if (text !== "") out.push({ type: "text", text });
    }
    // Other entry kinds (terminal, session) are not part of the contract.
  }
  return out;
}

export function parseModes(value: unknown): { modes: ModeInfo[]; current: string | null } {
  if (!isRecord(value)) return { modes: [], current: null };
  const modes: ModeInfo[] = [];
  for (const entry of arr(value["availableModes"])) {
    if (!isRecord(entry)) continue;
    const id = str(entry["id"]);
    if (!id) continue;
    modes.push({
      id,
      name: str(entry["name"]) ?? id,
      description: str(entry["description"]) ?? "",
    });
  }
  return { modes, current: str(value["currentModeId"]) ?? null };
}

export function parseConfigOptions(value: unknown): ConfigOption[] {
  const out: ConfigOption[] = [];
  for (const entry of arr(value)) {
    if (!isRecord(entry)) continue;
    const id = str(entry["id"]);
    if (!id || !Array.isArray(entry["options"])) continue;
    const choices: ConfigOption["choices"] = [];
    const visit = (list: unknown[]): void => {
      for (const option of list) {
        if (!isRecord(option)) continue;
        if (Array.isArray(option["options"])) {
          visit(option["options"]);
          continue;
        }
        const optionValue = str(option["value"]);
        if (optionValue === undefined) continue;
        choices.push({
          value: optionValue,
          name: str(option["name"]) ?? optionValue,
          description: str(option["description"]) ?? "",
        });
      }
    };
    visit(entry["options"]);
    out.push({
      id,
      name: str(entry["name"]) ?? id,
      description: str(entry["description"]) ?? "",
      category: str(entry["category"]) ?? "",
      currentValue: str(entry["currentValue"]) ?? "",
      choices,
    });
  }
  return out;
}

export function parsePlan(value: unknown): PlanEntry[] {
  const out: PlanEntry[] = [];
  for (const entry of arr(value)) {
    if (!isRecord(entry)) continue;
    const content = str(entry["content"]);
    if (content === undefined) continue;
    const status = str(entry["status"]);
    out.push({
      content,
      status: status === "in_progress" || status === "completed" ? status : "pending",
      priority: str(entry["priority"]) ?? "medium",
    });
  }
  return out;
}

export function parseCommands(value: unknown): CommandInfo[] {
  const out: CommandInfo[] = [];
  for (const entry of arr(value)) {
    if (!isRecord(entry)) continue;
    const name = str(entry["name"]);
    if (!name) continue;
    const input = entry["input"];
    out.push({
      name: name.replace(/^\//, ""),
      description: str(entry["description"]) ?? "",
      hint: isRecord(input) ? (str(input["hint"]) ?? "") : "",
    });
  }
  return out;
}

export function usageFromStatus(usage: Usage, status: StatusObject): Usage {
  return {
    used: status.contextUsed ?? usage.used,
    size: status.contextSize ?? usage.size,
    cost: status.costUsd !== undefined ? { amount: status.costUsd, currency: "USD" } : usage.cost,
    tokens: parseTokens(status.tokens) ?? usage.tokens,
  };
}

export function severityOf(value: unknown): Severity {
  return value === "warning" || value === "error" ? value : "info";
}
