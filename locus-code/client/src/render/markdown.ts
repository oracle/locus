// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * Markdown for a terminal. `marked` tokenises; everything after that is here:
 * tokens become styled lines that never exceed the given width. The functions
 * are total: partial Markdown (an open fence, half a table) renders as far as
 * it parses and any failure falls back to plain wrapped text.
 */
import { lexer, type Token, type Tokens } from "marked";
import { advanceHlState, HL_START, highlightLine, type HlState } from "./highlight";
import {
  BLANK,
  compact,
  hardWrapLine,
  isHidden,
  lineWidth,
  mergeStyle,
  padLine,
  prefixLines,
  reveal,
  sanitize,
  textWidth,
  wrapLine,
  type Line,
  type Segment,
} from "./text";
import { colors, glyphs, type Style } from "./theme";

const DIM: Style = { dim: true };
const CODE_INDENT = 2;
const BULLETS = ["•", "◦", "▪"];

const ENTITIES: Record<string, string> = {
  amp: "&",
  lt: "<",
  gt: ">",
  quot: '"',
  apos: "'",
  nbsp: " ",
  "#39": "'",
  hellip: "…",
  mdash: "—",
  ndash: "–",
  copy: "©",
  reg: "®",
  trade: "™",
  larr: "←",
  rarr: "→",
};

function decodeEntities(text: string): string {
  if (!text.includes("&")) return text;
  return text.replace(/&(#x[0-9a-fA-F]+|#\d+|[A-Za-z][A-Za-z0-9]*);/g, (whole, name: string) => {
    if (name in ENTITIES) return ENTITIES[name]!;
    if (name.startsWith("#")) {
      const code =
        name[1] === "x" || name[1] === "X"
          ? parseInt(name.slice(2), 16)
          : parseInt(name.slice(1), 10);
      if (Number.isFinite(code) && code > 0 && code <= 0x10ffff) {
        try {
          return String.fromCodePoint(code);
        } catch {
          return whole;
        }
      }
    }
    return whole;
  });
}

/** Inline text: entities decoded, unsafe characters removed, soft breaks as spaces. */
function clean(text: string): string {
  return sanitize(decodeEntities(text)).replace(/\n/g, " ");
}

/** A link: its label underlined, then the address when the label is not the address. */
function linkSegments(link: Tokens.Link, style: Style | undefined): Segment[] {
  const label = inline(link.tokens, mergeStyle(style, { underline: true }), link.text);
  const labelText = label.map((s) => s.text).join("");
  const href = sanitize(link.href);
  if (labelText === href || labelText === "" || href === "")
    return [{ text: href || labelText, style: mergeStyle(style, { underline: true }) }];
  return [...label, { text: ` (${href})`, style: mergeStyle(style, DIM) }];
}

/** A picture cannot be shown: its description, and where it is. */
function imageSegments(image: Tokens.Image, style: Style | undefined): Segment[] {
  const out: Segment[] = [
    { text: `[image: ${clean(image.text || "untitled")}]`, style: mergeStyle(style, DIM) },
  ];
  if (image.href) out.push({ text: ` (${sanitize(image.href)})`, style: mergeStyle(style, DIM) });
  return out;
}

/** The style a token that wraps other inline tokens adds to them. */
const WRAPPING: Record<string, Style> = {
  strong: { bold: true },
  em: { italic: true },
  del: { strike: true },
};

/** One inline token as styled segments. */
function inlineToken(token: Token, style: Style | undefined): Segment[] {
  const wrap = WRAPPING[token.type];
  if (wrap) {
    const inner = token as Tokens.Strong | Tokens.Em | Tokens.Del;
    return inline(inner.tokens, mergeStyle(style, wrap), inner.text);
  }
  switch (token.type) {
    case "text":
    case "escape": {
      const t = token as Tokens.Text;
      if (t.tokens && t.tokens.length > 0) return inline(t.tokens, style, t.text);
      return [{ text: clean(t.text), style }];
    }
    case "codespan":
      return [
        {
          text: clean((token as Tokens.Codespan).text),
          style: mergeStyle(style, { fg: colors.code }),
        },
      ];
    case "br":
      return [{ text: "\n" }];
    case "link":
      return linkSegments(token as Tokens.Link, style);
    case "image":
      return imageSegments(token as Tokens.Image, style);
    case "html":
      return [{ text: sanitize((token as Tokens.HTML).text), style }];
    default:
      return [{ text: sanitize(token.raw), style }];
  }
}

