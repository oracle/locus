// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * Pictures for the message being written: pasted from the clipboard, or
 * dragged in as files.
 */
import { type EditorImage, type EditorState, attachedImages, insertImage } from "../input/buffer";
import { PICTURES_PER_MESSAGE, formatBytes } from "../input/pictures";
import { currentModel } from "../state/selectors";
import type { UiContext } from "./uiContext";

export class PictureInput {
  /** Pictures still being read from the clipboard or a file. */
  private picturesPending = 0;
  /** Enter was pressed while a picture was being read: send once it is in. */
  private submitWaiting = false;

  constructor(
    private readonly ui: UiContext,
    private readonly setEditor: (editor: EditorState) => void,
    private readonly submit: () => void,
  ) {}

  /** Takes back an Enter that was waiting for a picture. */
  stopWaiting(): void {
    this.submitWaiting = false;
  }

  /** True while a picture is still being read: the message waits and is sent once the picture is in. */
  holdSubmit(): boolean {
    if (this.picturesPending === 0) return false;
    this.submitWaiting = true;
    this.ui.hint("Adding the picture…");
    return true;
  }

  /** Whether a picture can go into the message now; says why when it cannot. */
  private takesPictures(): boolean {
    const app = this.ui.app();
    if (this.ui.state.shellMode) {
      this.ui.hint("A shell command takes no pictures");
      return false;
    }
    if (app.agent.image === false) {
      this.ui.controller.dispatch({
        type: "add_notice",
        severity: "warning",
        title: "Picture not attached",
        description: "This engine does not take pictures.",
      });
      return false;
    }
    if (app.session.status.vision === false) {
      const model = currentModel(app) || "This model";
      this.ui.controller.dispatch({
        type: "add_notice",
        severity: "warning",
        title: "Picture not attached",
        description: `${model} cannot see pictures. Choose another model with /model.`,
      });
      return false;
    }
    return true;
  }

  /** Puts a picture into the message at the cursor. False when the message is full. */
  private addPicture(picture: EditorImage): boolean {
    const { editor } = this.ui.state;
    if (attachedImages(editor) >= PICTURES_PER_MESSAGE) {
      this.ui.hint(`A message takes up to ${PICTURES_PER_MESSAGE} pictures`);
      return false;
    }
    this.ui.typedAt = this.ui.now();
    this.setEditor(insertImage(editor, picture));
    return true;
  }

  /** Runs a picture read; a message sent meanwhile waits for it. */
  private async reading(read: () => Promise<void>): Promise<void> {
    this.picturesPending += 1;
    try {
      await read();
    } catch {
      this.ui.hint("Could not read the picture");
    } finally {
      this.picturesPending -= 1;
      if (this.picturesPending === 0 && this.submitWaiting) {
        this.submitWaiting = false;
        this.submit();
      }
    }
  }

  /** Ctrl+V: attaches the picture on the system clipboard. `quiet` says nothing when there is none. */
  async pasteClipboardPicture(quiet: boolean): Promise<void> {
    const pictures = this.ui.options.pictures;
    if (!pictures) {
      if (!quiet) this.ui.hint("Pictures cannot be pasted here");
      return;
    }
    if (quiet) {
      if (
        this.ui.state.shellMode ||
        this.ui.app().agent.image === false ||
        this.ui.app().session.status.vision === false
      )
        return;
    } else if (!this.takesPictures()) {
      return;
    }
    await this.reading(async () => {
      const read = await pictures.clipboard();
      if (this.ui.state.closed) return;
      if (!read.ok) {
        if (!quiet) this.refused(read.message);
        return;
      }
      if (this.addPicture(read.picture))
        this.ui.hint(`Picture attached (${formatBytes(read.picture.bytes)})`);
    });
  }

  /** Picture files dragged into the terminal: each becomes a picture of the message. */
  async attachFiles(paths: string[]): Promise<void> {
    const pictures = this.ui.options.pictures;
    if (!pictures || !this.takesPictures()) return;
    await this.reading(async () => {
      let attached = 0;
      for (const path of paths) {
        const read = await pictures.file(path);
        if (this.ui.state.closed) return;
        if (!read.ok) this.refused(read.message);
        else if (this.addPicture(read.picture)) attached += 1;
        else break;
      }
      if (attached > 0)
        this.ui.hint(attached === 1 ? "Picture attached" : `${attached} pictures attached`);
    });
  }

  /** Says why a picture was not attached: briefly when there was none, on the record otherwise. */
  private refused(message: string): void {
    if (/^No picture\b/.test(message)) this.ui.hint(message);
    else
      this.ui.controller.dispatch({
        type: "add_notice",
        severity: "warning",
        title: "Picture not attached",
        description: message,
      });
  }
}
