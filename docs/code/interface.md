---
description: "The Locus Code terminal interface: the banner, the command list, prompt history and pastes, mentions of files, shell commands of your own, and the status row."
---

# The interface

This page covers the terminal interface: the banner a session opens with,
the command list, the prompt's history, mentions of files, shell commands of
your own, and the status row. Every key is in
[Keyboard shortcuts](keys.md).

## The banner

While the engine starts, the banner's box is already there and the Locus mark
in it turns. It comes to rest when the session opens, so it adds no wait.

A session opens with a banner:

- the name and version, and under it the official name of the SDK that Locus
  Code is part of
- the model with its effort level, the permission mode and the folder
- a tip, when there is one to give: `/init` when the session found no
  `AGENTS.md` or `LOCUS.md` to read, or a note that it was started in the
  home folder
- the last three sessions of the folder, which `/resume` opens

The list of sessions is asked for before the session opens and waited for
less than half a second. A list that takes longer is left out.

## The command list

`/` opens the list of commands, and typing narrows it. The list holds the
built-in commands, the commands of the project and of your `~/.locus`, and
the skills. [Slash commands](commands.md) describes each one. In an open list, Up
and Down move, Tab completes the name, Enter runs it and Esc closes the list.

## Prompt history and pastes

- Up and Down walk the messages you sent before in this project, newest
  first. What you were typing comes back when you walk past the newest.
- The last 500 messages of each project are kept, your `!` commands among
  them, in `history.jsonl` in the [Locus Code home folder](files.md),
  a file only you can read.
- A paste of more than 2,000 characters or 30 lines is shown as one label,
  such as `[Pasted text #1 +42 lines]`. The whole text is sent with the
  message.

## Mentions

`@` opens a list of the project's files, and typing narrows it. A name with
spaces is written `@"my file.md"`.

- A mentioned file is read into the message under the same rules as the
  agent's own `read`, so a `deny` rule for `Read` holds here too.
- A file of more than 60,000 characters is cut there, with a note that the
  agent reads the file for the rest.
- A mentioned folder is listed, not read.
- A mentioned picture is attached for a model that can see pictures.

## Your own commands

`!` on an empty prompt turns the line into a shell command of your own, run
in the project folder. Backspace on the empty line, or Esc, leaves that mode.

- The command is yours: it is not asked for, not confined by the sandbox,
  and [the never-run list](permissions.md#commands-that-never-run) does not
  apply to it.
- The agent is told about it with your next message: the command, its exit
  status and up to 8,000 characters of what it printed. A provider key that
  turns up in the output is replaced first.
- A command may run for two minutes. One that takes longer is stopped and
  reported as timed out. A long-running program is better asked of the
  agent, which runs it in the background.

## The status row

The row under the prompt says where the session stands:

- the model, and the effort level on a model that has the setting
- how full the context window is, as `42% context`. See
  [Long conversations](context.md)
- what the session has cost, once it has cost something
- the permission mode, while it is not `default`: `plan mode on`,
  `auto mode on`
- `! shell mode`, while the line you type is a shell command of your own

`/status` shows the same and more: tokens, tools, skills, and any problem
found when the session started.

## Subagents at work

While [subagents](subagents.md) work, each has one row under the status row:
what it was asked for, its type, how long it has run, how many tool calls it
has made, and the call it is making now. The transcript keeps one row for
each until it reports, so several at once leave the conversation on screen.

- Down, at the end of the prompt, moves onto the rows, and Up and Down
  choose one.
- Enter shows the calls of the one chosen, newest last: the tool and what
  it was called on. Under a call that wrote or changed a file is the change
  itself, as the transcript shows one.
- Up and Down scroll them a line at a time, PgUp and PgDn a page. A row at
  either end counts the lines out of sight.
- The view stays where you scrolled it while the subagent makes more calls,
  and follows the newest call again once you are back at the end.
- A long change is cut as in the transcript, and Ctrl+O shows it whole.
- In a short window the rows give way to the calls, down to the row of the
  subagent shown. With room for one line, the row beside it counts the lines
  above and below.
- Esc goes back: from the calls to the rows, and from the rows to the
  prompt. Typing goes back to the prompt too.
- A subagent's row goes when it reports, and its report is printed in the
  transcript with the count of its tool calls.
- Once a subagent has reported, what its calls wrote or changed is in the
  transcript, in the detail view. Ctrl+O turns it on for what is printed
  from then on, and Ctrl+L prints what is already there again, with every
  call of every subagent.
