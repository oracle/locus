// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * The editing keys of every text field: the composer, a dialog's feedback
 * field, a question's free answer.
 */

import {
  type EditorState,
  backspace,
  deleteForward,
  deleteWordBackward,
  deleteWordBackwardAlnum,
  deleteWordForward,
  insertText,
  killToEnd,
  killToStart,
  moveLeft,
  moveLineEnd,
  moveLineStart,
  moveRight,
  moveWordLeft,
  moveWordRight,
  yank,
} from "../input/buffer";
import type { KeyEvent } from "../input/keys";

/** Applies an editing key to a text buffer; null when the key is not an editing key. */
export function applyEditKey(editor: EditorState, ev: KeyEvent): EditorState | null {
  if (ev.name === "text") return insertText(editor, ev.text);
  if (ev.name === "space" && !ev.ctrl && !ev.alt) return insertText(editor, " ");
  const word = ev.ctrl || ev.alt;
  switch (ev.name) {
    case "left":
      return word ? moveWordLeft(editor) : moveLeft(editor);
    case "right":
      return word ? moveWordRight(editor) : moveRight(editor);
    case "home":
      return moveLineStart(editor);
    case "end":
      return moveLineEnd(editor);
    case "backspace":
      return word ? deleteWordBackwardAlnum(editor) : backspace(editor);
    case "delete":
      return word ? deleteWordForward(editor) : deleteForward(editor);
    default:
      break;
  }
  if (ev.alt && !ev.ctrl) {
    if (ev.name === "b") return moveWordLeft(editor);
    if (ev.name === "f") return moveWordRight(editor);
    if (ev.name === "d") return deleteWordForward(editor);
    return null;
  }
  if (ev.ctrl && !ev.alt) {
    switch (ev.name) {
      case "a":
        return moveLineStart(editor);
      case "e":
        return moveLineEnd(editor);
      case "b":
        return moveLeft(editor);
      case "f":
        return moveRight(editor);
      case "d":
        return deleteForward(editor);
      case "h":
        return backspace(editor);
      case "w":
        return deleteWordBackward(editor);
      case "k":
        return killToEnd(editor);
      case "u":
        return killToStart(editor);
      case "y":
        return yank(editor);
      default:
        return null;
    }
  }
  return null;
}
