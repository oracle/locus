// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * Decodes terminal input into key events. The input arrives already split
 * into tokens: one escape sequence, or a run of plain bytes (which may hold
 * several keys when typing is fast). Understood: C0 control keys, CSI and SS3
 * cursor keys with xterm modifiers, the kitty keyboard protocol (`CSI u`),
 * and Alt as an ESC prefix. Unknown sequences decode to nothing.
 */

export type KeyName =
  | "text"
  | "enter"
  | "escape"
  | "tab"
  | "backspace"
  | "delete"
  | "up"
  | "down"
  | "left"
  | "right"
  | "home"
  | "end"
  | "pageup"
  | "pagedown"
  | "insert"
  | "space"
  // A character key held with Ctrl or Alt: `name` is the lower-case character.
  | (string & {});

export interface KeyEvent {
  name: KeyName;
  /** Text to insert for a plain `text` key; empty otherwise. */
  text: string;
  ctrl: boolean;
  alt: boolean;
  shift: boolean;
}

const ESC = "\u001b";

function key(
  name: KeyName,
  mods: Partial<Pick<KeyEvent, "ctrl" | "alt" | "shift" | "text">> = {},
): KeyEvent {
  return {
    name,
    text: mods.text ?? "",
    ctrl: mods.ctrl ?? false,
    alt: mods.alt ?? false,
    shift: mods.shift ?? false,
  };
}

/** xterm modifier parameter: 1 + bitmask (shift 1, alt 2, ctrl 4, meta 8). */
function modifiers(param: number | undefined): { shift: boolean; alt: boolean; ctrl: boolean } {
  const bits = Math.max(0, (param ?? 1) - 1);
  return {
    shift: (bits & 1) !== 0,
    alt: (bits & 2) !== 0 || (bits & 32) !== 0,
    ctrl: (bits & 4) !== 0,
  };
}

const CSI_LETTERS: Record<string, KeyName> = {
  A: "up",
  B: "down",
  C: "right",
  D: "left",
  H: "home",
  F: "end",
  Z: "tab",
};
const CSI_TILDE: Record<number, KeyName> = {
  1: "home",
  2: "insert",
  3: "delete",
  4: "end",
  5: "pageup",
  6: "pagedown",
  7: "home",
  8: "end",
};
const KITTY_NAMES: Record<number, KeyName> = {
  9: "tab",
  13: "enter",
  27: "escape",
  32: "space",
  127: "backspace",
  57414: "enter",
  57417: "left",
  57418: "right",
  57419: "up",
  57420: "down",
  57421: "pageup",
  57422: "pagedown",
  57423: "home",
  57424: "end",
  57425: "insert",
  57426: "delete",
};

function controlKey(code: number): KeyEvent | null {
  switch (code) {
    case 0x0d:
      return key("enter");
    case 0x0a:
      // Ctrl+J: a line feed. Terminals send CR for Enter in raw mode.
      return key("j", { ctrl: true });
    case 0x09:
      return key("tab");
    case 0x7f:
    case 0x08:
      return key("backspace");
    case 0x1b:
      return key("escape");
    case 0x00:
      return key("space", { ctrl: true });
    default:
      if (code >= 0x01 && code <= 0x1a)
        return key(String.fromCharCode(code + 0x60), { ctrl: true });
      if (code >= 0x1c && code <= 0x1f)
        return key(String.fromCharCode(code + 0x40).toLowerCase(), { ctrl: true });
      return null;
  }
}

type Modifiers = ReturnType<typeof modifiers>;

/** A key in the kitty protocol: `CSI code ; modifiers ; text u`. */
function kittyKey(params: (number | undefined)[][], mod: Modifiers, alt: boolean): KeyEvent | null {
  const first = params[0]?.[0];
  if (first === undefined || !Number.isFinite(first)) return null;
  const named = KITTY_NAMES[first];
  if (named) return key(named, { ...mod, alt });
  if (first < 32 || (first >= 57344 && first <= 63743)) return null;
  const char = String.fromCodePoint(first);
  if (mod.ctrl || alt) return key(char.toLowerCase(), { ...mod, alt });
  // A plain or shifted character: use the text the terminal associates with it.
  const textCodes = params[2]?.filter((value): value is number => value !== undefined) ?? [];
  const text =
    textCodes.length > 0
      ? String.fromCodePoint(...textCodes)
      : mod.shift
        ? char.toUpperCase()
        : char;
  return key("text", { text });
}

