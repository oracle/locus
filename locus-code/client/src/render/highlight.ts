// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * A small syntax highlighter for fenced code blocks. It recognises comments,
 * strings, numbers and keywords for the common language families and nothing
 * more. It works one line at a time and carries a tiny state across lines
 * (inside a block comment or a multi-line string), so a block can be coloured
 * in pieces while it streams.
 */
import { compact, type Segment } from "./text";
import { colors, type Style } from "./theme";

export type HlState =
  { mode: "code" } | { mode: "comment"; end: string } | { mode: "string"; end: string };

export const HL_START: HlState = { mode: "code" };

interface Grammar {
  lineComments: string[];
  blockComments: [string, string][];
  /** Quote characters that open a single-line string. */
  quotes: string[];
  /** Delimiters of strings that may span lines. */
  multiline: string[];
  keywords: Set<string>;
  literals: Set<string>;
  caseInsensitive?: boolean;
  /** Colour `key:` / `key =` at the start of a line. */
  keys?: RegExp;
}

const words = (text: string): Set<string> => new Set(text.split(/\s+/).filter(Boolean));

const C_LITERALS = words("true false null undefined nil None NaN Infinity nullptr this self super");

const JS = words(
  "as async await break case catch class const continue debugger default delete do else enum export extends " +
    "finally for from function get if implements import in instanceof interface let new of package private " +
    "protected public readonly return set static switch throw try type typeof var void while with yield " +
    "declare namespace abstract keyof satisfies",
);
const PY = words(
  "and as assert async await break class continue def del elif else except finally for from global if import " +
    "in is lambda nonlocal not or pass raise return try while with yield match case",
);
const GO = words(
  "break case chan const continue default defer else fallthrough for func go goto if import interface map " +
    "package range return select struct switch type var",
);
const RUST = words(
  "as async await break const continue crate dyn else enum extern fn for if impl in let loop match mod move " + // codespell:ignore crate
    "mut pub ref return static struct trait type unsafe use where while",
);
const JAVA = words(
  "abstract assert boolean break byte case catch char class const continue default do double else enum " +
    "extends final finally float for goto if implements import instanceof int interface long native new " +
    "package private protected public record return short static strictfp switch synchronized throw throws " +
    "transient try var void volatile while sealed permits yield",
);
const C = words(
  "auto break case char const continue default do double else enum extern float for goto if inline int long " +
    "register restrict return short signed sizeof static struct switch typedef union unsigned void volatile " +
    "while class namespace template typename using virtual public private protected new delete try catch " +
    "throw constexpr noexcept override final bool",
);
const SHELL = words(
  "if then else elif fi for while until do done case esac function in select return exit export local " +
    "readonly declare set unset source alias echo cd",
);
const SQL = words(
  "select from where insert into values update set delete create table alter drop index view join inner " +
    "left right outer full on as and or not null is in like between group by order having limit offset union " +
    "all distinct primary key foreign references constraint default begin commit rollback with case when then " +
    "else end exists grant revoke merge using declare",
);
const RUBY = words(
  "alias and begin break case class def defined? do else elsif end ensure for if in module next not or redo " +
    "rescue retry return then unless until when while yield require attr_accessor",
);

const cLike = (keywords: Set<string>, extra: Partial<Grammar> = {}): Grammar => ({
  lineComments: ["//"],
  blockComments: [["/*", "*/"]],
  quotes: ['"', "'"],
  multiline: [],
  keywords,
  literals: C_LITERALS,
  ...extra,
});

