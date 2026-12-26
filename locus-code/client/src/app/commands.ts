// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/** The commands the client handles itself, and the key reference for /help. */

export interface ClientCommand {
  name: string;
  description: string;
  /** Argument hint shown after the name. */
  hint: string;
  /** True when Enter in the menu should wait for an argument. */
  needsArgument?: boolean;
}

export const CLIENT_COMMANDS: readonly ClientCommand[] = [
  { name: "help", description: "Show commands and keys", hint: "" },
  { name: "clear", description: "Start a new session and clear the screen", hint: "" },
  { name: "new", description: "Start a new session and clear the screen", hint: "" },
  { name: "resume", description: "Resume an earlier session", hint: "" },
  { name: "model", description: "Choose the model", hint: "[id]" },
  { name: "mode", description: "Choose the permission mode", hint: "[id]" },
  { name: "status", description: "Show model, mode, context, cost and tools", hint: "" },
  { name: "cost", description: "Show tokens and cost of this session", hint: "" },
  { name: "audit", description: "Verify the session's audit log", hint: "" },
  {
    name: "compact",
    description: "Summarise the conversation to free context",
    hint: "[instructions]",
  },
  { name: "copy", description: "Copy the last answer to the clipboard", hint: "" },
  { name: "exit", description: "Quit Locus Code", hint: "" },
  { name: "quit", description: "Quit Locus Code", hint: "" },
];

export const HELP_KEYS: readonly [string, string][] = [
  ["enter", "send; while a turn runs the message is queued"],
  ["shift+enter", "new line (also alt+enter, ctrl+j, or \\ then enter)"],
  ["esc", "interrupt the running turn, or close a menu"],
  ["shift+tab", "cycle modes: default, accept edits, plan, auto"],
  ["ctrl+o", "show tool output, diffs and thinking in full"],
  [
    "pgup / pgdn",
    "scroll a long change in an approval dialog or an opened subagent (also shift+up, shift+down)",
  ],
  ["ctrl+l", "clear the screen and redraw"],
  ["ctrl+z", "suspend; fg in the shell brings Locus Code back"],
  ["ctrl+c", "clear the input; twice on an empty input quits"],
  ["ctrl+d", "quit when the input is empty"],
  ["up / down", "move in the input, then walk the prompt history"],
  [
    "down, then enter",
    "while subagents work: move onto their rows under the input, and show one's calls (esc goes back)",
  ],
  [
    "ctrl+v",
    "paste a picture from the clipboard (also alt+v); a picture file dragged in is attached too",
  ],
  ["@", "mention a file"],
  ["!", "run a shell command in the workspace"],
  ["/", "commands"],
];
