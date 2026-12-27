---
description: "Working with Locus Code, one turn from your side: asking, watching the work, sending a message while it runs, answering questions and approvals, stopping."
---

# Working with the agent

A turn is a conversation, not a form: you can watch it, add to it, answer
its questions and stop it. This page covers a turn from your side. The pages
on longer work are listed at the end.

## Ask

Say what you want in plain words. The agent reads the project before it
answers, so name the goal and leave the search to it.

- `@` puts a file or a folder into the message, and Ctrl+V a picture from
  the clipboard. See [Mentions](interface.md#mentions).
- A request that says how you will know it is done gets better work:
  "the tests in `tests/api` pass" is a check the agent can run.
- [Getting good results](best-practices.md) has more of this.

## While the agent works

A command that runs longer than half a second shows what it prints as it
prints it: the last lines under the command, more with Ctrl+O. When the
command ends, its result takes their place.

- A command you run yourself with `!` shows its output when it ends.
- A command line that is stopped does not go on to its next step: of
  `make test; git push`, a stop during the tests never lets the push run.
  That holds for Esc, for a `!` line that passes its time limit, and for a
  command the agent ends after it ran past its own.
- A run without the interface reports a command's result only.
- On a task of several steps the agent keeps a task list. It stays in view
  while the agent works, and each step is marked as it is done.

A message sent while a turn runs waits under the prompt. The agent reads it
after the tool call it is making, and takes it into account in the same turn.

- A turn that ends without another tool call leaves the message waiting, and
  it runs as the next turn.
- A `/` command, a `!` line and a message with a picture are turns of their
  own: they wait for the turn to end, and so does what was sent after them.
- Until the agent has read a message, Up on an empty prompt takes it back.

## Questions

When a decision is yours, the agent asks in a dialog with suggested answers
and a field for your own.

- Most questions hold the work until you answer.
- When only a later part of the work depends on the answer, the agent asks
  without waiting. The dialog stays up while the work goes on, and your
  answer reaches the agent with its next step.
- An answer given after the agent has stopped starts it again with the
  answer.
- Esc sets a question aside. The agent is told you did not answer.

## Approvals

In the `default` mode a file change shows its diff and a command shows its
line, and each waits for your answer.

| Answer | Effect |
|---|---|
| Yes | this call runs |
| Yes, and don't ask again for ... in this session | this call runs, and an `allow` rule for the session covers what the answer names |
| No, and tell the agent what to do instead | with a line of yours the agent is told, and the turn goes on. With none the call is declined and the turn ends |
| Esc | declines the call and ends the turn |

The second answer is not offered where an `ask` rule asked. A file change
offers to accept edits for the rest of the session in its place.

[Permission modes](permission-modes.md) change how much is asked, and
[permission rules](permission-rules.md) decide ahead of time.

### Asked each time

Some calls come with no second answer, so they are put to you each time
they are asked:

- A file change to a place that decides what is run later: a git hook,
  git's configuration, a project's settings file. It asks in the modes that
  accept edits too, unless a rule of yours answers.
- Text the agent types into a background command. It is asked like a
  command, and read like a command line, so the never-run list and your
  rules for commands hold for it.
- A command line too long to be read.

A command line that holds a character a terminal does not show as written,
a carriage return for one, is refused, and the agent writes it again
without. Where such a character is shown to you, it is a visible mark.

### What a dialog shows

The dialog for a saved workflow shows the file that would run. A file
that changed after you saw it is not run: the agent calls it again and you
are shown the new one.

The agent also asks before it keeps a note for every project, and before it
gives a subagent a worktree of its own.

## Stop

Esc stops the turn you are watching. It ends where it is: what was done
stays done, and [`/rewind`](rewind.md) takes file changes back.

## Longer work

| For | Page |
|---|---|
| a change that deserves a plan you approve first | [Plan mode](permission-modes.md#plan-mode) |
| work that runs while the session goes on | [Background work](background.md) |
| work that should go on until a condition holds | [Goals](goals.md) |
| a prompt that runs on an interval or later | [Loops and schedules](schedules.md) |
| several subagents in a fixed shape | [Teams and workflows](teams.md) |
| a second look at what the answer claims | [The check of an answer](answer-check.md) |
