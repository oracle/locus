---
description: "Getting good results from Locus Code: give it a way to check its work, tell it about the project once, plan larger changes and steer early."
---

# Getting good results

Locus Code does what it is asked with what it knows about the project. Most
of what improves its work is one of two things: a way for it to check itself,
and telling it once what the project needs. This page collects the habits
that pay off, each with the page that has the details.

## Give it a way to check its work

An agent that can run the check stops when the work is done, not when it
looks done.

- **Name the check in the request.** "The tests in `tests/api` pass" or
  "`ruff check` reports nothing" is something the agent can run.
- **Hold it to a condition.** [`/goal`](goals.md) keeps the agent working
  until a second model call, reading what was done, says the condition
  holds.
- **Read the notice under an answer.** [The check of an answer](answer-check.md)
  says where an answer reports something the tool results do not show.
- **Show it what you see.** Paste a screenshot with Ctrl+V when the problem
  is on a screen.

## Tell it about the project once

A new session reads the project's instruction files before your first
message. What is written there does not have to be said again.

- `/init` writes an `AGENTS.md` for the project. Keep it short: how to build
  and test, the conventions that are not obvious from the code, what not to
  touch.
- Correct the agent once, and it [keeps a note](memory.md#notes-between-sessions)
  for later sessions. `/remember` asks for one.
- A procedure with several steps belongs in a [skill](skills.md), which is
  loaded when a task calls for it and costs nothing otherwise.

## Say what you mean

| Instead of | Say |
|---|---|
| fix the login bug | login fails with a 500 when the password has a `%` in it. Write a test that fails first, then fix it |
| add tests | add tests for `order_total`, covering an empty order and a discount. Use the fixtures in `tests/conftest.py` |
| clean this up | split `handlers.py` by resource, one file each, and keep the public names |

- `@` puts a file into the message, so the agent starts from the right
  place.
- An error message, a log or a diff can be piped in:
  `git diff | locus -p "review this diff"`.

## Understand, plan, then change

- Ask how something works before asking to change it. The answer shows
  whether the agent has found the right code.
- For a change across many files, [plan first](permission-modes.md#plan-mode):
  nothing is changed until you approve the plan.
- A small change needs no plan. Ask for it.

## Steer early

- Type while the agent works. It reads the message at its next step.
- Esc stops a turn that is going the wrong way, and
  [`/rewind`](rewind.md) puts the files and the conversation back.
- Decline a call with a line of direction: "No, and tell the agent what to
  do instead" keeps the turn going your way.

## Keep the conversation small

- `/clear` between tasks. An old task's files and results only take up room.
- `/compact` on a long task, with a line on what to hold on to.
- A wide search belongs to a [subagent](subagents.md): what it reads stays
  out of your conversation. [Long conversations](context.md) has the rest.

## Be asked less, safely

| When | Use |
|---|---|
| the same command is asked for again and again | "Yes, and don't ask again", or an `allow` [rule](permission-rules.md) such as `Bash(npm test)` |
| a change is agreed on and only the edits remain | [`accept-edits`](permission-modes.md#accept-edits) |
| commands should run without a question, and safely | [the sandbox](sandbox.md), which confines what a command reaches |
| nobody is watching | [`auto` mode](auto-mode.md), with its second look |

## Do several things at once

- `locus -w` starts a session in a [worktree](worktrees.md) of its own, so
  two sessions do not change the same checkout.
- The agent runs [subagents in the background](background.md), and
  `/swarm` splits a goal among several.

## Automate what repeats

| What repeats | Use |
|---|---|
| a step that must happen every time, whatever the model decides | a [hook](hooks.md) |
| a prompt you type often | a [command of your own](custom-commands.md) |
| a check on a schedule | [`/loop`](schedules.md) |
| a task in a script or a pipeline | [`locus -p`](automation.md) |
