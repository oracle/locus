// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

import { describe, expect, it } from "vitest";
import {
  createPictureSource,
  formatBytes,
  PICTURE_MAX_BYTES,
  picturePaths,
  pictureType,
  type CommandResult,
  type CommandRunner,
  type PictureFiles,
} from "../src/input/pictures";

/** A valid 1x1 PNG. */
export const PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==",
  "base64",
);
const JPEG = Buffer.from([0xff, 0xd8, 0xff, 0xe0, 0x00, 0x10, 0x4a, 0x46, 0x49, 0x46, 0x00]);
const GIF = Buffer.from("GIF89a\u0001\u0000\u0001\u0000", "latin1");
const WEBP = Buffer.from("RIFF\u0024\u0000\u0000\u0000WEBPVP8 ", "latin1");

const ran = (stdout: Buffer | string = "", extra: Partial<CommandResult> = {}): CommandResult => ({
  code: 0,
  stdout: typeof stdout === "string" ? Buffer.from(stdout, "utf8") : stdout,
  stderr: "",
  missing: false,
  timedOut: false,
  overflow: false,
  ...extra,
});
const failed = (extra: Partial<CommandResult> = {}): CommandResult =>
  ran("", { code: 1, ...extra });
const absent = (): CommandResult => ran("", { code: null, missing: true });

/** A runner that answers by program and arguments, and notes what was run. */
function runner(answer: (command: string, args: readonly string[]) => CommandResult): {
  run: CommandRunner;
  calls: string[];
} {
  const calls: string[] = [];
  return {
    calls,
    run: async (command, args) => {
      calls.push([command, ...args].join(" "));
      return answer(command, args);
    },
  };
}

function files(held: Record<string, Buffer | number>): PictureFiles {
  return {
    size: (path) =>
      path in held ? (typeof held[path] === "number" ? held[path] : held[path]!.length) : null,
    read: (path) => {
      const content = held[path];
      if (!Buffer.isBuffer(content)) throw new Error("unreadable");
      return content;
    },
  };
}

const macData = (bytes: Buffer, type = "PNGf"): string =>
  `${"\n".repeat(160)}«data ${type}${bytes.toString("hex").toUpperCase()}»\n`;

describe("what counts as a picture", () => {
  it("tells the four types by their first bytes, whatever the name says", () => {
    expect(pictureType(PNG)).toBe("image/png");
    expect(pictureType(JPEG)).toBe("image/jpeg");
    expect(pictureType(GIF)).toBe("image/gif");
    expect(pictureType(WEBP)).toBe("image/webp");
    expect(pictureType(Buffer.from("<svg xmlns='http://www.w3.org/2000/svg'/>"))).toBeNull();
    expect(pictureType(Buffer.from("RIFF\u0024\u0000\u0000\u0000WAVEfmt ", "latin1"))).toBeNull();
    expect(pictureType(Buffer.alloc(0))).toBeNull();
  });

  it("writes sizes the way a person reads them", () => {
    expect(formatBytes(512)).toBe("512 bytes");
    expect(formatBytes(3566)).toBe("3.5 KB");
    expect(formatBytes(250_000)).toBe("244 KB");
    expect(formatBytes(7.3 * 1024 * 1024)).toBe("7.3 MB");
  });
});

