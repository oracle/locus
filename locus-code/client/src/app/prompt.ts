// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * What a message is sent as: its text, its pictures, and a link for every
 * file it mentions.
 */
import { resolve as resolvePath } from "node:path";
import { pathToFileURL } from "node:url";
import type { ContentBlock } from "@agentclientprotocol/sdk";
import { MENTION_PATTERN, unquoteMention } from "../input/mention";
import type { PromptImage } from "../state/types";

/**
 * The content blocks of a prompt. `knownFiles` are the files the engine has
 * offered after `@`: only a mention of one of them becomes a link, resolved
 * against `cwd`.
 */
export function promptBlocks(
  text: string,
  images: readonly PromptImage[],
  knownFiles: ReadonlySet<string>,
  cwd: string,
): ContentBlock[] {
  const blocks: ContentBlock[] = [{ type: "text", text }];
  // Picture k is the one `[Image #k]` in the text stands for.
  for (const image of images)
    blocks.push({ type: "image", mimeType: image.mimeType, data: image.data });
  const seen = new Set<string>();
  for (const match of text.matchAll(MENTION_PATTERN)) {
    // A quoted mention names the file exactly, escapes undone.
    let path = match[2] !== undefined ? unquoteMention(match[2]) : match[3]!;
    // Trailing punctuation belongs to the sentence unless the file has it.
    if (match[2] === undefined)
      while (!knownFiles.has(path) && /[.,;:!?)\]]$/.test(path)) path = path.slice(0, -1);
    if (!knownFiles.has(path) || seen.has(path)) continue;
    seen.add(path);
    blocks.push({
      type: "resource_link",
      uri: pathToFileURL(resolvePath(cwd, path)).href,
      name: path,
    });
  }
  return blocks;
}
