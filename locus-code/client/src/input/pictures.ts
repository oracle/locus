// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * Pictures for a message: read from the system clipboard, or from a picture
 * file whose path was pasted (what a terminal types when a file is dragged
 * into it). The clipboard is reached through the programs each system ships
 * for it; the runner is injected, so everything here is tested without one.
 */
import { execFile } from "node:child_process";
import { readFileSync, statSync } from "node:fs";
import { homedir } from "node:os";
import { posix, win32 } from "node:path";
import { fileURLToPath } from "node:url";
import type { EditorImage } from "./buffer";
import { ShellWordsError, splitCommandLine } from "./shellwords";

/** The largest picture the engine takes, in bytes before encoding. */
export const PICTURE_MAX_BYTES = 5 * 1024 * 1024;
/** The most pictures one message carries. */
export const PICTURES_PER_MESSAGE = 10;
/** Read from the clipboard at most this much, to say how large a refused picture is. */
const CLIPBOARD_MAX_BYTES = 40 * 1024 * 1024;
const CLIPBOARD_TIMEOUT_MS = 5000;
const PICTURE_SUFFIX = /\.(?:png|jpe?g|gif|webp)$/i;
const NO_PICTURE = "No picture on the clipboard";

export type PictureRead = { ok: true; picture: EditorImage } | { ok: false; message: string };

/** What the composer needs to attach pictures. */
export interface PictureReader {
  /** The picture on the system clipboard. */
  clipboard(): Promise<PictureRead>;
  /** The picture files a pasted text names and nothing else; null when it is anything else. */
  dragged(text: string): string[] | null;
  file(path: string): Promise<PictureRead>;
}

export interface CommandResult {
  /** The exit status; null when the program did not run to its end. */
  code: number | null;
  stdout: Buffer;
  stderr: string;
  /** The program is not installed. */
  missing: boolean;
  timedOut: boolean;
  /** It wrote more than it was allowed to. */
  overflow: boolean;
}

export type CommandRunner = (
  command: string,
  args: readonly string[],
  limits: { timeoutMs: number; maxBytes: number },
) => Promise<CommandResult>;

export const runCommand: CommandRunner = (command, args, limits) =>
  new Promise((resolve) => {
    const child = execFile(
      command,
      [...args],
      {
        encoding: "buffer",
        timeout: limits.timeoutMs,
        maxBuffer: limits.maxBytes,
        windowsHide: true,
      },
      (error, stdout, stderr) => {
        const failure = error;
        const overflow = failure?.code === "ERR_CHILD_PROCESS_STDIO_MAXBUFFER";
        resolve({
          code: failure === null ? 0 : typeof failure.code === "number" ? failure.code : null,
          stdout,
          stderr: stderr.toString("utf8"),
          missing: failure?.code === "ENOENT",
          timedOut: failure?.killed === true && !overflow,
          overflow,
        });
      },
    );
    child.on("error", () => {});
    child.stdin?.end();
  });

export interface PictureFiles {
  /** The size of a regular file; null when the path is not one that can be read. */
  size(path: string): number | null;
  read(path: string): Buffer;
}

const realFiles: PictureFiles = {
  size(path) {
    try {
      const stat = statSync(path);
      return stat.isFile() ? stat.size : null;
    } catch {
      return null;
    }
  },
  read: (path) => readFileSync(path),
};