describe("a picture file dragged into the terminal", () => {
  const home = "/Users/dev";

  it("reads the path however the terminal wrote it", () => {
    expect(picturePaths("/tmp/shot.png", "darwin", home)).toEqual(["/tmp/shot.png"]);
    expect(
      picturePaths(
        "/Users/dev/Desktop/Screenshot\\ 2026-12-17\\ at\\ 10.31.02.png ",
        "darwin",
        home,
      ),
    ).toEqual(["/Users/dev/Desktop/Screenshot 2026-12-17 at 10.31.02.png"]);
    expect(picturePaths("'/home/dev/My Pictures/it'\\''s here.JPG'", "linux", home)).toEqual([
      "/home/dev/My Pictures/it's here.JPG",
    ]);
    expect(picturePaths('"/home/dev/a \\"quoted\\" name.webp"', "linux", home)).toEqual([
      '/home/dev/a "quoted" name.webp',
    ]);
    expect(picturePaths("file:///home/dev/My%20Pictures/shot.gif", "linux", home)).toEqual([
      "/home/dev/My Pictures/shot.gif",
    ]);
    expect(picturePaths("~/Pictures/shot.jpeg", "darwin", home)).toEqual([
      "/Users/dev/Pictures/shot.jpeg",
    ]);
  });

  it("takes several files dragged at once", () => {
    expect(picturePaths("/tmp/one.png /tmp/two\\ b.jpg\n", "darwin", home)).toEqual([
      "/tmp/one.png",
      "/tmp/two b.jpg",
    ]);
  });

  it("reads Windows paths, where a backslash separates and never escapes", () => {
    expect(picturePaths("C:\\Users\\dev\\shot.png", "win32", "C:\\Users\\dev")).toEqual([
      "C:\\Users\\dev\\shot.png",
    ]);
    expect(
      picturePaths('"C:\\Users\\dev\\My Pictures\\shot.png"', "win32", "C:\\Users\\dev"),
    ).toEqual(["C:\\Users\\dev\\My Pictures\\shot.png"]);
    expect(picturePaths('"C:\\Users\\dev\\shot.png', "win32", "C:\\Users\\dev")).toBeNull();
  });

  it("leaves everything else to be pasted as text", () => {
    for (const text of [
      "",
      "shot.png",
      "./shot.png",
      "look at /tmp/shot.png",
      "/tmp/shot.png please",
      "/tmp/notes.txt",
      "/tmp/shot.png /tmp/notes.txt",
      "'/tmp/unterminated.png",
      "/tmp/trailing.png\\",
      "https://example.com/shot.png",
    ]) {
      expect(picturePaths(text, "darwin", home), text).toBeNull();
    }
  });

  it("becomes pictures only when every file is there", async () => {
    const source = createPictureSource({
      platform: "darwin",
      home,
      run: runner(() => failed()).run,
      files: files({ "/tmp/shot.png": PNG }),
    });
    expect(source.dragged("/tmp/shot.png")).toEqual(["/tmp/shot.png"]);
    expect(source.dragged("/tmp/shot.png /tmp/gone.png")).toBeNull();
    expect(source.dragged("/tmp/gone.png")).toBeNull();
    expect(await source.file("/tmp/shot.png")).toEqual({
      ok: true,
      picture: { mimeType: "image/png", data: PNG.toString("base64"), bytes: PNG.length },
    });
  });

  it("goes by what the file is, and refuses one over the limit with its size", async () => {
    const source = createPictureSource({
      platform: "linux",
      home,
      run: runner(() => failed()).run,
      files: files({
        "/tmp/really-a-jpeg.png": JPEG,
        "/tmp/notes.png": Buffer.from("just text"),
        "/tmp/huge.png": 7_654_321,
        "/tmp/locked.png": 10,
      }),
    });
    expect(await source.file("/tmp/really-a-jpeg.png")).toMatchObject({
      ok: true,
      picture: { mimeType: "image/jpeg" },
    });
    expect(await source.file("/tmp/notes.png")).toEqual({
      ok: false,
      message: "notes.png is not a PNG, JPEG, GIF or WebP picture",
    });
    expect(await source.file("/tmp/huge.png")).toEqual({
      ok: false,
      message: "huge.png is 7.3 MB; a picture may be up to 5.0 MB. A smaller copy would work.",
    });
    expect(await source.file("/tmp/locked.png")).toEqual({
      ok: false,
      message: "Cannot read locked.png",
    });
    expect(await source.file("/tmp/gone.png")).toEqual({
      ok: false,
      message: "Cannot read gone.png",
    });
  });
});

