---
description: "Background work in Locus Code: subagents and commands that run while the session goes on, how to list, message and stop them, and what their report starts."
---

# Background work

The agent does not have to wait for what takes long. A subagent or a command
can run in the background while the session goes on, and its result starts
the agent again when it arrives.

## What runs in the background

| What | How |
|---|---|
| A subagent in the background | the agent starts it and goes on; its report arrives when it is done |
| A message to a subagent | `/tasks tell <id> <message>`, or the agent's own `task_send`. A subagent that is working reads it with its next step; one that has finished starts again with it |
| A subagent in a worktree of its own | the agent asks for it when a subagent changes files while other work goes on in the same project, and making the worktree is asked of you like a command (see [a subagent in a worktree of its own](worktrees.md#a-subagent-in-a-worktree-of-its-own)) |
| A command in the background | started with `bash`, read with `bash_output`, awaited with `wait_shell` until it exits or prints a line that matters |
| What is running | `/tasks` lists background subagents and commands. `/tasks stop <id>` ends one subagent; `/tasks stop`, with no id or with `all`, ends every running subagent. A background command is ended by the agent, with `kill_shell`: ask it to |

## Stop it

Esc stops the turn you are watching. Background subagents keep running until
they finish, `/tasks stop` ends them, or the session closes. A run without
the interface waits for every subagent before it ends.

## When it ends

When a background subagent or command ends while nothing else is running,
the agent is started with what it reported, and goes on with the task. What
you stopped yourself starts nothing.

`"wake": {"background": false}` in the settings leaves the report of
finished background work for your next message, and `"wake": false` also
turns off [loops and schedules](schedules.md).

## Limits

- Six subagents at most work in the background at once.
- [Going back](rewind.md) is refused while a background subagent is still
  working, since it may change files.
- Background work belongs to its session. It does not go on after the
  session closes.

[Subagents](subagents.md) says what a subagent is and how to define a type
of your own. [Teams and workflows](teams.md) run several at once in a fixed
shape.