/** Inline tokens to styled segments. A hard break becomes a "\n" segment. */
function inline(
  tokens: readonly Token[] | undefined,
  style: Style | undefined,
  fallback: string,
): Segment[] {
  if (!tokens || tokens.length === 0) return fallback ? [{ text: clean(fallback), style }] : [];
  return tokens.flatMap((token) => inlineToken(token, style));
}

function wrapInline(segments: Segment[], width: number): Line[] {
  if (segments.length === 0) return [BLANK];
  return wrapLine(segments, width);
}

/** Renders a code block: an optional dim language label, then indented lines. */
export function renderCode(
  code: string,
  lang: string,
  width: number,
  options: { label?: boolean; state?: HlState } = {},
): Line[] {
  const out: Line[] = [];
  const pad = " ".repeat(CODE_INDENT);
  const room = Math.max(8, width - CODE_INDENT);
  const language = sanitize(lang).trim();
  if (options.label !== false && language) out.push([{ text: pad + language, style: DIM }]);
  let state = options.state ?? HL_START;
  const source = sanitize(code);
  const lines = source === "" ? [] : source.replace(/\n$/, "").split("\n");
  for (const text of lines) {
    const colored = highlightLine(text, language, state);
    state = colored.state;
    const rows = colored.segments.length === 0 ? [BLANK] : hardWrapLine(colored.segments, room);
    for (const row of rows) out.push(row.length === 0 ? BLANK : [{ text: pad }, ...row]);
  }
  return out;
}

/** The highlighter state after `code`, for a block that continues later. */
export function codeStateAfter(code: string, lang: string, state: HlState = HL_START): HlState {
  const source = sanitize(code);
  if (source === "") return state;
  return advanceHlState(source.replace(/\n$/, "").split("\n"), sanitize(lang).trim(), state);
}

function renderList(list: Tokens.List, width: number, depth: number): Line[] {
  const out: Line[] = [];
  const start = typeof list.start === "number" ? list.start : 1;
  const count = list.items.length;
  const numberWidth = list.ordered ? String(start + count - 1).length + 1 : 1;
  list.items.forEach((item, index) => {
    let marker: Segment;
    if (item.task) {
      marker = {
        text: item.checked ? glyphs.planDone : glyphs.planPending,
        style: item.checked ? DIM : undefined,
      };
    } else if (list.ordered) {
      marker = { text: `${start + index}.`.padStart(numberWidth), style: DIM };
    } else {
      marker = { text: BULLETS[Math.min(depth, BULLETS.length - 1)]!, style: DIM };
    }
    const markerWidth = textWidth(marker.text) + 1;
    const room = Math.max(8, width - markerWidth);
    const body: Line[] = [];
    for (const token of item.tokens) {
      if (token.type === "checkbox" || token.type === "space") continue;
      const lines =
        token.type === "list"
          ? renderList(token as Tokens.List, room, depth + 1)
          : renderBlock(token, room, depth + 1);
      if (!lines) continue;
      if (body.length > 0 && list.loose && token.type !== "list") body.push(BLANK);
      body.push(...lines);
    }
    if (body.length === 0) body.push(BLANK);
    if (index > 0 && list.loose) out.push(BLANK);
    out.push(...prefixLines(body, [marker, { text: " " }], [{ text: " ".repeat(markerWidth) }]));
  });
  return out;
}

type Align = "left" | "center" | "right" | null;

