---
description: "Permission modes in Locus Code: ask before changes, accept edits, plan, automatic and bypass. What each lets through and how to switch."
---

# Permission modes

A permission mode says how much the agent does without asking you. There are
four, and a fifth that is off unless you turn it on. The table of what each
mode lets through is on [Permissions](permissions.md#modes); this page is
about choosing one.

## The modes

| Mode | Shown as | Use it for |
|---|---|---|
| `default` | Ask before changes | everyday work: reads run, and every file change and command is yours to approve |
| `accept-edits` | Accept edits | a change you have agreed on: file changes run, and commands still ask. A change to [a file that decides what is run later](#accept-edits) still asks |
| `plan` | Plan | a large change: the agent only reads, then presents a plan you approve |
| `auto` | Auto | work you do not watch: everything runs after [a second look](auto-mode.md) |
| `bypass` | | a machine that is itself confined, such as a container: [nothing is asked](#bypass-permissions) |

[The commands that never run](permissions.md#commands-that-never-run) are
refused in every mode, and your `deny` and `ask` [rules](permission-rules.md)
hold in every mode.

## Choose a mode

| Where | How |
|---|---|
| In a session | Shift+Tab cycles the modes. The status row names the mode while it is not `default` |
| By name | `/mode` opens the list; `/mode plan` chooses one |
| For one start | `locus --mode plan` |
| For every start | `"defaultMode": "accept-edits"` in a [settings file](settings.md) |

- A session taken up again opens in the mode it was left in, unless
  `--mode` on the same command line names another.
- A project's `defaultMode` waits until the folder is
  [trusted](security.md#trust).
- An administrator can take modes away with `disableModes`. A session left in
  a mode that has been turned off since opens in `default`. See
  [For administrators](administrators.md).

## Plan mode

In plan mode nothing is changed or run: the agent reads the project, then
presents a plan and waits.

```text
move the session store from files to SQLite. Plan it first.
```

The plan arrives in a dialog with three answers:

| Answer | What happens |
|---|---|
| Yes, and accept edits | the mode becomes `accept-edits` and the agent carries the plan out; commands still ask |
| Yes, and ask before each change | the mode becomes `default` and the agent carries the plan out |
| No, keep planning and say what to change | with a line of direction the agent plans again; without one the turn ends, and plan mode stays on |

- The agent can enter plan mode by itself, when a task is large, touches many
  files, or can be done in ways you would want to choose between. The change
  of mode is shown.
- A plan written as an answer cannot be approved. The dialog is how a plan
  reaches you, and approving it is how the agent is let to start.
- Plan mode stops file changes and commands. It does not stop an MCP tool:
  the tool is asked for.
- In a run with `-p` nobody can approve a plan. The agent does not enter
  plan mode by itself there, and a run started with `--mode plan` gives the
  plan as its answer.

## Accept edits

File changes run without a question, each one shown as it is made.
Commands still ask, except the read-only ones.

One kind of file change still asks: a change to a file that decides what is
run later. That is a git hook, git's configuration or a project's settings
file. It is asked for every time, in `auto` mode as well, unless a rule of
yours allows it. Plan mode refuses it like any file change. See
[Asked each time](working.md#asked-each-time).

A file change in the `default` mode offers to accept edits for the rest of
the session, so the mode is one answer away when a change has started well.
[Going back](rewind.md) undoes what the file tools changed.

## Automatic mode

Everything runs, and a small model reads each call a person would want to see
first. [Automatic mode](auto-mode.md) says what it holds, what it lets
through and what it costs. A run with `-p` that has to change things uses
this mode or `accept-edits`.

## Bypass permissions

A fifth mode asks nothing. It is off unless you turn it on yourself, and a
project's files cannot turn it on.

| What | How |
|---|---|
| Use it for one run | `locus --dangerously-skip-permissions` (or `--mode bypass`) |
| Offer it in the mode list | `"permissions": {"allowBypass": true}` in `~/.locus/settings.json` |
| Start in it | `"defaultMode": "bypass"` in `~/.locus/settings.json` |
| Forbid it | `"permissions": {"disableBypass": true}` in any settings file |

- The first time, a dialog says what the mode does and asks you to accept.
  A run with nobody to ask takes the flag as the answer.
- On macOS and Linux it is refused for `root`, unless
  `LOCUS_CODE_IN_SANDBOX=1` says the whole run is confined. On Windows an
  administrator account is not told apart.
- Still in force: the never-run list, your `deny` and `ask` rules, your
  hooks, and the refusal of the stored sign-ins to the file tools.
- Still refused: a command line that holds a character a terminal does not
  show as written, such as a carriage return.
- Still asked, about a command: one that names the stored sign-ins, one that
  leaves the sandbox, and one too long to read.
- Still asked, about text typed into a background command: text for a
  command that runs outside the sandbox, and text that holds a character a
  terminal does not show as written.
- Still asked: acting in your own signed-in browser.
- In a run with nobody to ask, what is still asked is refused.
- The agent cannot switch to this mode itself.