describe("the clipboard on macOS", () => {
  it("reads the picture data osascript prints, whatever comes before it", async () => {
    const { run, calls } = runner(() => ran(macData(PNG)));
    const read = await createPictureSource({
      platform: "darwin",
      run,
      files: files({}),
    }).clipboard();
    expect(read).toEqual({
      ok: true,
      picture: { mimeType: "image/png", data: PNG.toString("base64"), bytes: PNG.length },
    });
    expect(calls).toHaveLength(1);
    expect(calls[0]).toMatch(
      /^osascript -e try -e log "path:" & POSIX path of \(the clipboard as «class furl»\)/,
    );
    expect(calls[0]).toContain("return the clipboard as «class PNGf»");
  });

  it("takes a copied picture file as the file itself", async () => {
    const { run } = runner(() => ran("none\n", { stderr: "path:/Users/dev/Desktop/shot.jpg\n" }));
    const read = await createPictureSource({
      platform: "darwin",
      run,
      files: files({ "/Users/dev/Desktop/shot.jpg": JPEG }),
    }).clipboard();
    expect(read).toMatchObject({
      ok: true,
      picture: { mimeType: "image/jpeg", bytes: JPEG.length },
    });
  });

  it("is not misled by text that AppleScript reads as a location", async () => {
    // Plain text "." comes back as the location "/./"; a copied text file is a file, not a picture.
    const held = files({ "/Users/dev/notes.txt": Buffer.from("words") });
    const text = await createPictureSource({
      platform: "darwin",
      run: runner(() => ran("none\n", { stderr: "path:/./\n" })).run,
      files: held,
    }).clipboard();
    expect(text).toEqual({ ok: false, message: "No picture on the clipboard" });
    const file = await createPictureSource({
      platform: "darwin",
      run: runner(() => ran("none\n", { stderr: "path:/Users/dev/notes.txt\n" })).run,
      files: held,
    }).clipboard();
    expect(file).toEqual({ ok: false, message: "No picture on the clipboard" });
    // A location that is no picture does not hide picture data next to it.
    const both = await createPictureSource({
      platform: "darwin",
      run: runner(() => ran(macData(PNG), { stderr: "path:/Users/dev/notes.txt\n" })).run,
      files: held,
    }).clipboard();
    expect(both).toMatchObject({ ok: true, picture: { mimeType: "image/png" } });
  });

  it("says in one line why there is no picture", async () => {
    const source = (result: CommandResult) =>
      createPictureSource({ platform: "darwin", run: runner(() => result).run, files: files({}) });
    expect(await source(ran("none\n")).clipboard()).toEqual({
      ok: false,
      message: "No picture on the clipboard",
    });
    expect(await source(absent()).clipboard()).toEqual({
      ok: false,
      message: "Cannot read the clipboard: osascript was not found",
    });
    expect(await source(failed({ code: null, timedOut: true })).clipboard()).toEqual({
      ok: false,
      message: "Reading the clipboard took too long",
    });
    expect(await source(failed({ code: null, overflow: true })).clipboard()).toEqual({
      ok: false,
      message:
        "The picture on the clipboard is over 40.0 MB; a picture may be up to 5.0 MB. A smaller copy would work.",
    });
  });

  it("refuses a picture over the limit with its size", async () => {
    const big = Buffer.concat([PNG, Buffer.alloc(PICTURE_MAX_BYTES + 1024 * 1024)]);
    const read = await createPictureSource({
      platform: "darwin",
      run: runner(() => ran(macData(big))).run,
      files: files({}),
    }).clipboard();
    expect(read).toEqual({
      ok: false,
      message:
        "The picture on the clipboard is 6.0 MB; a picture may be up to 5.0 MB. A smaller copy would work.",
    });
  });

  it("never throws: a runner that fails is one more way of having no picture", async () => {
    const run: CommandRunner = async () => {
      throw new Error("spawn failed");
    };
    expect(
      await createPictureSource({ platform: "darwin", run, files: files({}) }).clipboard(),
    ).toEqual({ ok: false, message: "Cannot read the clipboard" });
  });
});