/** The picture type the bytes are, by their first bytes; null when they are no picture the engine takes. */
export function pictureType(bytes: Uint8Array): string | null {
  const starts = (...head: number[]): boolean =>
    head.every((value, index) => bytes[index] === value);
  if (starts(0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a)) return "image/png";
  if (starts(0xff, 0xd8, 0xff)) return "image/jpeg";
  if (
    starts(0x47, 0x49, 0x46, 0x38) &&
    (bytes[4] === 0x37 || bytes[4] === 0x39) &&
    bytes[5] === 0x61
  )
    return "image/gif";
  if (
    starts(0x52, 0x49, 0x46, 0x46) &&
    bytes[8] === 0x57 &&
    bytes[9] === 0x45 &&
    bytes[10] === 0x42 &&
    bytes[11] === 0x50
  )
    return "image/webp";
  return null;
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} bytes`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(bytes < 10 * 1024 ? 1 : 0)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function tooLarge(what: string, bytes: number | null): PictureRead {
  const size = bytes === null ? `over ${formatBytes(CLIPBOARD_MAX_BYTES)}` : formatBytes(bytes);
  return {
    ok: false,
    message: `${what} is ${size}; a picture may be up to ${formatBytes(PICTURE_MAX_BYTES)}. A smaller copy would work.`,
  };
}

/** Picture bytes as something to attach, or why not. `what` names them in a refusal. */
export function toPicture(bytes: Buffer, what: string): PictureRead {
  const mimeType = pictureType(bytes);
  if (mimeType === null)
    return { ok: false, message: `${what} is not a PNG, JPEG, GIF or WebP picture` };
  if (bytes.length > PICTURE_MAX_BYTES) return tooLarge(what, bytes.length);
  return { ok: true, picture: { mimeType, data: bytes.toString("base64"), bytes: bytes.length } };
}

/** Words of a pasted Windows command line: spaces separate, double quotes group, a backslash is a path separator. */
function windowsWords(text: string): string[] | null {
  if ((text.match(/"/g) ?? []).length % 2 === 1) return null;
  return [...text.matchAll(/"([^"]*)"|(\S+)/g)].map((match) => match[1] ?? match[2]!);
}

/**
 * The picture paths a pasted text consists of, by how they are written: one or
 * more absolute paths (or `file:` URLs, or `~/` paths) ending in a picture
 * suffix, quoted or backslash-escaped the way terminals write a dragged file.
 * Null when the text is anything else. Whether the files exist is not checked.
 */
export function picturePaths(
  text: string,
  platform: NodeJS.Platform = process.platform,
  home: string = homedir(),
): string[] | null {
  const trimmed = text.trim();
  if (trimmed === "" || trimmed.length > 16_384) return null;
  let words: string[] | null;
  if (platform === "win32") {
    words = windowsWords(trimmed);
  } else {
    try {
      words = splitCommandLine(trimmed);
    } catch (error) {
      if (error instanceof ShellWordsError) return null;
      throw error;
    }
  }
  if (words === null || words.length === 0) return null;
  const paths = platform === "win32" ? win32 : posix;
  const out: string[] = [];
  for (const word of words) {
    let path = word;
    if (/^file:\/\//i.test(path)) {
      try {
        path = fileURLToPath(path, { windows: platform === "win32" });
      } catch {
        return null;
      }
    } else if (path.startsWith("~/") || (platform === "win32" && path.startsWith("~\\"))) {
      path = paths.join(home, path.slice(2));
    }
    if (!paths.isAbsolute(path) || !PICTURE_SUFFIX.test(path)) return null;
    out.push(path);
  }
  return out;
}

// The clipboard, per system ---------------------------------------------------

/**
 * macOS. A copied file is on the clipboard as its location, and AppleScript
 * also reads plain text as one, so the location goes to standard error and is
 * used only when it names a picture file; the picture data, if any, is the
 * result: `«data PNGf89504E47…»`.
 */
const MAC_SCRIPT = [
  "try",
  'log "path:" & POSIX path of (the clipboard as «class furl»)',
  "end try",
  "try",
  "return the clipboard as «class PNGf»",
  "end try",
  'return "none"',
];

/** Windows: a copied file as `path:<location>`, a copied picture as `png:<base64>`, one per line. */
const WINDOWS_SCRIPT = [
  "Add-Type -AssemblyName System.Windows.Forms,System.Drawing",
  "$files = [System.Windows.Forms.Clipboard]::GetFileDropList()",
  "if ($files.Count -gt 0) { [Console]::Out.WriteLine('path:' + $files[0]) }",
  "$image = [System.Windows.Forms.Clipboard]::GetImage()",
  "if ($image -ne $null) { $stream = New-Object System.IO.MemoryStream; $image.Save($stream, [System.Drawing.Imaging.ImageFormat]::Png); [Console]::Out.WriteLine('png:' + [Convert]::ToBase64String($stream.ToArray())) }",
].join("; ");

/** Clipboard formats that are pictures, best first. */
const CLIPBOARD_TYPES = ["image/png", "image/jpeg", "image/webp", "image/gif"];

interface LinuxTool {
  command: string;
  /** What to install to have it. */
  package: string;
  types: string[];
  read(type: string): string[];
}

const WL_PASTE: LinuxTool = {
  command: "wl-paste",
  package: "wl-clipboard",
  types: ["--list-types"],
  read: (type) => ["--type", type],
};
const XCLIP: LinuxTool = {
  command: "xclip",
  package: "xclip",
  types: ["-selection", "clipboard", "-t", "TARGETS", "-o"],
  read: (type) => ["-selection", "clipboard", "-t", type, "-o"],
};

export interface PictureSourceOptions {
  platform?: NodeJS.Platform;
  env?: Record<string, string | undefined>;
  run?: CommandRunner;
  files?: PictureFiles;
  home?: string;
}

/** Reads pictures from the clipboard and from files on this machine. */
class PictureSource implements PictureReader {
  private readonly platform: NodeJS.Platform;
  private readonly env: Record<string, string | undefined>;
  private readonly run: CommandRunner;
  private readonly files: PictureFiles;
  private readonly home: string;
  private readonly limits = {
    timeoutMs: CLIPBOARD_TIMEOUT_MS,
    maxBytes: 2 * CLIPBOARD_MAX_BYTES + 65_536,
  };

  constructor(options: PictureSourceOptions) {
    this.platform = options.platform ?? process.platform;
    this.env = options.env ?? process.env;
    this.run = options.run ?? runCommand;
    this.files = options.files ?? realFiles;
    this.home = options.home ?? homedir();
  }

  async clipboard(): Promise<PictureRead> {
    try {
      if (this.platform === "darwin") return await this.mac();
      if (this.platform === "win32") return await this.windows("powershell.exe", true);
      return await this.linux();
    } catch {
      return { ok: false, message: "Cannot read the clipboard" };
    }
  }

  dragged(text: string): string[] | null {
    const paths = picturePaths(text, this.platform, this.home);
    if (paths === null || paths.some((path) => this.files.size(path) === null)) return null;
    return paths;
  }

  file(path: string): Promise<PictureRead> {
    return Promise.resolve(this.readFile(path));
  }

  private readFile(path: string): PictureRead {
    const name = (this.platform === "win32" ? win32 : posix).basename(path) || path;
    const size = this.files.size(path);
    if (size === null) return { ok: false, message: `Cannot read ${name}` };
    if (size > PICTURE_MAX_BYTES) return tooLarge(name, size);
    let bytes: Buffer;
    try {
      bytes = this.files.read(path);
    } catch {
      return { ok: false, message: `Cannot read ${name}` };
    }
    return toPicture(bytes, name);
  }

  /** A copied file, when it is a picture; null to look for picture data instead. */
  private copiedFile(path: string): PictureRead | null {
    const clean = path.trim();
    if (clean === "" || this.files.size(clean) === null) return null;
    const read = this.readFile(clean);
    // Too large is an answer; a file that is no picture is not.
    return read.ok || PICTURE_SUFFIX.test(clean) ? read : null;
  }

  private failed(result: CommandResult, program: string): PictureRead | null {
    if (result.missing)
      return { ok: false, message: `Cannot read the clipboard: ${program} was not found` };
    if (result.timedOut) return { ok: false, message: "Reading the clipboard took too long" };
    if (result.overflow) return tooLarge("The picture on the clipboard", null);
    return null;
  }

  private async mac(): Promise<PictureRead> {
    const result = await this.run(
      "osascript",
      MAC_SCRIPT.flatMap((line) => ["-e", line]),
      this.limits,
    );
    const problem = this.failed(result, "osascript");
    if (problem) return problem;
    const located = /^path:(.+)$/m.exec(result.stderr);
    const copied = located ? this.copiedFile(located[1]!) : null;
    if (copied) return copied;
    const data = /«data PNGf([0-9A-Fa-f]+)»/.exec(result.stdout.toString("utf8"));
    if (!data) return { ok: false, message: NO_PICTURE };
    return toPicture(Buffer.from(data[1]!, "hex"), "The picture on the clipboard");
  }

  private async windows(program: string, takeFiles: boolean): Promise<PictureRead> {
    const result = await this.run(
      program,
      ["-NoProfile", "-NonInteractive", "-STA", "-Command", WINDOWS_SCRIPT],
      this.limits,
    );
    const problem = this.failed(result, program);
    if (problem) return problem;
    const text = result.stdout.toString("utf8");
    const located = /^path:(.+)$/m.exec(text);
    const copied = takeFiles && located ? this.copiedFile(located[1]!) : null;
    if (copied) return copied;
    const data = /^png:([A-Za-z0-9+/=]+)\s*$/m.exec(text);
    if (!data) return { ok: false, message: NO_PICTURE };
    return toPicture(Buffer.from(data[1]!, "base64"), "The picture on the clipboard");
  }

  /** One Linux clipboard program: its picture, "none", or null when the program cannot be used. */
  private async linuxTool(tool: LinuxTool): Promise<PictureRead | null> {
    const listed = await this.run(tool.command, tool.types, {
      timeoutMs: CLIPBOARD_TIMEOUT_MS,
      maxBytes: 65_536,
    });
    if (listed.missing) return null;
    if (listed.timedOut) return { ok: false, message: "Reading the clipboard took too long" };
    // No display to talk to, or an empty clipboard: nothing here.
    if (listed.code !== 0) return { ok: false, message: NO_PICTURE };
    const offered = listed.stdout
      .toString("utf8")
      .split(/\r?\n/)
      .map((line) => line.trim());
    if (offered.includes("text/uri-list")) {
      const uris = await this.run(tool.command, tool.read("text/uri-list"), {
        timeoutMs: CLIPBOARD_TIMEOUT_MS,
        maxBytes: 65_536,
      });
      const first = uris.stdout
        .toString("utf8")
        .split(/\r?\n/)
        .find((line) => line.trim() !== "" && !line.startsWith("#"));
      const paths = first ? picturePaths(first.trim(), "linux", this.home) : null;
      const copied = paths?.length === 1 ? this.copiedFile(paths[0]!) : null;
      if (copied) return copied;
    }
    const type = CLIPBOARD_TYPES.find((candidate) => offered.includes(candidate));
    if (!type) return { ok: false, message: NO_PICTURE };
    const result = await this.run(tool.command, tool.read(type), this.limits);
    const problem = this.failed(result, tool.command);
    if (problem) return problem;
    if (result.code !== 0 || result.stdout.length === 0) return { ok: false, message: NO_PICTURE };
    return toPicture(result.stdout, "The picture on the clipboard");
  }

  private async linux(): Promise<PictureRead> {
    // Under WSL the clipboard is the Windows one.
    if (this.env["WSL_DISTRO_NAME"]) {
      const viaWindows = await this.windows("powershell.exe", false);
      if (viaWindows.ok || !viaWindows.message.endsWith("was not found")) return viaWindows;
    }
    const order = this.env["WAYLAND_DISPLAY"] ? [WL_PASTE, XCLIP] : [XCLIP, WL_PASTE];
    let answer: PictureRead | null = null;
    for (const tool of order) {
      const read = await this.linuxTool(tool);
      if (read === null) continue;
      if (read.ok) return read;
      // The first program that ran has the say, unless a later one finds a picture.
      answer ??= read;
    }
    return (
      answer ?? {
        ok: false,
        message: `To paste a picture, install ${order[0]!.package} (or ${order[1]!.package})`,
      }
    );
  }
}

export function createPictureSource(options: PictureSourceOptions = {}): PictureReader {
  return new PictureSource(options);
}
