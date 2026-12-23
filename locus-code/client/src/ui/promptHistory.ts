// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * Walking the history of what was sent, with Up and Down in the composer.
 */
import {
  type EditorImage,
  type EditorState,
  editorFromText,
  editorWithImages,
  imageLabels,
} from "../input/buffer";
import { historyNext, historyPrevious } from "../input/history";
import type { UiContext } from "./uiContext";

/** Pictures of the messages sent in this run are kept for the history, up to this much. */
const REMEMBERED_PICTURE_BYTES = 32 * 1024 * 1024;

export class PromptHistory {
  /** The pictures of messages sent in this run, by the text sent, for the history. */
  private readonly sentPictures = new Map<string, EditorImage[]>();
  /** The pictures of the draft that a walk through the history set aside. */
  private draftPictures: Pick<EditorState, "images" | "nextImage"> | null = null;

  constructor(private readonly ui: UiContext) {}

  /** Shows the entry before or after the one on the line. Returns its text; null at either end. */
  walk(direction: -1 | 1): string | null {
    const entries = this.ui.options.history.entries();
    const { editor, history, shellMode } = this.ui.state;
    const current = shellMode ? `!${editor.text}` : editor.text;
    const step =
      direction === -1 ? historyPrevious(entries, history, current) : historyNext(entries, history);
    if (!step) return null;
    const shell = step.text.startsWith("!");
    const text = shell ? step.text.slice(1) : step.text;
    // The draft keeps its pictures while the history is walked; an earlier
    // message shows with its own, when it was sent in this run. A label never
    // comes to mean a picture of another message.
    if (history.index === null)
      this.draftPictures = { images: editor.images, nextImage: editor.nextImage };
    let next: EditorState;
    if (step.cursor.index === null) {
      next = {
        ...editorFromText(text, editor),
        ...(this.draftPictures ?? { images: {}, nextImage: 1 }),
      };
      this.draftPictures = null;
    } else {
      const pictures = shell ? [] : (this.sentPictures.get(step.text) ?? []);
      next = editorWithImages(text, pictures, editor);
      if (!shell && pictures.length === 0 && imageLabels(text).length > 0)
        this.ui.hint("The pictures of this message are no longer attached");
    }
    // Walking back lands on the first row so the next Up keeps walking.
    this.ui.set({ editor: next, history: step.cursor, shellMode: shell, menu: null });
    return text;
  }

  /** Keeps the pictures of a sent message for when the history brings it back, newest first, within a budget. */
  remember(entry: string, images: EditorImage[]): void {
    this.sentPictures.delete(entry);
    if (images.length === 0) return;
    this.sentPictures.set(entry, images);
    let total = 0;
    for (const held of this.sentPictures.values()) for (const image of held) total += image.bytes;
    for (const [oldest, held] of this.sentPictures) {
      if (total <= REMEMBERED_PICTURE_BYTES || oldest === entry) break;
      for (const image of held) total -= image.bytes;
      this.sentPictures.delete(oldest);
    }
  }

  /** The draft was sent: its pictures went with it. */
  dropDraft(): void {
    this.draftPictures = null;
  }
}
