// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

import { resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { afterEach, describe, expect, it } from "vitest";
import { memoryHistory } from "../src/input/history";
import type { PictureRead, PictureReader } from "../src/input/pictures";
import { textWidth } from "../src/render/text";
import { suggestionsOption } from "../src/state/selectors";
import { DIALOG_GUARD_MS } from "../src/ui/typeAhead";
import { closeSessions, KEY, startSession, widestLine } from "./harness";

afterEach(async () => {
  await closeSessions();
});

/** The address of a file of the session's folder: on Windows it names the drive too. */
function fileAddress(path: string): string {
  return pathToFileURL(resolve(path)).href;
}

describe("first screen", () => {
  it("shows the banner, the composer and the status row", async () => {
    const s = await startSession();
    const screen = s.screen();
    expect(screen).toContain("Locus Code");
    expect(screen).toContain("v0.1.0");
    expect(screen).toContain("model oci:openai.gpt-4.1");
    expect(screen).toContain("mode  Ask before changes");
    expect(screen).toContain("cwd   ~/project");
    expect(screen).toContain("/help for commands · @ to mention a file · ! to run a command");
    // The example is the first the engine read from the project's git.
    expect(s.live()).toMatch(
      /│ > Try "review my changes to src\/auth\/login\.py" {2}tab to use it/,
    );
    expect(s.live()).toContain("gpt-4.1 · 1% context");
    // The default mode shows no indicator.
    expect(s.live()).not.toContain("shift+tab");
  });

  it("applies --model and --mode when the session opens", async () => {
    const s = await startSession({ start: { model: "oci:xai.grok-code-fast-1", mode: "plan" } });
    await s.waitFor("plan mode on");
    expect(s.screen()).toContain("model oci:xai.grok-code-fast-1");
    expect(s.live()).toContain("⏸ plan mode on (shift+tab to cycle)");
    expect(s.live()).toContain("grok-code-fast-1");
  });

  it("shows the guess at the next message after a turn, and tab or → puts it in the prompt", async () => {
    const s = await startSession();
    await s.submit("suggest");
    await s.waitFor(/│ > yes, run the tests {2}tab to use it/);
    expect(s.live()).not.toContain("Try");

    await s.send(KEY.tab);
    await s.waitFor(() => s.interaction.getState().editor.text === "yes, run the tests");
    // Nothing was sent by itself.
    expect(s.controller.getState().turn.running).toBe(false);

    // Emptied again, the prompt shows the same guess, and → takes it too.
    for (const _ of "yes, run the tests") await s.send(KEY.backspace);
    await s.waitFor(/│ > yes, run the tests {2}tab to use it/);
    await s.send(KEY.right);
    await s.waitFor(() => s.interaction.getState().editor.text === "yes, run the tests");

    // The next turn takes the guess back: with no new one, the examples come again.
    await s.send(KEY.enter);
    await s.waitFor(() => s.controller.getState().suggestion === null);
    await s.waitFor(() => !s.controller.getState().turn.running);
    await s.waitFor(/│ > Try ".+" {2}tab to use it/);
  });

  it("sends the prompt given on the command line as the first turn", async () => {
    const s = await startSession({ start: { prompt: "explain the session code" } });
    await s.waitFor("That is the whole fix");
    expect(s.screen()).toContain("> explain the session code");
  });
});

describe("a streamed answer", () => {
  it("renders thinking, Markdown, a table and code", async () => {
    const s = await startSession();
    await s.submit("hello");
    await s.waitFor("That is the whole fix");
    await s.waitFor(() => !s.controller.getState().turn.running);
    const screen = s.screen();
    expect(screen).toContain("> hello");
    // A thought that took under a second gives no duration.
    expect(screen).toMatch(/∴ Thought( for \d+(\.\d+)?m?s)?\n/);
    expect(screen).toContain("● Session handling");
    expect(screen).toContain("  The login flow keeps its state in two places");
    expect(screen).toContain("  • The cookie is renewed on every request");
    expect(screen).toContain("    ◦ so a long-lived tab outlives its row");
    expect(screen).toContain("session docs (https://example.com/docs/session)");
    expect(screen).toContain("│ src/auth/login.py   │ issues the cookie    │   120 │");
    expect(screen).toContain("    python\n    def refresh(session):");
    expect(screen).toContain("  │ Renewing both in one place removes the drift.");
    // Markdown markers are gone.
    expect(screen).not.toContain("**");
    expect(screen).not.toContain("```");
    // The cost appears once it is above zero; the composer is back.
    expect(s.live()).toMatch(/gpt-4\.1 · \d+% context · \$0\.\d+/);
    // Nothing is printed twice.
    expect(screen.split("● Session handling")).toHaveLength(2);
    expect(screen.split("That is the whole fix")).toHaveLength(2);
  });

  it("shows a working line with the time, tokens and how to stop", async () => {
    const s = await startSession({ delay: 40 });
    await s.submit("hello");
    await s.waitFor(/[⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏] (Thinking|Writing|Working|Reasoning)… \(\d+s/);
    expect(s.screen()).toContain("esc to interrupt");
    await s.send(KEY.escape);
    await s.waitFor(() => !s.controller.getState().turn.running);
  });
});

describe("permission dialog", () => {
  it("allows once: shows the proposed change, then the finished one", async () => {
    const s = await startSession();
    await s.submit("edit");
    await s.waitFor("Do you want to proceed?");
    const dialog = s.live();
    expect(dialog).toContain("╭─ Edit file ─");
    // Before approval nothing has happened: the wording says what would.
    expect(dialog).toContain("Update src/auth/session.py (2 additions, 1 removal)");
    expect(dialog).not.toContain("Updated");
    expect(dialog).toContain("8 +     session.expires_at = time.time() + TTL");
    expect(dialog).toContain("❯ 1. Yes");
    expect(dialog).toContain("  2. Yes, and don't ask again for Edit(src/auth/session.py)");
    expect(dialog).toContain("  3. No, and tell the agent what to do instead");
    expect(dialog).toContain("enter to confirm · esc to cancel");
    // A reason that only restates the title is left out.
    expect(dialog).not.toContain("changes a file");
    // The transcript says the call waits.
    expect(s.screen()).toContain("Waiting for your answer…");

    await s.send(KEY.enter);
    await s.waitFor("Done. refresh() now renews");
    const screen = s.screen();
    expect(screen).toContain("● Edit(src/auth/session.py)");
    expect(screen).toContain("⎿  Updated 2 lines");
    expect(screen).toContain("Updated src/auth/session.py with 2 additions and 1 removal");
    expect(screen).toContain("12 -     return session.expires_at < time.time()");
    expect(screen).toContain("13 +     return session.expires_at <= time.time()");
    expect(screen).not.toContain("Do you want to proceed?");
  });

  it("allows always: the second call is not asked", async () => {
    const s = await startSession();
    await s.submit("bash");
    await s.waitFor("Do you want to proceed?");
    expect(s.live()).toContain("╭─ Bash command ─");
    expect(s.live()).toContain("npm test");
    await s.send(KEY.down);
    await s.waitFor("❯ 2. Yes, and don't ask again for npm test");
    await s.send(KEY.enter);
    await s.waitFor("All 60 tests pass.");
    const first = s.screen();
    expect(first).toContain("⎿  exit 0 · 2.3s");
    expect(first).toContain("… +55 lines (ctrl+o to expand)");
    expect(first).toContain("60 passed in 2.3s");

    await s.submit("bash");
    await s.waitFor(() => s.screen().split("All 60 tests pass.").length === 3);
    expect(s.screen()).not.toContain("Do you want to proceed?");
  });

  it("picks an option by its number, then confirms with enter", async () => {
    const s = await startSession();
    await s.submit("bash");
    await s.waitFor("Do you want to proceed?");
    await s.send("2");
    await s.waitFor("❯ 2. Yes");
    // The number alone only moves the selection.
    expect(s.controller.getState().permissions).toHaveLength(1);
    await s.send("1");
    await s.waitFor("❯ 1. Yes");
    await s.send(KEY.enter);
    await s.waitFor("All 60 tests pass.");
  });

  it("declines with feedback: enter on the option opens the text entry", async () => {
    const s = await startSession();
    await s.submit("edit");
    await s.waitFor("Do you want to proceed?");
    await s.send(KEY.down);
    await s.send(KEY.down);
    await s.waitFor("❯ 3. No, and tell the agent what to do instead");
    expect(s.live()).toContain("enter to say what to do instead · esc to cancel");
    await s.send(KEY.enter);
    await s.waitFor("type what to do instead, then enter · enter alone declines · esc to go back");
    // Nothing has been answered yet.
    expect(s.controller.getState().permissions).toHaveLength(1);
    await s.send("keep the old name");
    await s.waitFor("› keep the old name");
    expect(s.live()).toContain("enter to send · esc to go back");
    await s.send(KEY.enter);
    // The feedback reaches the engine and the turn goes on.
    await s.waitFor("Understood: keep the old name. I left the file as it was.");
    expect(s.screen()).toContain("⎿  Declined");
    await s.waitFor(() => !s.controller.getState().turn.running);
    expect(s.screen()).not.toContain("Interrupted");
    // What was said stays on the record, between the declined call and the reply.
    const screen = s.screen();
    const declined = screen.indexOf("⎿  Declined");
    const said = screen.indexOf("> keep the old name");
    const reply = screen.indexOf("Understood: keep the old name");
    expect(declined).toBeGreaterThan(-1);
    expect(said).toBeGreaterThan(declined);
    expect(reply).toBeGreaterThan(said);
  });

  it("declines with feedback through the number key", async () => {
    const s = await startSession();
    await s.submit("write");
    await s.waitFor("Do you want to proceed?");
    expect(s.live()).toContain("╭─ Create file ─");
    expect(s.live()).toContain("Create notes/todo.md (4 lines)");
    await s.send("3");
    await s.waitFor("type what to do instead");
    await s.send("put it under docs/");
    await s.send(KEY.enter);
    await s.waitFor("Understood: put it under docs/. I did not create the file.");
  });

  it("declines without feedback on an empty entry: the turn ends", async () => {
    const s = await startSession();
    await s.submit("edit");
    await s.waitFor("Do you want to proceed?");
    await s.send("3");
    await s.waitFor("enter alone declines");
    await s.send(KEY.enter);
    await s.waitFor("⎿  Declined");
    await s.waitFor(() => !s.controller.getState().turn.running);
    expect(s.screen()).not.toContain("Understood");
    expect(s.live()).toContain("│ > ");
  });

  it("goes back from the text entry with esc, and tab opens it too", async () => {
    const s = await startSession();
    await s.submit("edit");
    await s.waitFor("Do you want to proceed?");
    await s.send("3");
    await s.waitFor("enter alone declines");
    await s.send("never mind");
    await s.send(KEY.escape);
    await s.waitFor("enter to say what to do instead · esc to cancel");
    expect(s.controller.getState().permissions).toHaveLength(1);
    expect(s.live()).not.toContain("never mind");
    await s.send(KEY.tab);
    await s.waitFor("enter alone declines");
    await s.send(KEY.escape);
    // A second esc, on the options, cancels the request.
    await s.send(KEY.escape);
    await s.waitFor(() => s.controller.getState().permissions.length === 0);
    await s.waitFor(() => !s.controller.getState().turn.running);
  });

  it("cancels the request with esc", async () => {
    const s = await startSession();
    await s.submit("bash");
    await s.waitFor("Do you want to proceed?");
    await s.send(KEY.escape);
    await s.waitFor(() => !s.controller.getState().turn.running);
    expect(s.screen()).toContain("⎿  Declined");
    expect(s.screen()).not.toContain("All 60 tests pass.");
  });
});

describe("question dialog", () => {
  it("asks one question at a time and returns the answers", async () => {
    const s = await startSession();
    await s.submit("ask");
    await s.waitFor("Question 1 of 2");
    let dialog = s.live();
    expect(dialog).toContain("Runner  Checks");
    expect(dialog).toContain("Which test runner should the project use?");
    expect(dialog).toContain("❯ 1. pytest    The default for Python projects");
    expect(dialog).toContain("  2. unittest  Standard library only");
    expect(dialog).toContain("  3. Other…");
    await s.send(KEY.enter);

    await s.waitFor("Question 2 of 2");
    dialog = s.live();
    expect(dialog).toContain("✓ Runner");
    expect(dialog).toContain("❯ 1. [ ] lint");
    expect(dialog).toContain("space to toggle · enter to confirm · esc to cancel");
    await s.send(" ");
    await s.send(KEY.down);
    await s.send(" ");
    await s.waitFor("❯ 2. [x] types");
    expect(s.live()).toContain("  1. [x] lint");
    await s.send(KEY.enter);

    await s.waitFor("You answered:");
    await s.waitFor(() => !s.controller.getState().turn.running);
    const screen = s.screen();
    expect(screen).toContain("Which test runner should the project use? → pytest");
    expect(screen).toContain("Which checks should run before a commit? → lint, types");
    expect(screen).toContain("⎿  2 answers");
  });

  it("takes free text through Other", async () => {
    const s = await startSession();
    await s.submit("ask");
    await s.waitFor("Question 1 of 2");
    await s.send("3");
    await s.send(KEY.enter);
    await s.waitFor("enter to confirm · esc to go back");
    await s.send("nose2");
    await s.send(KEY.enter);
    await s.waitFor("Question 2 of 2");
    await s.send(" ");
    await s.send(KEY.enter);
    await s.waitFor("You answered:");
    await s.waitFor(() => !s.controller.getState().turn.running);
    expect(s.screen()).toContain("→ nose2");
    expect(s.screen()).toContain("→ lint");
  });

  it("answers cancelled on esc", async () => {
    const s = await startSession();
    await s.submit("ask");
    await s.waitFor("Question 1 of 2");
    await s.send(KEY.escape);
    await s.waitFor("No answer given; I will not guess.");
    expect(s.controller.getState().questions).toEqual([]);
  });
});

describe("slash menu", () => {
  it("lists client and engine commands and filters as you type", async () => {
    const s = await startSession();
    await s.send("/");
    await s.waitFor("❯ /help");
    expect(s.live()).toContain("Show commands and keys");
    expect(s.live()).toContain("1 of ");
    await s.send("co");
    await s.waitFor("❯ /cost");
    let menu = s.live();
    // Prefix matches only: nothing else contains "co".
    expect(menu).toContain("/compact [instructions]");
    expect(menu).toContain("/copy");
    expect(menu).not.toContain("/help");
    expect(menu.indexOf("/cost")).toBeLessThan(menu.indexOf("/compact"));

    // A substring match comes after the prefix matches.
    await s.send(KEY.backspace);
    await s.send(KEY.backspace);
    await s.send("e");
    await s.waitFor("❯ /exit");
    menu = s.live();
    expect(menu).toContain("/help");
    expect(menu).toContain("/effort [level]");
    expect(menu.indexOf("/exit")).toBeLessThan(menu.indexOf("/help"));
    expect(menu.indexOf("/effort")).toBeLessThan(menu.indexOf("/help"));

    await s.send(KEY.escape);
    await s.waitFor(() => !s.live().includes("❯ /exit"));
    expect(s.live()).toContain("│ > /e");
  });

  it("completes with tab and runs with enter", async () => {
    const s = await startSession();
    await s.send("/sta");
    await s.waitFor("❯ /status");
    await s.send(KEY.tab);
    await s.waitFor("│ > /status");
    await s.send(KEY.enter);
    await s.waitFor("● Status");
    const screen = s.screen();
    expect(screen).toContain("Model         oci:openai.gpt-4.1");
    expect(screen).toContain("Mode          Ask before changes (default)");
    expect(screen).toContain("Client        locus-code-cli 0.1.0");
  });

  it("runs the command that was typed in full, not a longer one that shares its start", async () => {
    const s = await startSession();
    // "/mod" highlights /model; one more letter spells /mode exactly.
    for (const ch of "/mod") await s.send(ch);
    await s.waitFor("❯ /model [id]");
    await s.send("e");
    await s.waitFor("❯ /mode [id]");
    expect(s.live()).toContain("  /model [id]");
    await s.send(KEY.enter);
    await s.waitFor("╭─ Select a mode ─");
    expect(s.live()).not.toContain("Select a model");
    await s.send(KEY.escape);
    // The arrows still reach the longer name.
    for (const ch of "/mode") await s.send(ch);
    await s.waitFor("❯ /mode [id]");
    await s.send(KEY.down);
    await s.waitFor("❯ /model [id]");
    await s.send(KEY.enter);
    await s.waitFor("╭─ Select a model ─");
  });

  it("moves through the menu with the arrows", async () => {
    const s = await startSession();
    await s.send("/");
    await s.waitFor("❯ /help");
    await s.send(KEY.down);
    await s.waitFor("❯ /clear");
    await s.send(KEY.up);
    await s.waitFor("❯ /help");
    await s.send(KEY.enter);
    await s.waitFor("● Locus Code help");
    expect(s.screen()).toContain("shift+tab");
  });

  it("counts the records of the audit log", async () => {
    const s = await startSession();
    await s.submit("/audit");
    await s.waitFor("● Audit log");
    expect(s.screen()).toMatch(/Records\s+3\n/);
    expect(s.screen()).toMatch(/Chain\s+verified/);
  });

  it("says so when there is nothing to compact", async () => {
    const s = await startSession();
    await s.submit("/compact nothing-to-do");
    await s.waitFor("Nothing to compact");
    expect(s.screen()).toContain("too short to summarize");
    expect(s.screen()).not.toContain("Compaction failed");
  });

  it("sends an engine command as a prompt", async () => {
    const s = await startSession();
    await s.submit("/review the diff");
    await s.waitFor("> /review the diff");
    await s.waitFor(() => !s.controller.getState().turn.running);
  });
});

describe("@ file completion", () => {
  it("offers files from the engine and attaches the mention on send", async () => {
    const s = await startSession();
    await s.send("look at @ses");
    await s.waitFor("❯ src/auth/session.py");
    expect(s.live()).toContain("tests/test_session.py");
    await s.send(KEY.down);
    await s.waitFor("❯ tests/test_session.py");
    await s.send(KEY.up);
    await s.send(KEY.tab);
    await s.waitFor("│ > look at @src/auth/session.py");
    expect(s.live()).not.toContain("❯ src/auth/session.py");
    await s.send("please");
    await s.send(KEY.enter);
    // The text keeps the mention; the engine also receives a resource link.
    await s.waitFor("> look at @src/auth/session.py please");
    await s.waitFor(`Attached  ${fileAddress("/home/dev/project/src/auth/session.py")}`);
  });

  it("closes the menu when nothing matches", async () => {
    const s = await startSession();
    await s.send("@zzzz");
    await s.settle(80);
    expect(s.live()).not.toContain("❯");
  });
});

describe("modes", () => {
  it("cycles with shift+tab and shows the indicator", async () => {
    const s = await startSession();
    await s.send(KEY.shiftTab);
    await s.waitFor("⏵⏵ accept edits on (shift+tab to cycle)");
    await s.send(KEY.shiftTab);
    await s.waitFor("⏸ plan mode on (shift+tab to cycle)");
    await s.send(KEY.shiftTab);
    await s.waitFor("⏵⏵⏵ auto mode on (shift+tab to cycle)");
    expect(s.controller.getState().session.modeId).toBe("auto");
    await s.send(KEY.shiftTab);
    await s.waitFor(() => !s.live().includes("shift+tab to cycle"));
    expect(s.controller.getState().session.modeId).toBe("default");
  });

  it("does not ask for an edit in accept-edits mode", async () => {
    const s = await startSession();
    await s.send(KEY.shiftTab);
    await s.waitFor("accept edits on");
    await s.submit("edit");
    await s.waitFor("Done. refresh() now renews");
    expect(s.screen()).not.toContain("Do you want to proceed?");
  });
});

describe("while a turn runs", () => {
  it("queues what is typed and sends it when the turn ends", async () => {
    const s = await startSession();
    await s.submit("slow");
    await s.waitFor("Bash(sleep 30)");
    await s.submit("first follow-up");
    await s.submit("second follow-up");
    await s.waitFor("queued: second follow-up");
    expect(s.screen()).toContain("queued: first follow-up");
    expect(s.controller.getState().queue).toHaveLength(2);

    // Up on an empty composer takes the newest queued message back.
    await s.send(KEY.up);
    await s.waitFor("│ > second follow-up");
    expect(s.controller.getState().queue.map((entry) => entry.text)).toEqual(["first follow-up"]);
    await s.send(KEY.ctrlC);

    // Esc interrupts and keeps the queue: the next message goes out.
    await s.send(KEY.escape);
    await s.waitFor("> first follow-up");
    await s.waitFor("That is the whole fix");
    expect(s.controller.getState().queue).toEqual([]);
    expect(s.screen()).not.toContain("queued:");
  });

  it("interrupts with esc", async () => {
    const s = await startSession();
    await s.submit("slow");
    await s.waitFor(/Running… \(\d+s · esc to interrupt\)/);
    await s.send(KEY.escape);
    await s.waitFor("⎿  Interrupted");
    await s.waitFor(() => !s.controller.getState().turn.running);
    expect(s.live()).not.toContain("esc to interrupt");
    expect(s.live()).toContain("│ > ");
    // The row says it; no second line repeats it.
    expect(s.screen().split("Interrupted")).toHaveLength(2);
  });

  it("closes an open dialog when the turn is interrupted from outside it", async () => {
    const s = await startSession();
    await s.submit("bash");
    await s.waitFor("Do you want to proceed?");
    s.controller.cancel();
    await s.waitFor(() => !s.controller.getState().turn.running);
    expect(s.controller.getState().permissions).toEqual([]);
    expect(s.screen()).not.toContain("Do you want to proceed?");
  });
});

describe("the composer", () => {
  it("takes several lines and sends them as one message", async () => {
    const s = await startSession();
    await s.send("line one");
    await s.send(KEY.altEnter);
    await s.send("line two \\");
    await s.send(KEY.enter);
    await s.send("line three");
    await s.send(KEY.ctrlJ);
    await s.send("line four");
    await s.waitFor("│   line four");
    expect(s.live()).toContain("│ > line one");
    expect(s.live()).toContain("│   line two");
    expect(s.live()).toContain("│   line three");
    await s.send(KEY.enter);
    await s.waitFor("> line one\n  line two\n  line three\n  line four");
  });

  it("walks the prompt history with up and down", async () => {
    const s = await startSession({ history: memoryHistory(["older prompt", "newer prompt"]) });
    await s.send("draft");
    await s.send(KEY.up);
    await s.waitFor("│ > newer prompt");
    await s.send(KEY.up);
    await s.waitFor("│ > older prompt");
    await s.send(KEY.down);
    await s.send(KEY.down);
    await s.waitFor("│ > draft");
  });

  it("runs a shell command with !", async () => {
    const s = await startSession();
    await s.send("!");
    await s.waitFor("! shell mode");
    await s.send("ls");
    await s.send(KEY.enter);
    await s.waitFor("! ls\n  ⎿  README.md");
    expect(s.screen()).toContain("     package.json");
    expect(s.live()).not.toContain("! shell mode");
  });

  it("clears with ctrl+c, then asks twice before leaving", async () => {
    const s = await startSession();
    await s.send("some text");
    await s.send(KEY.ctrlC);
    await s.waitFor(() => !s.live().includes("some text"));
    expect(s.exited()).toBe(false);
    await s.send(KEY.ctrlC);
    await s.waitFor("Press Ctrl+C again to exit");
    expect(s.exited()).toBe(false);
    await s.send(KEY.ctrlC);
    await s.waitFor(() => s.exited());
  });

  it("leaves with ctrl+d on an empty composer and with /exit", async () => {
    const one = await startSession();
    await one.send("x");
    await one.send(KEY.ctrlD);
    expect(one.exited()).toBe(false);
    await one.send(KEY.backspace);
    await one.send(KEY.ctrlD);
    await one.waitFor(() => one.exited());
    const two = await startSession();
    await two.submit("/exit");
    await two.waitFor(() => two.exited());
  });
});

describe("sessions", () => {
  it("resumes a session from the picker and replays it", async () => {
    const s = await startSession();
    await s.submit("/resume");
    await s.waitFor("╭─ Resume a session ─");
    expect(s.live()).toContain("❯ Fix the flaky login test");
    expect(s.live()).toMatch(/12m ago · 4 turns/);
    await s.send("retry");
    await s.waitFor("❯ Add retry to the upload client");
    expect(s.live()).not.toContain("Fix the flaky login test");
    await s.send(KEY.enter);
    await s.waitFor("── resumed session ─");
    const screen = s.screen();
    expect(screen).toContain("Locus Code");
    expect(screen.indexOf("── resumed session")).toBeGreaterThan(screen.indexOf("> "));
    // The replayed history is drawn like any other turn.
    expect(screen).toMatch(/^> .+/m);
    expect(screen).toContain("● ");
    expect(s.controller.getState().session.id).toBe("mock-session-b");
  });

  it("closes the picker with esc", async () => {
    const s = await startSession();
    await s.submit("/resume");
    await s.waitFor("╭─ Resume a session ─");
    await s.send(KEY.escape);
    await s.waitFor(() => !s.live().includes("Resume a session"));
    expect(s.live()).toContain("│ > ");
  });

  it("loads the session named by --resume and continues the newest with --continue", async () => {
    const byId = await startSession({ start: { resume: "mock-session-a" } });
    await byId.waitFor("── resumed session ─");
    expect(byId.controller.getState().session.id).toBe("mock-session-a");
    const newest = await startSession({ start: { continueLast: true } });
    await newest.waitFor("── resumed session ─");
    expect(newest.controller.getState().session.id).toBe("mock-session-a");
  });

  it("starts over with /clear", async () => {
    const s = await startSession();
    await s.submit("hello");
    await s.waitFor("That is the whole fix");
    const before = s.controller.getState().session.id;
    await s.submit("/clear");
    await s.waitFor(
      () =>
        s.controller.getState().session.id !== null &&
        s.controller.getState().session.id !== before,
    );
    await s.waitFor(() => !s.screen().includes("That is the whole fix"));
    expect(s.screen()).toContain("Locus Code");
    expect(s.screen()).not.toContain("> hello");
  });

  it("picks a model from the list", async () => {
    const s = await startSession();
    await s.submit("/model");
    await s.waitFor("╭─ Select a model ─");
    await s.send(KEY.down);
    await s.send(KEY.enter);
    await s.waitFor("ℹ Model  oci:xai.grok-code-fast-1");
    expect(s.live()).toContain("grok-code-fast-1 ·");
  });

  it("picks the model that suggests the next message, and says what it costs", async () => {
    const s = await startSession();
    await s.submit("/suggest");
    await s.waitFor("╭─ Model that suggests your next message ─");
    expect(s.live()).toMatch(/❯ off {2}\(current\) +No suggestions/);
    // The person chooses from the models; none is recommended, and the cost is said.
    expect(s.live()).not.toContain("recommended");
    expect(s.live()).toContain("billed like any other request");
    expect(s.live()).toContain("at that model's price");
    await s.send(KEY.down);
    await s.send(KEY.down);
    await s.send(KEY.enter);
    await s.waitFor("ℹ Suggestions by oci:xai.grok-code-fast-1");
    await s.waitFor(
      () => suggestionsOption(s.controller.getState())?.currentValue === "oci:xai.grok-code-fast-1",
    );
  });

  it("picks an effort level from the list, and shows it from then on", async () => {
    const s = await startSession();
    expect(s.live()).not.toContain("effort");
    await s.submit("/effort");
    await s.waitFor("╭─ Effort for gpt-4.1 ─");
    // The list says what each level is for, and marks the one that holds.
    expect(s.live()).toContain("more thought on each step");
    expect(s.live()).toMatch(/❯ default {2}\(current\) +what the model runs at when nobody chose/);
    await s.send(KEY.up);
    await s.send(KEY.enter);
    await s.waitFor("ℹ Effort is now high  It is kept for later sessions on oci:openai.gpt-4.1.");
    await s.waitFor("gpt-4.1 · high effort ·");
    await s.submit("/status");
    await s.waitFor("● Status");
    expect(s.screen()).toContain("Effort        high");
    // Back to what the model runs at by itself: the row stops naming a level.
    await s.submit("/effort");
    await s.waitFor("╭─ Effort for gpt-4.1 ─");
    expect(s.live()).toMatch(/❯ high {2}\(current\) +more thought on each step/);
    await s.send(KEY.down);
    await s.send(KEY.enter);
    await s.waitFor("ℹ Effort is the provider default");
    await s.waitFor(() => !s.live().includes("high effort"));
  });
});

describe("the client's own commands", () => {
  it("starts over with /new, as /clear does", async () => {
    const s = await startSession();
    await s.submit("hello");
    await s.waitFor("That is the whole fix");
    const before = s.controller.getState().session.id;
    await s.submit("/new");
    await s.waitFor(
      () =>
        s.controller.getState().session.id !== null &&
        s.controller.getState().session.id !== before,
    );
    await s.waitFor(() => !s.screen().includes("That is the whole fix"));
    expect(s.screen()).toContain("Locus Code");
    expect(s.screen()).not.toContain("> hello");
  });

  it("shows the tokens and the cost of the session with /cost", async () => {
    const s = await startSession();
    await s.submit("/cost");
    await s.waitFor("● Session cost");
    expect(s.screen()).toMatch(/Tokens {2}0 total · 0 in · 0 out · 0 cached/);
    expect(s.screen()).toContain("Budget  none (/budget sets one)");
    await s.submit("hello");
    await s.waitFor("That is the whole fix");
    await s.waitFor(() => !s.controller.getState().turn.running);
    await s.submit("/cost");
    await s.waitFor("Tokens  560 total · 80 in · 480 out · 0 cached");
    expect(s.screen()).toContain(
      "Cost    $0.0096 (from the model's list price, or the prices in your settings)",
    );
  });

  it("copies the last answer with /copy, through the terminal", async () => {
    const s = await startSession();
    await s.submit("/copy");
    await s.waitFor("ℹ Nothing to copy yet");
    await s.submit("hello");
    await s.waitFor("That is the whole fix");
    await s.waitFor(() => !s.controller.getState().turn.running);

    const written: string[] = [];
    s.interaction.setWriter((data) => written.push(data));
    await s.submit("/copy");
    await s.waitFor("ℹ Copied the last answer  801 characters");
    // OSC 52: the terminal is handed the answer as it was written, Markdown and all.
    const sequence = written.find((data) => data.startsWith("\u001b]52;c;"));
    expect(sequence?.endsWith("\u0007")).toBe(true);
    const copied = Buffer.from(sequence!.slice(7, -1), "base64").toString("utf8");
    expect(copied).toHaveLength(801);
    expect(copied.startsWith("# Session handling\n")).toBe(true);
    expect(copied).toContain("That is the whole fix");

    // A screen that cannot be written to: said, not passed over.
    s.interaction.setWriter(null);
    await s.submit("/copy");
    await s.waitFor("Could not reach the clipboard");
  });

  it("leaves with /quit", async () => {
    const s = await startSession();
    await s.submit("/quit");
    await s.waitFor(() => s.exited());
  });

  it("sets the mode named after /mode, without a list", async () => {
    const s = await startSession();
    await s.submit("/mode plan");
    await s.waitFor("⏸ plan mode on (shift+tab to cycle)");
    expect(s.live()).not.toContain("Select a mode");
    expect(s.controller.getState().session.modeId).toBe("plan");
    await s.submit("/status");
    await s.waitFor("● Status");
    expect(s.screen()).toMatch(/Mode {10}.*\(plan\)/);
  });

  it("sets the model named after /model, and resumes the session named after /resume", async () => {
    const s = await startSession();
    await s.submit("/model oci:xai.grok-code-fast-1");
    await s.waitFor("ℹ Model  oci:xai.grok-code-fast-1");
    expect(s.live()).not.toContain("Select a model");
    await s.submit("/resume mock-session-b");
    await s.waitFor("── resumed session ─");
    expect(s.controller.getState().session.id).toBe("mock-session-b");
  });
});

describe("failures", () => {
  it("shows a failed turn as an error line", async () => {
    const s = await startSession();
    await s.submit("error");
    await s.waitFor("✖ The turn failed  The model request failed: 503 Service Unavailable");
    await s.waitFor(() => !s.controller.getState().turn.running);
    // The engine says it in a notice and in the result; the screen says it once.
    expect(s.screen().split("503 Service Unavailable").length - 1).toBe(1);
  });

  it("shows the stderr tail when the engine dies and offers /exit", async () => {
    const s = await startSession();
    await s.submit("crash");
    await s.waitFor("The engine stopped unexpectedly (exit code 3). Type /exit to quit.");
    expect(s.screen()).toContain("RuntimeError: mock engine crashed on purpose");
    expect(s.live()).toContain("The engine has stopped: /exit to quit");
    await s.submit("hello again");
    await s.settle(40);
    expect(s.screen()).not.toContain("> hello again");
    await s.submit("/exit");
    await s.waitFor(() => s.exited());
  });
});

describe("width", () => {
  const prompts = ["hello", "plan", "task", "error"];

  for (const columns of [80, 120]) {
    it(`never draws a line wider than ${columns} columns`, async () => {
      const s = await startSession({ columns, rows: 40 });
      const check = (): void => {
        const widest = widestLine(s.screen(), textWidth);
        expect(widest.width, widest.line).toBeLessThanOrEqual(columns);
      };
      check();
      for (const prompt of prompts) {
        await s.submit(prompt);
        await s.waitFor(
          () => !s.controller.getState().turn.running && s.screen().includes(`> ${prompt}`),
        );
        check();
      }
      await s.submit("edit");
      await s.waitFor("Do you want to proceed?");
      check();
      // The dialog and the composer span the terminal exactly.
      expect(
        s
          .live()
          .split("\n")
          .some((line) => line.startsWith("╭─ Edit file ─") && textWidth(line) === columns),
      ).toBe(true);
      await s.send(KEY.enter);
      await s.waitFor("Done. refresh() now renews");
      check();
      await s.submit("ask");
      await s.waitFor("Question 1 of 2");
      check();
      await s.send(KEY.escape);
      await s.waitFor("No answer given");
      await s.submit("/help");
      await s.waitFor("● Locus Code help");
      await s.submit("/status");
      await s.waitFor("● Status");
      await s.send("/");
      await s.waitFor("❯ /help");
      check();
      expect(
        s
          .live()
          .split("\n")
          .some((line) => line.startsWith("╭") && textWidth(line) === columns),
      ).toBe(true);
    });
  }

  it("reprints the transcript at the new width after a resize", async () => {
    const s = await startSession({ columns: 120, rows: 40 });
    await s.submit("hello");
    await s.waitFor("That is the whole fix");
    expect(widestLine(s.live(), textWidth).width).toBe(120);
    s.resize!(64, 40);
    await s.waitFor(() => widestLine(s.screen(), textWidth).width === 64, 3000);
    const screen = s.screen();
    expect(screen).toContain("Locus Code");
    expect(screen).toContain("> hello");
    expect(screen).toContain("That is the whole fix");
    // Once: the old copy went with the cleared screen.
    expect(screen.split("● Session handling")).toHaveLength(2);
  });
});

describe("defects found by driving the terminal", () => {
  it("runs !command as a shell command when it arrives in one chunk, enter included", async () => {
    const s = await startSession();
    await s.send("!ls");
    await s.waitFor("! shell mode");
    await s.send(KEY.enter);
    await s.waitFor("! ls\n  ⎿  README.md");
    // The whole line at once, as when it is typed while the client is busy.
    await s.send("!echo batched\r");
    await s.waitFor("! echo batched\n  ⎿  ran: echo batched");
    expect(s.screen()).not.toContain("> !echo batched");
    expect(s.live()).not.toContain("! shell mode");
  });

  it("drops what was queued for a session that /clear leaves", async () => {
    const s = await startSession();
    await s.submit("slow");
    await s.waitFor("Bash(sleep 30)");
    await s.submit("a follow-up for the old session");
    await s.waitFor("queued: a follow-up for the old session");
    const before = s.controller.getState().session.id;
    await s.submit("/clear");
    await s.waitFor(
      () =>
        s.controller.getState().session.id !== null &&
        s.controller.getState().session.id !== before,
    );
    await s.waitFor(() => !s.screen().includes("Bash(sleep 30)"));
    expect(s.controller.getState().queue).toEqual([]);
    expect(s.screen()).not.toContain("queued:");
    // The new session starts idle and the dropped message never runs.
    await s.submit("hello");
    await s.waitFor("That is the whole fix");
    await s.waitFor(() => !s.controller.getState().turn.running);
    expect(s.screen()).not.toContain("a follow-up for the old session");
  });

  it("keeps the session and the screen when /resume names no session", async () => {
    const s = await startSession();
    await s.submit("hello");
    await s.waitFor("That is the whole fix");
    await s.waitFor(() => !s.controller.getState().turn.running);
    const before = s.controller.getState().session.id;
    await s.submit("/resume no-such-session");
    await s.waitFor("✖ No session no-such-session in this directory");
    expect(s.controller.getState().session.id).toBe(before);
    expect(s.screen()).toContain("> hello");
    expect(s.screen()).toContain("That is the whole fix");
    // The session still answers.
    await s.submit("hello again");
    await s.waitFor("> hello again");
    await s.waitFor(() => !s.controller.getState().turn.running);
    expect(s.controller.getState().session.id).toBe(before);
  });

  it("shows the ctrl+c hint in an open dialog before the second press leaves", async () => {
    const s = await startSession();
    await s.submit("edit");
    await s.waitFor("Do you want to proceed?");
    await s.send(KEY.ctrlC);
    await s.waitFor("Press Ctrl+C again to exit");
    expect(s.exited()).toBe(false);
    expect(s.live()).toContain("Do you want to proceed?");
    expect(s.live()).not.toContain("enter to confirm");
    await s.send(KEY.ctrlC);
    await s.waitFor(() => s.exited());
  });

  it("does not let what is being typed answer a dialog that opens meanwhile", async () => {
    const s = await startSession({ delay: 15 });
    await s.submit("edit");
    // Typing goes on while the turn works; the dialog opens under it.
    await s.send("echo my next");
    await s.waitFor("Do you want to proceed?");
    await s.send(" message");
    await s.send(KEY.enter);
    await s.waitFor("Ignored: this opened while you were typing");
    expect(s.controller.getState().permissions).toHaveLength(1);
    expect(s.screen()).not.toContain("⎿  Updated 2 lines");
    await s.settle(DIALOG_GUARD_MS + 50);
    await s.send(KEY.enter);
    await s.waitFor("⎿  Updated 2 lines");
  });

  it("goes back to an answered question with left and finds it as it was left", async () => {
    const s = await startSession();
    await s.submit("ask");
    await s.waitFor("Question 1 of 2");
    await s.send(KEY.down);
    await s.send(KEY.enter);
    await s.waitFor("Question 2 of 2");
    expect(s.live()).toContain("← previous question");
    await s.send(" ");
    await s.send(KEY.down);
    await s.send(KEY.down);
    await s.send(" ");
    await s.waitFor("❯ 3. [x] tests");
    await s.send(KEY.left);
    await s.waitFor("Question 1 of 2");
    expect(s.live()).toContain("❯ 2. unittest");
    await s.send(KEY.right);
    await s.waitFor("Question 2 of 2");
    expect(s.live()).toContain("  1. [x] lint");
    expect(s.live()).toContain("❯ 3. [x] tests");
    await s.send(KEY.enter);
    await s.waitFor("You answered:");
    await s.waitFor(() => !s.controller.getState().turn.running);
    expect(s.screen()).toContain("Which test runner should the project use? → unittest");
    expect(s.screen()).toContain("Which checks should run before a commit? → lint, tests");
  });

  it("completes a file name with a space or quotes so that it attaches", async () => {
    const s = await startSession();
    await s.send("open @rel");
    await s.waitFor("❯ docs/release notes.md");
    await s.send(KEY.tab);
    await s.waitFor('│ > open @"docs/release notes.md"');
    await s.send("and @big");
    await s.waitFor('❯ docs/the "big" plan.md');
    await s.send(KEY.tab);
    await s.waitFor('@"docs/the \\"big\\" plan.md"');
    await s.send(KEY.enter);
    await s.waitFor(`Attached  ${fileAddress("/home/dev/project/docs/release notes.md")}`);
    expect(s.screen()).toContain(fileAddress('/home/dev/project/docs/the "big" plan.md'));
    expect(fileAddress("/home/dev/project/docs/release notes.md")).toMatch(
      /^file:\/\/\/(?:[A-Za-z]:\/)?home\/dev\/project\/docs\/release%20notes\.md$/,
    );
  });

  it("reprints after a resize that ends at the width it started from", async () => {
    const s = await startSession({ columns: 100, rows: 40 });
    await s.submit("hello");
    await s.waitFor("That is the whole fix");
    await s.waitFor(() => !s.controller.getState().turn.running);
    const before = s.interaction.getState().redraw;
    s.resize!(60, 40);
    await s.settle(30);
    s.resize!(100, 40);
    await s.waitFor(() => s.interaction.getState().redraw === before + 1, 3000);
    await s.waitFor(() => widestLine(s.live(), textWidth).width === 100);
    expect(s.screen()).toContain("That is the whole fix");
    // One reprint, not one per step.
    await s.settle(300);
    expect(s.interaction.getState().redraw).toBe(before + 1);
  });

  it("scrolls a change longer than the dialog and counts what is out of sight", async () => {
    const s = await startSession({ columns: 80, rows: 16 });
    await s.submit("edit");
    await s.waitFor("Do you want to proceed?");
    const hidden = Number(/… \+(\d+) lines \(pgdn to scroll\)/.exec(s.live())?.[1]);
    expect(hidden).toBeGreaterThan(0);
    // ctrl+o changes nothing about what the dialog counts.
    await s.send(KEY.ctrlO);
    await s.settle(40);
    expect(Number(/… \+(\d+) lines/.exec(s.live())?.[1])).toBe(hidden);
    await s.send("\u001b[6~");
    await s.waitFor(() => s.live().includes("lines above"));
    expect(s.live()).toContain("❯ 1. Yes");
    await s.send("\u001b[5~");
    await s.waitFor(() => !s.live().includes("lines above"));
  });
});

describe("pictures", () => {
  /** A valid 1x1 PNG. */
  const PNG =
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==";
  const png: PictureRead = { ok: true, picture: { mimeType: "image/png", data: PNG, bytes: 70 } };
  /** A clipboard that holds the picture, and one picture file on disk. */
  const pictures = (): PictureReader => ({
    clipboard: async () => png,
    dragged: (text) =>
      text.trim() === "/home/dev/Desktop/shot.png" ? ["/home/dev/Desktop/shot.png"] : null,
    file: async () => ({
      ok: true,
      picture: { mimeType: "image/jpeg", data: "/9j/4AAQ", bytes: 6 },
    }),
  });
  const paste = (text: string): string => `\u001b[200~${text}\u001b[201~`;

  it("pastes a picture with ctrl+v and sends it to the engine as an image block", async () => {
    const s = await startSession({ pictures: pictures() });
    await s.send("what does this show");
    await s.send(KEY.ctrlV);
    await s.waitFor("│ > what does this show [Image #1]");
    await s.send(KEY.enter);
    // The transcript keeps the label; the engine received the picture itself.
    await s.waitFor("> what does this show [Image #1]");
    await s.waitFor("1 picture received  image/png 70 bytes");
  });

  it("attaches a picture file dragged into the terminal, next to a pasted one", async () => {
    const s = await startSession({ pictures: pictures() });
    await s.send(KEY.ctrlV);
    await s.waitFor("│ > [Image #1]");
    await s.send("and ");
    await s.send(paste("/home/dev/Desktop/shot.png"));
    await s.waitFor("│ > [Image #1] and [Image #2]");
    // A path that is no picture file is pasted as the text it is.
    await s.send(paste("/home/dev/notes.txt"));
    await s.waitFor("[Image #2] /home/dev/notes.txt");
    await s.send(KEY.enter);
    await s.waitFor("2 pictures received  image/png 70 bytes, image/jpeg 6 bytes");
  });

  it("removes a chip as one unit, and then sends no picture", async () => {
    const s = await startSession({ pictures: pictures() });
    await s.send("answer ");
    await s.send(KEY.ctrlV);
    await s.waitFor("│ > answer [Image #1]");
    await s.send(KEY.backspace);
    await s.send(KEY.backspace);
    await s.waitFor(() => !s.live().includes("[Image"));
    await s.send(KEY.enter);
    await s.waitFor("That is the whole fix");
    expect(s.screen()).not.toContain("picture received");
  });

  it("says that the model cannot see pictures instead of attaching one", async () => {
    const s = await startSession({ pictures: pictures() });
    await s.submit("/model oci:meta.llama-3.3-70b-instruct");
    await s.waitFor("ℹ Model  oci:meta.llama-3.3-70b-instruct");
    await s.waitFor(() => s.controller.getState().session.status.vision === false);
    await s.send(KEY.ctrlV);
    // The notice wraps at this width; its words are all there.
    await s.waitFor(
      "⚠ Picture not attached  oci:meta.llama-3.3-70b-instruct cannot see pictures. Choose another model",
    );
    expect(s.screen()).toContain("with /model.");
    expect(s.live()).not.toContain("[Image #1]");
    await s.submit("/status");
    await s.waitFor("the model cannot see them");
  });

  it("keeps the pictures of a message that waits in the queue", async () => {
    const s = await startSession({ pictures: pictures() });
    await s.submit("slow");
    await s.waitFor("Bash(sleep 30)");
    await s.send("then look at ");
    await s.send(KEY.ctrlV);
    await s.waitFor("│ > then look at [Image #1]");
    await s.send(KEY.enter);
    await s.waitFor("queued: then look at [Image #1]");
    expect(s.controller.getState().queue[0]!.images).toHaveLength(1);
    await s.send(KEY.escape);
    await s.waitFor("1 picture received  image/png 70 bytes");
  });

  it("lists the key in /help", async () => {
    const s = await startSession();
    await s.submit("/help");
    await s.waitFor("ctrl+v");
    expect(s.screen()).toContain("paste a picture from the clipboard");
  });
});