const GRAMMARS: Record<string, Grammar> = {
  js: cLike(JS, { multiline: ["`"] }),
  go: cLike(GO, { multiline: ["`"] }),
  rust: cLike(RUST),
  java: cLike(JAVA, { multiline: ['"""'] }),
  c: cLike(C),
  python: {
    lineComments: ["#"],
    blockComments: [],
    quotes: ['"', "'"],
    multiline: ['"""', "'''"],
    keywords: PY,
    literals: words("True False None self cls"),
  },
  shell: {
    lineComments: ["#"],
    blockComments: [],
    quotes: ['"', "'"],
    multiline: [],
    keywords: SHELL,
    literals: words("true false"),
  },
  ruby: {
    lineComments: ["#"],
    blockComments: [],
    quotes: ['"', "'"],
    multiline: [],
    keywords: RUBY,
    literals: words("true false nil self"),
  },
  sql: {
    lineComments: ["--"],
    blockComments: [["/*", "*/"]],
    quotes: ["'"],
    multiline: [],
    keywords: SQL,
    literals: words("true false null"),
    caseInsensitive: true,
  },
  json: {
    lineComments: [],
    blockComments: [],
    quotes: ['"'],
    multiline: [],
    keywords: new Set(),
    literals: words("true false null"),
  },
  yaml: {
    lineComments: ["#"],
    blockComments: [],
    quotes: ['"', "'"],
    multiline: [],
    keywords: new Set(),
    literals: words("true false null yes no on off"),
    keys: /^(\s*(?:- )?)([A-Za-z0-9_.\-/"']+)(\s*[:=])/,
  },
  markup: {
    lineComments: [],
    blockComments: [["<!--", "-->"]],
    quotes: ['"', "'"],
    multiline: [],
    keywords: new Set(),
    literals: new Set(),
  },
};

const ALIASES: Record<string, string> = {
  javascript: "js",
  jsx: "js",
  ts: "js",
  tsx: "js",
  typescript: "js",
  mjs: "js",
  cjs: "js",
  kotlin: "java",
  kt: "java",
  scala: "java",
  cs: "java",
  csharp: "java",
  swift: "java",
  dart: "java",
  golang: "go",
  rs: "rust",
  cpp: "c",
  "c++": "c",
  h: "c",
  hpp: "c",
  cc: "c",
  objc: "c",
  php: "c",
  py: "python",
  python3: "python",
  sh: "shell",
  bash: "shell",
  zsh: "shell",
  console: "shell",
  shellscript: "shell",
  fish: "shell",
  dockerfile: "shell",
  makefile: "shell",
  rb: "ruby",
  plsql: "sql",
  mysql: "sql",
  postgres: "sql",
  postgresql: "sql",
  sqlite: "sql",
  jsonc: "json",
  json5: "json",
  jsonl: "json",
  yml: "yaml",
  toml: "yaml",
  ini: "yaml",
  properties: "yaml",
  env: "yaml",
  html: "markup",
  xml: "markup",
  svg: "markup",
  vue: "markup",
};

const COMMENT: Style = { dim: true, italic: true };
const STRING: Style = { fg: colors.string };
const NUMBER: Style = { fg: colors.number };
const KEYWORD: Style = { fg: colors.keyword };
const KEY: Style = { fg: colors.info };
const ADDED: Style = { fg: colors.success };
const REMOVED: Style = { fg: colors.error };

function grammarFor(lang: string): Grammar | null {
  const name =
    lang
      .trim()
      .toLowerCase()
      .split(/[\s,{]/)[0] ?? "";
  return GRAMMARS[name] ?? GRAMMARS[ALIASES[name] ?? ""] ?? null;
}

const IDENT_START = /[A-Za-z_$]/;
const IDENT_PART = /[A-Za-z0-9_$?]/;
const NUMBER_PATTERN =
  /^(?:0[xX][0-9a-fA-F_]+|0[bB][01_]+|\d[\d_]*(?:\.\d[\d_]*)?(?:[eE][+-]?\d+)?)/;

/** Collects the segments of a line: runs of plain text are merged, a styled chunk stands alone. */
class Paint {
  readonly out: Segment[] = [];
  private plain = "";

  text(chunk: string): void {
    this.plain += chunk;
  }

  styled(chunk: string, style: Style): void {
    this.flush();
    this.out.push({ text: chunk, style });
  }

  flush(): void {
    if (this.plain) this.out.push({ text: this.plain });
    this.plain = "";
  }
}

/** One line being read, a token at a time. */
interface Scan {
  readonly text: string;
  readonly grammar: Grammar;
  /** In JSON a string followed by a colon is a key. */
  readonly json: boolean;
  readonly paint: Paint;
  /** Where the next token starts. */
  at: number;
  /** The state the next line starts in. */
  state: HlState;
}

function diffLine(text: string): { segments: Segment[]; state: HlState } {
  const style = text.startsWith("+")
    ? ADDED
    : text.startsWith("-")
      ? REMOVED
      : text.startsWith("@@")
        ? KEY
        : undefined;
  return { segments: text === "" ? [] : [{ text, style }], state: HL_START };
}

/** Colours `key:` or `key =` at the start of the line, in the languages that have it. */
function lineKey(scan: Scan): void {
  const match = scan.grammar.keys?.exec(scan.text);
  if (!match) return;
  scan.paint.text(match[1] ?? "");
  scan.paint.styled(match[2]!, KEY);
  scan.paint.text(match[3] ?? "");
  scan.at = match[0].length;
}

/** A comment that runs to the end of the line. `#` starts one only at the start of a word. */
function lineComment(scan: Scan, rest: string): boolean {
  const { text, at } = scan;
  const marker = scan.grammar.lineComments.find((candidate) => rest.startsWith(candidate));
  if (!marker) return false;
  if (marker === "#" && at !== 0 && !/\s/.test(text[at - 1]!)) return false;
  scan.paint.styled(rest, COMMENT);
  scan.at = text.length;
  return true;
}

/** A block comment or a string that may span lines: one left open carries into the next line. */
function delimited(
  scan: Scan,
  rest: string,
  open: string,
  close: string,
  style: Style,
  mode: "comment" | "string",
): void {
  const { text, at } = scan;
  const end = text.indexOf(close, at + open.length);
  if (end === -1) {
    scan.paint.styled(rest, style);
    scan.state = { mode, end: close };
    scan.at = text.length;
    return;
  }
  scan.paint.styled(text.slice(at, end + close.length), style);
  scan.at = end + close.length;
}

/** A string on one line, from its quote to the matching one. */
function quoted(scan: Scan, quote: string): void {
  const { text, at } = scan;
  let j = at + 1;
  while (j < text.length && text[j] !== quote) j += text[j] === "\\" ? 2 : 1;
  const end = Math.min(j + 1, text.length);
  const isKey = scan.json && /^\s*:/.test(text.slice(end));
  scan.paint.styled(text.slice(at, end), isKey ? KEY : STRING);
  scan.at = end;
}

/** A number, unless the digit is part of a name. */
function numberLiteral(scan: Scan, rest: string, ch: string): boolean {
  const { text, at } = scan;
  if (!/\d/.test(ch)) return false;
  if (at !== 0 && IDENT_PART.test(text[at - 1]!)) return false;
  const match = NUMBER_PATTERN.exec(rest);
  if (!match) return false;
  scan.paint.styled(match[0], NUMBER);
  scan.at += match[0].length;
  return true;
}

/** A name: a keyword, a literal such as `true`, or plain text. */
function word(scan: Scan): void {
  const { text, at, grammar } = scan;
  let j = at + 1;
  while (j < text.length && IDENT_PART.test(text[j]!)) j += 1;
  const name = text.slice(at, j);
  const probe = grammar.caseInsensitive ? name.toLowerCase() : name;
  if (grammar.keywords.has(probe)) scan.paint.styled(name, KEYWORD);
  else if (grammar.literals.has(probe)) scan.paint.styled(name, NUMBER);
  else scan.paint.text(name);
  scan.at = j;
}

/** Reads the token at `scan.at` and moves past it. */
function step(scan: Scan): void {
  const { text, at, grammar } = scan;
  const rest = text.slice(at);
  if (lineComment(scan, rest)) return;
  const block = grammar.blockComments.find(([open]) => rest.startsWith(open));
  if (block) {
    delimited(scan, rest, block[0], block[1], COMMENT, "comment");
    return;
  }
  const multi = grammar.multiline.find((delim) => rest.startsWith(delim));
  if (multi) {
    delimited(scan, rest, multi, multi, STRING, "string");
    return;
  }
  const ch = text[at]!;
  if (grammar.quotes.includes(ch)) {
    quoted(scan, ch);
    return;
  }
  if (numberLiteral(scan, rest, ch)) return;
  if (IDENT_START.test(ch)) {
    word(scan);
    return;
  }
  scan.paint.text(ch);
  scan.at += 1;
}

/** Colours one line of code and returns the state the next line starts in. */
export function highlightLine(
  text: string,
  lang: string,
  state: HlState = HL_START,
): { segments: Segment[]; state: HlState } {
  const lower = lang.trim().toLowerCase();
  if (lower === "diff" || lower === "patch") return diffLine(text);
  const grammar = grammarFor(lang);
  if (!grammar) return { segments: text === "" ? [] : [{ text }], state: HL_START };

  const scan: Scan = {
    text,
    grammar,
    json: lower.startsWith("json"),
    paint: new Paint(),
    at: 0,
    state,
  };
  // Finish a construct left open by the previous line.
  if (state.mode !== "code") {
    const end = text.indexOf(state.end);
    const style = state.mode === "comment" ? COMMENT : STRING;
    if (end === -1) return { segments: text === "" ? [] : [{ text, style }], state };
    scan.paint.styled(text.slice(0, end + state.end.length), style);
    scan.at = end + state.end.length;
    scan.state = HL_START;
  }
  if (scan.at === 0) lineKey(scan);
  while (scan.at < text.length) step(scan);
  scan.paint.flush();
  return { segments: compact(scan.paint.out), state: scan.state };
}

/** The highlighter state after a run of lines, without building segments. */
export function advanceHlState(
  lines: readonly string[],
  lang: string,
  state: HlState = HL_START,
): HlState {
  let current = state;
  for (const text of lines) current = highlightLine(text, lang, current).state;
  return current;
}
