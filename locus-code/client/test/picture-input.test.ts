// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/** Pictures in the composer: pasting, dragging, and what is sent, queued and brought back. */
import type { ContentBlock } from "@agentclientprotocol/sdk";
import { describe, expect, it, vi } from "vitest";
import type { EngineConnection } from "../src/acp/connection";
import { Controller } from "../src/app/controller";
import type { EditorImage } from "../src/input/buffer";
import { memoryHistory, type HistoryStore } from "../src/input/history";
import type { KeyEvent } from "../src/input/keys";
import type { PictureRead, PictureReader } from "../src/input/pictures";
import type { NoticeItem } from "../src/state/types";
import { Interaction } from "../src/ui/interaction";

const key = (name: string, mods: Partial<KeyEvent> = {}): KeyEvent => ({
  name,
  text: "",
  ctrl: false,
  alt: false,
  shift: false,
  ...mods,
});
const text = (value: string): KeyEvent => key("text", { text: value });
const CTRL_V = key("v", { ctrl: true });
const picture = (name: string, bytes = name.length): EditorImage => ({
  mimeType: "image/png",
  data: Buffer.from(name).toString("base64"),
  bytes,
});
const got = (name: string): PictureRead => ({ ok: true, picture: picture(name) });

interface Rig {
  controller: Controller;
  interaction: Interaction;
  history: HistoryStore;
  /** What the next reads of the clipboard give, in order; "none" once they run out. */
  clipboard: PictureRead[];
  /** Set to make the next reads of the clipboard wait for the test. */
  slowClipboard: (() => Promise<PictureRead>) | null;
  clipboardReads(): number;
  /** Picture files that exist, by path. */
  files: Record<string, PictureRead>;
  type(value: string): void;
  press(...events: KeyEvent[]): void;
  /** Lets the reads in flight finish. */
  settle(): Promise<void>;
  editor(): string;
  hint(): string | null;
  notices(): { title: string; description: string }[];
  queue(): { text: string; shell: boolean; images: string[] }[];
}

/** A controller with no engine behind it: what is submitted waits in its queue. */
function rig(options: { reader?: boolean } = {}): Rig {
  const controller = new Controller({
    cwd: "/work",
    clientVersion: "0.1.0",
    schedule: (flush) => {
      flush();
    },
  });
  const history = memoryHistory();
  const clipboard: PictureRead[] = [];
  const files: Record<string, PictureRead> = {};
  let reads = 0;
  const pictures: PictureReader = {
    clipboard: async () => {
      reads += 1;
      if (r.slowClipboard) return r.slowClipboard();
      return clipboard.shift() ?? { ok: false, message: "No picture on the clipboard" };
    },
    dragged: (pasted) => {
      const paths = pasted.trim().split(/\s+/);
      return paths.length > 0 && paths.every((path) => path in files) ? paths : null;
    },
    file: async (path) => files[path] ?? { ok: false, message: `Cannot read ${path}` },
  };
  const interaction = new Interaction(controller, {
    history,
    fileDebounceMs: 0,
    pictures: options.reader === false ? undefined : pictures,
  });
  const name = (image: EditorImage): string => Buffer.from(image.data, "base64").toString();
  const r: Rig = {
    controller,
    interaction,
    history,
    clipboard,
    slowClipboard: null,
    clipboardReads: () => reads,
    files,
    type: (value) => {
      for (const character of value) interaction.handleKey(text(character));
    },
    press: (...events) => {
      for (const event of events) interaction.handleKey(event);
    },
    settle: async () => {
      for (let turn = 0; turn < 5; turn += 1) await Promise.resolve();
    },
    editor: () => interaction.getState().editor.text,
    hint: () => interaction.getState().hint?.text ?? null,
    notices: () =>
      controller
        .getState()
        .items.filter((item): item is NoticeItem => item.type === "notice")
        .map((item) => ({ title: item.title, description: item.description })),
    queue: () =>
      controller.getState().queue.map((entry) => ({
        text: entry.text,
        shell: entry.shell,
        images: entry.images.map(name),
      })),
  };
  return r;
}

