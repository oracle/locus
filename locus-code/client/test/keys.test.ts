// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

import { describe, expect, it } from "vitest";
import { describeKey, parseKeys, type KeyEvent } from "../src/input/keys";

function one(token: string): KeyEvent {
  const events = parseKeys(token);
  expect(events).toHaveLength(1);
  return events[0]!;
}

describe("parseKeys", () => {
  it("reads printable text, one event per run", () => {
    expect(one("a")).toMatchObject({ name: "text", text: "a", ctrl: false, alt: false });
    expect(one("héllo")).toMatchObject({ name: "text", text: "héllo" });
    expect(one("日本")).toMatchObject({ name: "text", text: "日本" });
  });

  it("reads the basic control keys", () => {
    expect(one("\r").name).toBe("enter");
    expect(one("\t").name).toBe("tab");
    expect(one("\u001b").name).toBe("escape");
    expect(one("\u007f").name).toBe("backspace");
    expect(one("\u0003")).toMatchObject({ name: "c", ctrl: true });
    expect(one("\u0004")).toMatchObject({ name: "d", ctrl: true });
    expect(one("\u000f")).toMatchObject({ name: "o", ctrl: true });
    expect(one("\u000c")).toMatchObject({ name: "l", ctrl: true });
    // Ctrl+J is a line feed: the composer treats it as "new line".
    expect(one("\n")).toMatchObject({ name: "j", ctrl: true });
  });

  it("reads arrows and editing keys with modifiers", () => {
    expect(one("\u001b[A")).toMatchObject({ name: "up", ctrl: false, alt: false, shift: false });
    expect(one("\u001b[B").name).toBe("down");
    expect(one("\u001b[C").name).toBe("right");
    expect(one("\u001b[D").name).toBe("left");
    expect(one("\u001bOA").name).toBe("up");
    expect(one("\u001b[H").name).toBe("home");
    expect(one("\u001b[F").name).toBe("end");
    expect(one("\u001b[1~").name).toBe("home");
    expect(one("\u001b[4~").name).toBe("end");
    expect(one("\u001b[3~").name).toBe("delete");
    expect(one("\u001b[1;3D")).toMatchObject({ name: "left", alt: true });
    expect(one("\u001b[1;5C")).toMatchObject({ name: "right", ctrl: true });
    expect(one("\u001b[1;2A")).toMatchObject({ name: "up", shift: true });
    expect(one("\u001b[Z")).toMatchObject({ name: "tab", shift: true });
  });

  it("reads Alt combinations sent with an escape prefix", () => {
    expect(one("\u001bb")).toMatchObject({ name: "b", alt: true });
    expect(one("\u001bf")).toMatchObject({ name: "f", alt: true });
    expect(one("\u001b\r")).toMatchObject({ name: "enter", alt: true });
    expect(one("\u001b\u007f")).toMatchObject({ name: "backspace", alt: true });
    expect(one("\u001b\u001b[D")).toMatchObject({ name: "left", alt: true });
  });

  it("reads the kitty keyboard protocol", () => {
    expect(one("\u001b[13;2u")).toMatchObject({ name: "enter", shift: true });
    expect(one("\u001b[27u").name).toBe("escape");
    expect(one("\u001b[99;5u")).toMatchObject({ name: "c", ctrl: true });
    expect(one("\u001b[9;2u")).toMatchObject({ name: "tab", shift: true });
    expect(one("\u001b[127;3u")).toMatchObject({ name: "backspace", alt: true });
  });

  it("reads the keys that paste a picture: ctrl+v and alt+v, in each protocol", () => {
    expect(one("\u0016")).toMatchObject({ name: "v", ctrl: true, alt: false });
    expect(one("\u001bv")).toMatchObject({ name: "v", ctrl: false, alt: true });
    expect(one("\u001b[118;5u")).toMatchObject({ name: "v", ctrl: true, alt: false });
    expect(one("\u001b[118;3u")).toMatchObject({ name: "v", ctrl: false, alt: true });
  });

  it("never throws on unknown sequences", () => {
    for (const token of [
      "\u001b[999;999~",
      "\u001b[",
      "\u001bO",
      "\u001b[?1;2c",
      "\u0000",
      "\u001b[200~",
      "",
    ]) {
      expect(() => parseKeys(token)).not.toThrow();
    }
  });

  it("reads shift+tab in every form a terminal sends it", () => {
    // The usual form; the kitty protocol; xterm and tmux with extended keys.
    for (const sent of ["\x1b[Z", "\x1b[9;2u", "\x1b[27;2;9~"]) {
      const [got] = parseKeys(sent);
      expect(got, JSON.stringify(sent)).toMatchObject({ name: "tab", shift: true, ctrl: false });
    }
    expect(parseKeys("\t")[0]).toMatchObject({ name: "tab", shift: false });
    // The same form carries other keys with a modifier.
    expect(parseKeys("\x1b[27;2;13~")[0]).toMatchObject({ name: "enter", shift: true });
    expect(parseKeys("\x1b[27;5;99~")[0]).toMatchObject({ name: "c", ctrl: true });
  });

  it("describes a key for hints", () => {
    expect(describeKey({ name: "c", text: "", ctrl: true, alt: false, shift: false })).toBe(
      "ctrl+c",
    );
    expect(describeKey({ name: "tab", text: "", ctrl: false, alt: false, shift: true })).toBe(
      "shift+tab",
    );
  });
});