function parseCsi(body: string, altPrefix: boolean): KeyEvent | null {
  // body is everything after "ESC [": parameters, then one final character.
  const final = body[body.length - 1] ?? "";
  const params = body
    .slice(0, -1)
    .split(";")
    .map((part) => part.split(":").map((value) => (value === "" ? undefined : Number(value))));
  const first = params[0]?.[0];
  const mod = modifiers(params[1]?.[0]);
  const eventType = params[1]?.[1] ?? 1;
  // Kitty reports key releases when asked to; they are not key presses.
  if (eventType === 3) return null;
  const alt = mod.alt || altPrefix;

  if (final === "u") return kittyKey(params, mod, alt);
  if (final === "~") {
    if (first === undefined) return null;
    // "CSI 27 ; modifiers ; code ~": how xterm, and tmux with extended keys,
    // send a key with a modifier that has no sequence of its own (Shift+Tab,
    // Shift+Enter).
    if (first === 27 && params.length >= 3) return kittyKey([params[2] ?? []], mod, alt);
    const name = CSI_TILDE[first];
    return name ? key(name, { ...mod, alt }) : null;
  }
  const name = CSI_LETTERS[final];
  if (!name) return null;
  if (final === "Z") return key("tab", { shift: true, alt });
  return key(name, { ...mod, alt });
}

function parseEscape(sequence: string): KeyEvent | null {
  if (sequence === ESC) return key("escape");
  let rest = sequence.slice(1);
  let altPrefix = false;
  if (rest.startsWith(ESC)) {
    // ESC ESC: Alt held with an escape-sequence key, or the Esc key pressed twice.
    if (rest.length === 1) return key("escape");
    altPrefix = true;
    rest = rest.slice(1);
  }
  if (rest.startsWith("[") && rest.length >= 2) {
    // Legacy "ESC [ [ A" function keys carry a doubled bracket.
    const body = rest.slice(rest[1] === "[" ? 2 : 1);
    return parseCsi(body, altPrefix);
  }
  if (rest.startsWith("O") && rest.length >= 2) {
    const final = rest[rest.length - 1]!;
    const name = CSI_LETTERS[final];
    const param = rest.length > 2 ? Number(rest.slice(1, -1).split(";").pop()) : undefined;
    return name
      ? key(name, { ...modifiers(Number.isFinite(param) ? param : undefined), alt: altPrefix })
      : null;
  }
  // ESC followed by one character: Alt held with that key.
  const code = rest.codePointAt(0);
  if (code === undefined) return key("escape");
  if (code < 0x20 || code === 0x7f) {
    const base = controlKey(code);
    return base ? { ...base, alt: true } : null;
  }
  const char = String.fromCodePoint(code);
  if (char === " ") return key("space", { alt: true });
  const lower = char.toLowerCase();
  return key(lower, { alt: true, shift: char !== lower });
}

/**
 * Decodes one input token into key events, in order. Printable runs become
 * `text` events; a run interleaved with control bytes yields several events.
 */
export function parseKeys(token: string): KeyEvent[] {
  if (token === "") return [];
  if (token.startsWith(ESC)) {
    const parsed = parseEscape(token);
    return parsed ? [parsed] : [];
  }
  const events: KeyEvent[] = [];
  let text = "";
  const flush = (): void => {
    if (text !== "") events.push(key("text", { text }));
    text = "";
  };
  for (const char of token) {
    const code = char.codePointAt(0) ?? 0;
    if (code < 0x20 || code === 0x7f) {
      flush();
      const control = controlKey(code);
      if (control) events.push(control);
    } else if (code >= 0x80 && code <= 0x9f) {
      // C1 controls are never text.
    } else {
      text += char;
    }
  }
  flush();
  return events;
}

/** A compact description such as `ctrl+c`, `shift+tab`, `alt+enter`, for matching. */
export function describeKey(event: KeyEvent): string {
  const parts: string[] = [];
  if (event.ctrl) parts.push("ctrl");
  if (event.alt) parts.push("alt");
  if (event.shift) parts.push("shift");
  parts.push(event.name);
  return parts.join("+");
}

/** The digit a key types, 1 to 9; null for any other key. */
export function digitOf(ev: KeyEvent): number | null {
  return ev.name === "text" && /^[1-9]$/.test(ev.text) ? Number(ev.text) : null;
}