describe("the clipboard on Linux", () => {
  const wayland = { WAYLAND_DISPLAY: "wayland-0" };

  it("asks wl-paste what is there and takes the picture", async () => {
    const { run, calls } = runner((command, args) => {
      if (command !== "wl-paste") return absent();
      return args.includes("--list-types") ? ran("text/html\nimage/png\nimage/bmp\n") : ran(PNG);
    });
    const read = await createPictureSource({
      platform: "linux",
      env: wayland,
      run,
      files: files({}),
    }).clipboard();
    expect(read).toMatchObject({ ok: true, picture: { mimeType: "image/png", bytes: PNG.length } });
    expect(calls).toEqual(["wl-paste --list-types", "wl-paste --type image/png"]);
  });

  it("falls back to xclip when wl-paste is not installed, and the other way round under X11", async () => {
    const answer = (command: string, args: readonly string[]): CommandResult => {
      if (command !== "xclip") return absent();
      return args.includes("TARGETS") ? ran("TARGETS\nimage/jpeg\n") : ran(JPEG);
    };
    const underWayland = runner(answer);
    expect(
      await createPictureSource({
        platform: "linux",
        env: wayland,
        run: underWayland.run,
        files: files({}),
      }).clipboard(),
    ).toMatchObject({ ok: true, picture: { mimeType: "image/jpeg" } });
    expect(underWayland.calls).toEqual([
      "wl-paste --list-types",
      "xclip -selection clipboard -t TARGETS -o",
      "xclip -selection clipboard -t image/jpeg -o",
    ]);
    const underX11 = runner(answer);
    await createPictureSource({
      platform: "linux",
      env: {},
      run: underX11.run,
      files: files({}),
    }).clipboard();
    expect(underX11.calls[0]).toBe("xclip -selection clipboard -t TARGETS -o");
  });

  it("takes a picture file copied in a file manager", async () => {
    const { run } = runner((_command, args) => {
      if (args.includes("--list-types")) return ran("text/uri-list\ntext/plain\n");
      return ran("file:///home/dev/My%20Pictures/shot.webp\r\n");
    });
    const read = await createPictureSource({
      platform: "linux",
      env: wayland,
      run,
      files: files({ "/home/dev/My Pictures/shot.webp": WEBP }),
    }).clipboard();
    expect(read).toMatchObject({ ok: true, picture: { mimeType: "image/webp" } });
  });

  it("says what to install when neither program is there, and that there is no picture when one is", async () => {
    const none = createPictureSource({
      platform: "linux",
      env: wayland,
      run: runner(() => absent()).run,
      files: files({}),
    });
    expect(await none.clipboard()).toEqual({
      ok: false,
      message: "To paste a picture, install wl-clipboard (or xclip)",
    });
    const textOnly = createPictureSource({
      platform: "linux",
      env: {},
      run: runner((command) => (command === "xclip" ? ran("TARGETS\nUTF8_STRING\n") : absent()))
        .run,
      files: files({}),
    });
    expect(await textOnly.clipboard()).toEqual({
      ok: false,
      message: "No picture on the clipboard",
    });
    const empty = createPictureSource({
      platform: "linux",
      env: wayland,
      run: runner((command) => (command === "wl-paste" ? failed() : absent())).run,
      files: files({}),
    });
    expect(await empty.clipboard()).toEqual({ ok: false, message: "No picture on the clipboard" });
  });

  it("reads the Windows clipboard under WSL", async () => {
    const { run, calls } = runner((command) =>
      command === "powershell.exe"
        ? ran(`path:C:\\Users\\dev\\shot.png\r\npng:${PNG.toString("base64")}\r\n`)
        : absent(),
    );
    const read = await createPictureSource({
      platform: "linux",
      env: { WSL_DISTRO_NAME: "Ubuntu" },
      run,
      files: files({}),
    }).clipboard();
    expect(read).toMatchObject({ ok: true, picture: { mimeType: "image/png", bytes: PNG.length } });
    expect(calls).toHaveLength(1);
    expect(calls[0]).toMatch(/^powershell\.exe -NoProfile -NonInteractive -STA -Command /);
  });
});

describe("the clipboard on Windows", () => {
  it("takes the picture PowerShell writes as base64", async () => {
    const { run } = runner(() => ran(`png:${PNG.toString("base64")}\r\n`));
    expect(
      await createPictureSource({ platform: "win32", run, files: files({}) }).clipboard(),
    ).toMatchObject({ ok: true, picture: { mimeType: "image/png", bytes: PNG.length } });
  });

  it("takes a copied picture file, and says when there is nothing", async () => {
    const copied = runner(() => ran("path:C:\\Users\\dev\\shot.gif\r\n"));
    const read = await createPictureSource({
      platform: "win32",
      run: copied.run,
      files: files({ "C:\\Users\\dev\\shot.gif": GIF }),
    }).clipboard();
    expect(read).toMatchObject({ ok: true, picture: { mimeType: "image/gif" } });
    expect(
      await createPictureSource({
        platform: "win32",
        run: runner(() => ran("")).run,
        files: files({}),
      }).clipboard(),
    ).toEqual({ ok: false, message: "No picture on the clipboard" });
    expect(
      await createPictureSource({
        platform: "win32",
        run: runner(() => absent()).run,
        files: files({}),
      }).clipboard(),
    ).toEqual({
      ok: false,
      message: "Cannot read the clipboard: powershell.exe was not found",
    });
  });
});
