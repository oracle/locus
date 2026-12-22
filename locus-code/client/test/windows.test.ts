// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * What differs on Windows, told to the code by name so that it is checked on
 * every system: how a path is shown, the key that suspends, and what is said
 * where there is no console.
 */
import { describe, expect, it } from "vitest";
import { helpRows } from "../src/app/report";
import { displayPath, isAbsolutePath, isWindowsPath, tildify } from "../src/render/format";
import { Suspender } from "../src/suspend";
import { noTerminal } from "../src/terminal";

describe("a path of Windows on the screen", () => {
  const home = "C:\\Users\\dev";

  it("is told from a path of the other kind", () => {
    expect(isWindowsPath("C:\\Users\\dev")).toBe(true);
    expect(isWindowsPath("d:/work")).toBe(true);
    expect(isWindowsPath("\\\\server\\share\\x")).toBe(true);
    expect(isWindowsPath("/home/dev")).toBe(false);
    expect(isWindowsPath("C:relative")).toBe(false);
    expect(isWindowsPath("src\\calc.py")).toBe(false);
    expect(isAbsolutePath("/home/dev")).toBe(true);
    expect(isAbsolutePath("C:\\Users\\dev")).toBe(true);
    expect(isAbsolutePath("src/calc.py")).toBe(false);
  });

  it("starts with ~ under the home folder, and keeps its own slashes", () => {
    expect(tildify("C:\\Users\\dev", home)).toBe("~");
    expect(tildify("C:\\Users\\dev\\project", home)).toBe("~\\project");
    expect(tildify("C:\\Users\\dev\\project\\src\\a.py", home)).toBe("~\\project\\src\\a.py");
    // The same folder in another case, or with the other slash, is the same folder.
    expect(tildify("c:\\users\\DEV\\project", home)).toBe("~\\project");
    expect(tildify("C:/Users/dev/project", home)).toBe("~/project");
    expect(tildify("C:\\Users\\dev\\project", "C:\\Users\\dev\\")).toBe("~\\project");
    // A folder that only starts the same way is another folder.
    expect(tildify("C:\\Users\\developer\\x", home)).toBe("C:\\Users\\developer\\x");
    expect(tildify("D:\\Users\\dev\\x", home)).toBe("D:\\Users\\dev\\x");
  });

  it("is shown from the workspace when it is inside it", () => {
    const cwd = "C:\\Users\\dev\\project";
    expect(displayPath("C:\\Users\\dev\\project\\src\\calc.py", cwd, home)).toBe("src\\calc.py");
    expect(displayPath("c:\\users\\dev\\project\\README.md", cwd, home)).toBe("README.md");
    expect(displayPath("C:\\Users\\dev\\other\\x.py", cwd, home)).toBe("~\\other\\x.py");
    expect(displayPath("D:\\data\\x.csv", cwd, home)).toBe("D:\\data\\x.csv");
    expect(displayPath(cwd, cwd, home)).toBe("~\\project");
  });

  it("leaves a path of macOS and Linux as it was shown before", () => {
    expect(tildify("/home/dev", "/home/dev")).toBe("~");
    expect(tildify("/home/dev/project", "/home/dev")).toBe("~/project");
    expect(tildify("/home/dev/project", "/home/dev/")).toBe("~/project");
    expect(tildify("/home/developer", "/home/dev")).toBe("/home/developer");
    expect(tildify("/Home/Dev/project", "/home/dev")).toBe("/Home/Dev/project");
    expect(tildify("/usr/bin", "")).toBe("/usr/bin");
    expect(displayPath("/w/src/a.py", "/w", "/home/dev")).toBe("src/a.py");
    expect(displayPath("/home/dev/x", "/w", "/home/dev")).toBe("~/x");
    expect(displayPath("/w2/a.py", "/w", "/home/dev")).toBe("/w2/a.py");
  });
});

describe("the key that suspends", () => {
  it("says that Windows cannot suspend, and lets go of nothing", async () => {
    const hints: string[] = [];
    let released = 0;
    const suspender = new Suspender(
      () => false,
      (text) => hints.push(text),
      "win32",
    );
    suspender.install();
    suspender.setRelease(() => {
      released += 1;
      return Promise.resolve({ resume: () => Promise.resolve() });
    });

    await suspender.suspend();

    expect(hints).toEqual(["Cannot suspend on Windows"]);
    expect(released).toBe(0);
  });

  it("says nothing while the client is leaving", async () => {
    const hints: string[] = [];
    const suspender = new Suspender(
      () => true,
      (text) => hints.push(text),
      "win32",
    );
    await suspender.suspend();
    expect(hints).toEqual([]);
  });

  it("is in /help where it works, and not on Windows", () => {
    const keys = (platform: NodeJS.Platform): string[] =>
      helpRows([], platform).map(([key]) => key);
    expect(keys("linux")).toContain("ctrl+z");
    expect(keys("darwin")).toContain("ctrl+z");
    expect(keys("win32")).not.toContain("ctrl+z");
    // Nothing else is taken out.
    expect(keys("linux").filter((key) => key !== "ctrl+z")).toEqual(keys("win32"));
  });
});

describe("started where there is no console", () => {
  it("names the terminals that work on Windows", () => {
    expect(noTerminal("linux")).toBe(
      "an interactive terminal is needed: standard input and output must be a TTY",
    );
    expect(noTerminal("win32")).toContain("standard input and output must be a TTY. On Windows,");
    expect(noTerminal("win32")).toContain("Windows Terminal, PowerShell or cmd");
  });
});
