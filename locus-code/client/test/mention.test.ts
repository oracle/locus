// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

import { describe, expect, it } from "vitest";
import { MENTION_PATTERN, mentionAt, quoteMention, unquoteMention } from "../src/input/mention";

/** The paths a prompt mentions, read the way the controller reads them. */
function mentioned(text: string): string[] {
  return [...text.matchAll(MENTION_PATTERN)].map((match) =>
    match[2] !== undefined ? unquoteMention(match[2]) : match[3]!,
  );
}

describe("file mentions", () => {
  it("writes a plain name as it is", () => {
    expect(quoteMention("src/auth/session.py")).toBe("src/auth/session.py");
    expect(quoteMention("café.md")).toBe("café.md");
    expect(quoteMention("日本語ファイル.txt")).toBe("日本語ファイル.txt");
    expect(quoteMention("it's.txt")).toBe("it's.txt");
  });

  it("quotes a name with a space, a quote or a backslash", () => {
    expect(quoteMention("my file.txt")).toBe('"my file.txt"');
    expect(quoteMention("quo'te\"d.txt")).toBe('"quo\'te\\"d.txt"');
    expect(quoteMention("back\\slash.txt")).toBe('"back\\\\slash.txt"');
    expect(quoteMention("tab\there.txt")).toBe('"tab\there.txt"');
  });

  it("reads every name back to the same path", () => {
    const names = [
      "README.md",
      "my file.txt",
      "quo'te\"d.txt",
      "back\\slash.txt",
      'a "b" c\\d.md',
      "dir with space/x.py",
      "日本語 ファイル.txt",
      '"',
      "\\",
      'end\\"',
    ];
    for (const name of names) {
      expect(mentioned(`look at @${quoteMention(name)} please`), name).toEqual([name]);
      expect(mentioned(`@${quoteMention(name)}`), name).toEqual([name]);
    }
    expect(mentioned(`compare @"a b.txt" with @c.txt and @"d \\"e\\".txt"`)).toEqual([
      "a b.txt",
      "c.txt",
      'd "e".txt',
    ]);
  });

  it("does not take an address or an unfinished quote for a mention", () => {
    expect(mentioned("mail dev@example.com")).toEqual([]);
    expect(mentioned('say @"unfinished and more')).toEqual([]);
  });

  it("finds the mention under the cursor, quoted or not", () => {
    expect(mentionAt("look at @ses", 12)).toEqual({ from: 8, query: "ses" });
    expect(mentionAt("look at ses", 11)).toBeNull();
    // Inside an open quote the query may hold spaces; escapes are undone.
    expect(mentionAt('look at @"my fi', 15)).toEqual({ from: 8, query: "my fi" });
    expect(mentionAt('@"a \\"b', 7)).toEqual({ from: 0, query: 'a "b' });
    // A closed quote is a finished mention: no menu after it.
    expect(mentionAt('look at @"my file.txt"', 22)).toBeNull();
    expect(mentionAt('look at @"my file.txt" and @rea', 31)).toEqual({ from: 27, query: "rea" });
    // An `@"` inside a word is not a mention.
    expect(mentionAt('x@"y z', 6)).toBeNull();
  });
});