function alignCell(row: Line, width: number, align: Align): Line {
  const missing = width - lineWidth(row);
  if (missing <= 0) return row;
  if (align === "right") return [{ text: " ".repeat(missing) }, ...row];
  if (align === "center") {
    const left = Math.floor(missing / 2);
    return [{ text: " ".repeat(left) }, ...row, { text: " ".repeat(missing - left) }];
  }
  return padLine(row, width);
}

function renderTable(table: Tokens.Table, width: number): Line[] {
  const columns = table.header.length;
  if (columns === 0) return [];
  const header = table.header.map((cell) => inline(cell.tokens, { bold: true }, cell.text));
  const rows = table.rows.map((row) =>
    Array.from({ length: columns }, (_, c) => {
      const cell = row[c];
      return cell ? inline(cell.tokens, undefined, cell.text) : [];
    }),
  );
  const natural = Array.from({ length: columns }, (_, c) => {
    let widest = lineWidth(wrapInline(header[c]!, 10_000)[0] ?? []);
    for (const row of rows) {
      for (const ln of wrapInline(row[c]!, 10_000)) widest = Math.max(widest, lineWidth(ln));
    }
    return Math.max(1, widest);
  });

  // Each column costs its width plus two cells of padding and one border.
  const available = width - (3 * columns + 1);
  const MIN = 3;
  if (available < columns * MIN) return renderTableAsRecords(header, rows, width);

  const widths = [...natural];
  let total = widths.reduce((a, b) => a + b, 0);
  while (total > available) {
    // Take one cell from the widest column until the table fits.
    let widest = 0;
    for (let c = 1; c < columns; c += 1) if (widths[c]! > widths[widest]!) widest = c;
    if (widths[widest]! <= MIN) break;
    widths[widest]! -= 1;
    total -= 1;
  }
  if (total > available) return renderTableAsRecords(header, rows, width);

  const border = (left: string, mid: string, right: string): Line => [
    { text: left + widths.map((w) => "─".repeat(w + 2)).join(mid) + right, style: DIM },
  ];
  const renderRow = (cells: Segment[][]): { lines: Line[]; tall: boolean } => {
    const wrapped = cells.map((cell, c) => wrapInline(cell, widths[c]!));
    const height = Math.max(...wrapped.map((w) => w.length));
    const lines: Line[] = [];
    for (let r = 0; r < height; r += 1) {
      const ln: Line = [{ text: "│", style: DIM }];
      for (let c = 0; c < columns; c += 1) {
        const cellRow = wrapped[c]![r] ?? [];
        ln.push(
          { text: " " },
          ...alignCell(cellRow, widths[c]!, table.align[c] as Align),
          { text: " " },
          { text: "│", style: DIM },
        );
      }
      lines.push(compact(ln));
    }
    return { lines, tall: height > 1 };
  };

  const head = renderRow(header);
  const body = rows.map(renderRow);
  const separate = body.some((row) => row.tall);
  const out: Line[] = [border("┌", "┬", "┐"), ...head.lines, border("├", "┼", "┤")];
  body.forEach((row, index) => {
    if (index > 0 && separate) out.push(border("├", "┼", "┤"));
    out.push(...row.lines);
  });
  out.push(border("└", "┴", "┘"));
  return out;
}

/** A table too wide for the terminal: one `header: value` record per row. */
function renderTableAsRecords(header: Segment[][], rows: Segment[][][], width: number): Line[] {
  const out: Line[] = [];
  rows.forEach((row, index) => {
    if (index > 0) out.push(BLANK);
    row.forEach((cell, c) => {
      const label = (header[c] ?? []).map((s) => ({
        text: s.text.replace(/\n/g, " "),
        style: s.style,
      }));
      out.push(...wrapLine([...label, { text: ": ", style: DIM }, ...cell], width));
    });
  });
  if (rows.length === 0)
    out.push(
      ...wrapLine(
        header.flatMap((cell, c) => (c > 0 ? [{ text: " · " }, ...cell] : cell)),
        width,
      ),
    );
  return out;
}

