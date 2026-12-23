// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/** Small formatters shared by the views. All pure. */

export function formatDuration(ms: number): string {
  if (!Number.isFinite(ms) || ms < 0) return "0s";
  if (ms < 1000) return `${(ms / 1000).toFixed(1)}s`;
  const seconds = ms / 1000;
  if (seconds < 10) return `${seconds.toFixed(1)}s`;
  if (seconds < 60) return `${Math.round(seconds)}s`;
  const whole = Math.round(seconds);
  const minutes = Math.floor(whole / 60);
  if (minutes < 60) return `${minutes}m ${String(whole % 60).padStart(2, "0")}s`;
  return `${Math.floor(minutes / 60)}h ${String(minutes % 60).padStart(2, "0")}m`;
}

/** Whole seconds, for a counter that ticks: `7s`, `1m 05s`. */
export function formatElapsed(ms: number): string {
  const whole = Math.max(0, Math.floor(ms / 1000));
  if (whole < 60) return `${whole}s`;
  const minutes = Math.floor(whole / 60);
  if (minutes < 60) return `${minutes}m ${String(whole % 60).padStart(2, "0")}s`;
  return `${Math.floor(minutes / 60)}h ${String(minutes % 60).padStart(2, "0")}m`;
}

export function formatTokens(count: number): string {
  if (!Number.isFinite(count) || count < 0) return "0";
  if (count < 1000) return String(Math.round(count));
  if (count < 10_000) return `${(count / 1000).toFixed(1)}k`;
  if (count < 1_000_000) return `${Math.round(count / 1000)}k`;
  return `${(count / 1_000_000).toFixed(1)}M`;
}

export function formatCost(amount: number, currency = "USD"): string {
  const digits = amount > 0 && amount < 0.01 ? 4 : 2;
  const value = amount.toFixed(digits);
  return currency === "USD" || currency === "" ? `$${value}` : `${value} ${currency}`;
}

/** True for a path as Windows writes it: on a drive (`C:\\x`, `C:/x`) or a share (`\\\\host\\x`). */
export function isWindowsPath(path: string): boolean {
  return /^[A-Za-z]:[\\/]/.test(path) || path.startsWith("\\\\");
}

/** True for a path that starts at a root, of either kind. */
export function isAbsolutePath(path: string): boolean {
  return path.startsWith("/") || isWindowsPath(path);
}

/**
 * What follows `folder` in `path`, with the separator between them, or null
 * when `path` is not inside it. Windows names a folder in either case and
 * with either slash, so there both are taken for the same.
 */
function below(path: string, folder: string): string | null {
  if (!folder) return null;
  const windows = isWindowsPath(folder);
  const base = folder.replace(windows ? /[\\/]+$/ : /\/+$/, "");
  const start = path.slice(0, base.length);
  const same = windows
    ? start.toLowerCase().replaceAll("/", "\\") === base.toLowerCase().replaceAll("/", "\\")
    : start === base;
  if (!same) return null;
  const rest = path.slice(base.length);
  return rest.startsWith("/") || (windows && rest.startsWith("\\")) ? rest : null;
}

/** Replaces the home directory prefix of a path with `~`. */
export function tildify(path: string, home: string): string {
  if (!home) return path;
  if (path === home) return "~";
  const rest = below(path, home);
  return rest === null ? path : `~${rest}`;
}

/** A path for display: relative to the workspace when inside it, else with `~`. */
export function displayPath(path: string, cwd: string, home: string): string {
  const rest = below(path, cwd);
  if (rest !== null && rest.length > 1) return rest.slice(1);
  return tildify(path, home);
}

/** `oci:openai.gpt-oss-120b` reads as `gpt-oss-120b`: provider and vendor prefixes are dropped. */
export function modelShortName(model: string): string {
  let name = model.trim();
  const colon = name.indexOf(":");
  if (colon !== -1 && colon < name.length - 1) name = name.slice(colon + 1);
  const dot = name.indexOf(".");
  if (dot > 0 && dot < name.length - 1 && /^[A-Za-z][A-Za-z-]*$/.test(name.slice(0, dot)))
    name = name.slice(dot + 1);
  return name;
}

export function formatRelativeTime(iso: string | null, now: number): string {
  if (!iso) return "";
  const then = Date.parse(iso);
  if (Number.isNaN(then)) return "";
  const seconds = Math.max(0, Math.round((now - then) / 1000));
  if (seconds < 60) return "just now";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.round(hours / 24);
  if (days < 30) return `${days}d ago`;
  return new Date(then).toISOString().slice(0, 10);
}

export function plural(count: number, word: string): string {
  return `${count} ${word}${count === 1 ? "" : "s"}`;
}

/** The most characters of a command's output the client keeps for one row. */
export const OUTPUT_LIMIT = 30_000;

/**
 * Cuts very long output in the middle, keeping its start and its end. The
 * engine already bounds what it sends; this holds when one does not.
 */
export function capOutput(text: string, limit = OUTPUT_LIMIT): string {
  if (text.length <= limit) return text;
  const head = Math.ceil(limit / 2);
  const tail = Math.floor(limit / 2);
  const dropped = text.length - head - tail;
  return `${text.slice(0, head)}\n… ${dropped.toLocaleString("en-US")} characters not shown …\n${text.slice(text.length - tail)}`;
}