describe("ctrl+v", () => {
  it("attaches the picture on the clipboard as a chip at the cursor", async () => {
    const r = rig();
    r.clipboard.push(got("screenshot"));
    r.type("what is wrong here");
    r.press(CTRL_V);
    await r.settle();
    expect(r.editor()).toBe("what is wrong here [Image #1] ");
    expect(r.hint()).toBe("Picture attached (10 bytes)");
    r.press(key("enter"));
    expect(r.queue()).toEqual([
      { text: "what is wrong here [Image #1] ", shell: false, images: ["screenshot"] },
    ]);
    expect(r.editor()).toBe("");
    expect(r.interaction.getState().editor.images).toEqual({});
  });

  it("says so, briefly, when the clipboard holds no picture, and leaves the text alone", async () => {
    const r = rig();
    r.type("draft");
    r.press(CTRL_V);
    await r.settle();
    expect(r.editor()).toBe("draft");
    expect(r.hint()).toBe("No picture on the clipboard");
    expect(r.notices()).toEqual([]);
  });

  it("puts a refusal on the record: a picture over the limit, with its size", async () => {
    const r = rig();
    r.clipboard.push({
      ok: false,
      message:
        "The picture on the clipboard is 7.3 MB; a picture may be up to 5.0 MB. A smaller copy would work.",
    });
    r.press(CTRL_V);
    await r.settle();
    expect(r.editor()).toBe("");
    expect(r.notices()).toEqual([
      {
        title: "Picture not attached",
        description:
          "The picture on the clipboard is 7.3 MB; a picture may be up to 5.0 MB. A smaller copy would work.",
      },
    ]);
  });

  it("does not attach when the model cannot see pictures, and says which model", async () => {
    const r = rig();
    r.clipboard.push(got("screenshot"));
    r.controller.dispatch({
      type: "status",
      status: { model: "oci:meta.llama-3.3-70b-instruct", vision: false },
    });
    r.press(CTRL_V);
    await r.settle();
    expect(r.clipboardReads()).toBe(0);
    expect(r.editor()).toBe("");
    expect(r.notices()).toEqual([
      {
        title: "Picture not attached",
        description:
          "oci:meta.llama-3.3-70b-instruct cannot see pictures. Choose another model with /model.",
      },
    ]);
    // Another model that can: the same key attaches.
    r.controller.dispatch({
      type: "status",
      status: { model: "oci:openai.gpt-4.1", vision: true },
    });
    r.press(CTRL_V);
    await r.settle();
    expect(r.editor()).toBe("[Image #1] ");
  });

  it("does not attach when the engine takes no pictures", async () => {
    const r = rig();
    r.clipboard.push(got("screenshot"));
    r.controller.dispatch({
      type: "agent_info",
      name: "old",
      version: "1",
      engine: "",
      sdk: "",
      image: false,
    });
    r.press(CTRL_V);
    await r.settle();
    expect(r.clipboardReads()).toBe(0);
    expect(r.notices()).toEqual([
      { title: "Picture not attached", description: "This engine does not take pictures." },
    ]);
  });

  it("is not for a shell command", async () => {
    const r = rig();
    r.clipboard.push(got("screenshot"));
    r.type("!ls");
    r.press(CTRL_V);
    await r.settle();
    expect(r.editor()).toBe("ls");
    expect(r.hint()).toBe("A shell command takes no pictures");
    expect(r.clipboardReads()).toBe(0);
  });

  it("stops at ten pictures in one message", async () => {
    const r = rig();
    for (let index = 0; index < 11; index += 1) {
      r.clipboard.push(got(`p${index}`));
      r.press(CTRL_V);
      await r.settle();
    }
    expect(r.editor().match(/\[Image #\d+\]/g)).toHaveLength(10);
    expect(r.hint()).toBe("A message takes up to 10 pictures");
    // One taken out makes room for another.
    r.press(key("backspace"), key("backspace"));
    expect(r.editor().match(/\[Image #\d+\]/g)).toHaveLength(9);
    r.clipboard.push(got("late"));
    r.press(CTRL_V);
    await r.settle();
    r.press(key("enter"));
    expect(r.queue()[0]!.images).toEqual([
      "p0",
      "p1",
      "p2",
      "p3",
      "p4",
      "p5",
      "p6",
      "p7",
      "p8",
      "late",
    ]);
  });

  it("does nothing new without a picture source", async () => {
    const r = rig({ reader: false });
    r.type("draft");
    r.press(CTRL_V);
    await r.settle();
    expect(r.editor()).toBe("draft");
    expect(r.hint()).toBe("Pictures cannot be pasted here");
  });

  it("holds a message sent while the picture is still being read, so the picture goes with it", async () => {
    const r = rig();
    let release: (read: PictureRead) => void = () => {};
    r.slowClipboard = () => new Promise((resolve) => (release = resolve));
    r.type("look");
    r.press(CTRL_V, key("enter"));
    expect(r.queue()).toEqual([]);
    expect(r.hint()).toBe("Adding the picture…");
    release(got("slow"));
    await r.settle();
    expect(r.queue()).toEqual([{ text: "look [Image #1] ", shell: false, images: ["slow"] }]);
  });

  it("takes the held enter back when the person goes on typing or clears the input", async () => {
    const typing = rig();
    let release: (read: PictureRead) => void = () => {};
    typing.slowClipboard = () => new Promise((resolve) => (release = resolve));
    typing.type("look");
    typing.press(CTRL_V, key("enter"));
    typing.type(" closer");
    release(got("slow"));
    await typing.settle();
    expect(typing.queue()).toEqual([]);
    expect(typing.editor()).toBe("look closer [Image #1] ");

    const cleared = rig();
    cleared.slowClipboard = () => new Promise((resolve) => (release = resolve));
    cleared.type("look");
    cleared.press(CTRL_V, key("enter"), key("c", { ctrl: true }));
    release(got("slow"));
    await cleared.settle();
    expect(cleared.queue()).toEqual([]);
  });

  it("answers to alt+v as well, for terminals that keep ctrl+v to themselves", async () => {
    const r = rig();
    r.clipboard.push(got("screenshot"));
    r.press(key("v", { alt: true }));
    await r.settle();
    expect(r.editor()).toBe("[Image #1] ");
    // Both held at once is some other chord.
    r.press(key("v", { ctrl: true, alt: true }));
    await r.settle();
    expect(r.clipboardReads()).toBe(1);
  });
});

describe("pasted text", () => {
  it("becomes a picture when it is the path of a picture file dragged in", async () => {
    const r = rig();
    r.files["/tmp/shot.png"] = got("dragged");
    r.type("see");
    r.interaction.handlePaste("/tmp/shot.png ");
    await r.settle();
    expect(r.editor()).toBe("see [Image #1] ");
    expect(r.hint()).toBe("Picture attached");
    r.press(key("enter"));
    expect(r.queue()).toEqual([{ text: "see [Image #1] ", shell: false, images: ["dragged"] }]);
  });

  it("takes several files, and puts the ones it cannot take on the record", async () => {
    const r = rig();
    r.files["/tmp/a.png"] = got("a");
    r.files["/tmp/huge.png"] = {
      ok: false,
      message: "huge.png is 7.3 MB; a picture may be up to 5.0 MB. A smaller copy would work.",
    };
    r.files["/tmp/b.jpg"] = got("b");
    r.interaction.handlePaste("/tmp/a.png /tmp/huge.png /tmp/b.jpg");
    await r.settle();
    expect(r.editor()).toBe("[Image #1] [Image #2] ");
    expect(r.hint()).toBe("2 pictures attached");
    expect(r.notices()).toEqual([
      {
        title: "Picture not attached",
        description:
          "huge.png is 7.3 MB; a picture may be up to 5.0 MB. A smaller copy would work.",
      },
    ]);
  });

  it("stays text when it is anything else, or when the model cannot see pictures", async () => {
    const r = rig();
    r.files["/tmp/shot.png"] = got("dragged");
    r.interaction.handlePaste("see /tmp/shot.png");
    await r.settle();
    expect(r.editor()).toBe("see /tmp/shot.png");
    r.press(key("c", { ctrl: true }));
    // In shell mode a path is an argument.
    r.type("!file ");
    r.interaction.handlePaste("/tmp/shot.png");
    await r.settle();
    expect(r.editor()).toBe("file /tmp/shot.png");
    expect(r.interaction.getState().shellMode).toBe(true);
  });

  it("refuses a dragged picture for a model that cannot see it", async () => {
    const r = rig();
    r.files["/tmp/shot.png"] = got("dragged");
    r.controller.dispatch({
      type: "status",
      status: { model: "oci:meta.llama-3.3-70b-instruct", vision: false },
    });
    r.interaction.handlePaste("/tmp/shot.png");
    await r.settle();
    expect(r.editor()).toBe("");
    expect(r.notices()).toEqual([
      {
        title: "Picture not attached",
        description:
          "oci:meta.llama-3.3-70b-instruct cannot see pictures. Choose another model with /model.",
      },
    ]);
  });

  it("looks for a picture when the terminal pastes nothing, and says nothing when there is none", async () => {
    const r = rig();
    r.interaction.handlePaste("");
    await r.settle();
    expect(r.clipboardReads()).toBe(1);
    expect(r.hint()).toBeNull();
    r.clipboard.push(got("from an empty paste"));
    r.interaction.handlePaste("");
    await r.settle();
    expect(r.editor()).toBe("[Image #1] ");
  });

  it("still pastes text as before", () => {
    const r = rig();
    r.interaction.handlePaste("two\nlines");
    expect(r.editor()).toBe("two\nlines");
    const big = "row\n".repeat(60);
    r.interaction.handlePaste(big);
    expect(r.editor()).toBe("two\nlines[Pasted text #1 +61 lines]");
  });
});

describe("what is sent", () => {
  it("sends only the pictures the text still refers to, renumbered", async () => {
    const r = rig();
    r.clipboard.push(got("one"), got("two"));
    r.press(CTRL_V);
    await r.settle();
    r.press(CTRL_V);
    await r.settle();
    expect(r.editor()).toBe("[Image #1] [Image #2] ");
    // The first chip is deleted: home, then delete removes it as one unit.
    r.press(key("home"), key("delete"));
    expect(r.editor()).toBe(" [Image #2] ");
    r.type("x");
    r.press(key("enter"));
    expect(r.queue()).toEqual([{ text: "x [Image #1] ", shell: false, images: ["two"] }]);
  });

  it("sends no picture with a shell command or after the text was cleared", async () => {
    const r = rig();
    r.clipboard.push(got("one"), got("two"));
    r.press(CTRL_V);
    await r.settle();
    r.press(key("c", { ctrl: true }));
    r.type("plain words");
    r.press(key("enter"));
    r.press(CTRL_V);
    await r.settle();
    r.press(key("home"), text("!echo "), key("enter"));
    expect(r.queue()).toEqual([
      { text: "plain words", shell: false, images: [] },
      { text: "echo [Image #1] ", shell: true, images: [] },
    ]);
  });

  it("gives a queued message back for editing with its pictures", async () => {
    const r = rig();
    r.clipboard.push(got("one"));
    r.type("first");
    r.press(CTRL_V);
    await r.settle();
    r.press(key("enter"));
    expect(r.queue()).toHaveLength(1);
    r.press(key("up"));
    expect(r.queue()).toEqual([]);
    expect(r.editor()).toBe("first [Image #1] ");
    expect(Object.keys(r.interaction.getState().editor.images)).toEqual(["1"]);
    r.type("again");
    r.press(key("enter"));
    expect(r.queue()).toEqual([{ text: "first [Image #1] again", shell: false, images: ["one"] }]);
  });
});

describe("the history", () => {
  it("brings a message of this run back with its pictures, and the draft back with its own", async () => {
    const r = rig();
    r.clipboard.push(got("sent"), got("draft"));
    r.type("earlier");
    r.press(CTRL_V);
    await r.settle();
    r.press(key("enter"));
    r.controller.dispatch({ type: "queue_pop" });

    r.type("now");
    r.press(CTRL_V);
    await r.settle();
    expect(r.editor()).toBe("now [Image #1] ");
    r.press(key("up"));
    expect(r.editor()).toBe("earlier [Image #1] ");
    r.press(key("down"));
    expect(r.editor()).toBe("now [Image #1] ");
    r.press(key("enter"));
    expect(r.queue()).toEqual([{ text: "now [Image #1] ", shell: false, images: ["draft"] }]);
    r.controller.dispatch({ type: "queue_pop" });

    // The earlier message again, sent as it was: its own picture, not the draft's.
    r.press(key("up"), key("up"));
    expect(r.editor()).toBe("earlier [Image #1] ");
    r.press(key("enter"));
    expect(r.queue()).toEqual([{ text: "earlier [Image #1] ", shell: false, images: ["sent"] }]);
  });

  it("sends no picture for a label whose picture is gone, and says so when it comes back", async () => {
    const controller = new Controller({
      cwd: "/work",
      clientVersion: "0.1.0",
      schedule: (flush) => {
        flush();
      },
    });
    const pictures: PictureReader = {
      clipboard: async () => got("new"),
      dragged: () => null,
      file: async () => ({ ok: false, message: "" }),
    };
    // From an earlier run: the label is in the history, the picture is not.
    const interaction = new Interaction(controller, {
      history: memoryHistory(["what is in [Image #1]?"]),
      fileDebounceMs: 0,
      pictures,
    });
    interaction.handleKey(key("up"));
    expect(interaction.getState().editor.text).toBe("what is in [Image #1]?");
    expect(interaction.getState().hint?.text).toBe(
      "The pictures of this message are no longer attached",
    );
    interaction.handleKey(key("enter"));
    expect(
      controller
        .getState()
        .queue.map((entry) => ({ text: entry.text, images: entry.images.length })),
    ).toEqual([{ text: "what is in [Image #1]?", images: 0 }]);

    // With a picture pasted next to it, the old label does not come to mean the new picture.
    interaction.handleKey(key("up"));
    interaction.handleKey(CTRL_V);
    for (let turn = 0; turn < 5; turn += 1) await Promise.resolve();
    expect(interaction.getState().editor.text).toBe("what is in [Image #1]? [Image #2] ");
    interaction.handleKey(key("enter"));
    const last = controller.getState().queue.at(-1)!;
    expect(last.text).toBe("what is in [Image #1: not attached]? [Image #1] ");
    expect(last.images).toHaveLength(1);
  });

  it("does not carry the draft's pictures into an earlier message", async () => {
    const r = rig();
    const earlier = memoryHistory(["see [Image #1]"]);
    const interaction = new Interaction(r.controller, {
      history: earlier,
      fileDebounceMs: 0,
      pictures: {
        clipboard: async () => got("draft"),
        dragged: () => null,
        file: async () => ({ ok: false, message: "" }),
      },
    });
    interaction.handleKey(CTRL_V);
    await r.settle();
    expect(interaction.getState().editor.text).toBe("[Image #1] ");
    interaction.handleKey(key("up"));
    expect(interaction.getState().editor.text).toBe("see [Image #1]");
    interaction.handleKey(key("enter"));
    expect(r.controller.getState().queue.map((entry) => entry.images.length)).toEqual([0]);
  });
});

describe("on the wire", () => {
  /** A controller on an engine that records the prompts it is sent. */
  async function wired(): Promise<{
    controller: Controller;
    prompts: ContentBlock[][];
    statusAsked: () => number;
  }> {
    const prompts: ContentBlock[][] = [];
    let statusAsked = 0;
    const connection = {
      closed: new Promise<void>(() => {}),
      isClosed: false,
      close: () => {},
      initialize: async () => ({ name: "fake", version: "1", engine: "", sdk: "", image: true }),
      newSession: async () => ({
        sessionId: "s1",
        modes: null,
        configOptions: [
          {
            id: "model",
            name: "Model",
            category: "model",
            currentValue: "m1",
            options: [
              { value: "m1", name: "M1" },
              { value: "m2", name: "M2" },
            ],
          },
        ],
        meta: { vision: true },
      }),
      setConfigOption: async (_session: string, _id: string, value: string) => [
        {
          id: "model",
          name: "Model",
          category: "model",
          currentValue: value,
          options: [
            { value: "m1", name: "M1" },
            { value: "m2", name: "M2" },
          ],
        },
      ],
      status: async () => {
        statusAsked += 1;
        return { vision: false };
      },
      prompt: async (_session: string, blocks: ContentBlock[]) => {
        prompts.push(blocks);
        return { stopReason: "end_turn", error: null };
      },
      cancel: async () => {},
    };
    const controller = new Controller({
      cwd: "/work",
      clientVersion: "0.1.0",
      schedule: (flush) => {
        flush();
      },
    });
    controller.attach(connection as unknown as EngineConnection);
    await controller.start({});
    return { controller, prompts, statusAsked: () => statusAsked };
  }

  it("sends the text, then one image block per picture in label order", async () => {
    const w = await wired();
    expect(w.controller.getState().agent.image).toBe(true);
    w.controller.submit("compare [Image #1] with [Image #2]", {
      images: [picture("before"), { mimeType: "image/jpeg", data: "AAAA", bytes: 3 }],
    });
    await vi.waitFor(() => {
      expect(w.prompts).toHaveLength(1);
    });
    expect(w.prompts[0]).toEqual([
      { type: "text", text: "compare [Image #1] with [Image #2]" },
      { type: "image", mimeType: "image/png", data: Buffer.from("before").toString("base64") },
      { type: "image", mimeType: "image/jpeg", data: "AAAA" },
    ]);
    // The transcript shows the message with its labels.
    expect(
      w.controller
        .getState()
        .items.some(
          (item) => item.type === "user" && item.text === "compare [Image #1] with [Image #2]",
        ),
    ).toBe(true);
  });

  it("sends a plain message as a single text block, as before", async () => {
    const w = await wired();
    w.controller.submit("no pictures here, only the label [Image #1]");
    await vi.waitFor(() => {
      expect(w.prompts).toHaveLength(1);
    });
    expect(w.prompts[0]).toEqual([
      { type: "text", text: "no pictures here, only the label [Image #1]" },
    ]);
  });

  it("asks again whether the model can see pictures when the model changes", async () => {
    const w = await wired();
    expect(w.controller.getState().session.status.vision).toBe(true);
    await w.controller.setModel("m2");
    expect(w.statusAsked()).toBe(1);
    expect(w.controller.getState().session.status.vision).toBe(false);
  });
});