function renderBlock(token: Token, width: number, depth: number): Line[] | null {
  switch (token.type) {
    case "space":
    case "def":
      return null;
    case "heading": {
      const heading = token as Tokens.Heading;
      const style: Style = heading.depth === 1 ? { bold: true, underline: true } : { bold: true };
      return wrapInline(inline(heading.tokens, style, heading.text), width);
    }
    case "paragraph": {
      const paragraph = token as Tokens.Paragraph;
      return wrapInline(inline(paragraph.tokens, undefined, paragraph.text), width);
    }
    case "text": {
      const text = token as Tokens.Text;
      return wrapInline(inline(text.tokens, undefined, text.text), width);
    }
    case "code": {
      const code = token as Tokens.Code;
      return renderCode(code.text, code.lang ?? "", width);
    }
    case "blockquote": {
      const quote = token as Tokens.Blockquote;
      const inner = renderBlocks(quote.tokens, Math.max(8, width - 2), depth);
      const bar: Line = [{ text: `${glyphs.bar} `, style: DIM }];
      return prefixLines(inner.length > 0 ? inner : [BLANK], bar, bar);
    }
    case "list":
      return renderList(token as Tokens.List, width, depth);
    case "hr":
      return [[{ text: glyphs.rule.repeat(Math.max(3, width)), style: DIM }]];
    case "table":
      return renderTable(token as Tokens.Table, width);
    case "html":
      return wrapLine([{ text: sanitize((token as Tokens.HTML).text).replace(/\n+$/, "") }], width);
    default: {
      const generic = token as Tokens.Generic;
      if (generic.tokens && generic.tokens.length > 0)
        return wrapInline(inline(generic.tokens, undefined, ""), width);
      const raw = sanitize(token.raw).replace(/\n+$/, "");
      return raw ? wrapLine([{ text: raw }], width) : null;
    }
  }
}

function renderBlocks(tokens: readonly Token[], width: number, depth: number): Line[] {
  const out: Line[] = [];
  for (const token of tokens) {
    const lines = renderBlock(token, width, depth);
    if (!lines) continue;
    if (out.length > 0) out.push(BLANK);
    out.push(...lines);
  }
  return out;
}

/** Tokenises Markdown, tolerating anything: on failure the text is one paragraph. */
export function tokenize(source: string): Token[] {
  try {
    return lexer(source);
  } catch {
    return [
      {
        type: "paragraph",
        raw: source,
        text: source,
        tokens: [{ type: "text", raw: source, text: source }],
      },
    ];
  }
}

// A numeric character reference, in every spelling that is read as one here.
const CHARACTER_REFERENCE = /&#(?:[xX]([0-9a-fA-F]+)|([0-9]+));/g;

/**
 * `reveal` for Markdown that a person is asked to approve, such as a plan:
 * the source to give to `renderMarkdown`, with nothing taken out of it.
 *
 * Markdown reads `&#13;` as the character it names. A reference to a
 * character that `reveal` would mark is replaced by that mark, so that it
 * shows the same whichever way the character was written.
 */
export function revealMarkdown(source: string): string {
  return reveal(source, "crlf").replace(
    CHARACTER_REFERENCE,
    (whole: string, hex: string | undefined, decimal: string | undefined) => {
      const code =
        hex === undefined ? Number.parseInt(decimal ?? "", 10) : Number.parseInt(hex, 16);
      if (Number.isNaN(code) || code > 0x10ffff) return whole;
      const character = String.fromCodePoint(code);
      return isHidden(character) ? reveal(character) : whole;
    },
  );
}

/**
 * Renders Markdown to styled lines no wider than `width`. Blocks are
 * separated by one blank line; there is no blank line first or last.
 */
export function renderMarkdown(source: string, width: number): Line[] {
  const room = Math.max(10, width);
  if (source.trim() === "") return [];
  try {
    return renderBlocks(tokenize(source), room, 0);
  } catch {
    return wrapLine([{ text: sanitize(source) }], room);
  }
}
