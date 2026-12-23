---
description: "Going back in Locus Code: the rewind command returns the conversation to before a turn and puts back the files the agent changed since."
---

# Going back

A turn that went the wrong way does not have to be repaired by hand. `/rewind`
returns the session to the point before a turn: the conversation as the model
remembers it, and the files the agent changed since.

## Go back to a turn

```text
/rewind          the turns you can go back to
/rewind 7        back to before turn 7
/rewind last     undo the last turn
```

`/rewind` alone lists the last ten turns, newest first: the number of each,
the start of the message that began it, and how many file changes it made.

After a rewind a notice says which turn the session is back before, how many
files were put back, and which files were left as they are. The agent is told
the same, so it does not assume its earlier changes are still there.

## What is put back

| What | How it comes back |
|---|---|
| The conversation | from a copy saved as each turn starts. The turns from the chosen one on are gone, and the context meter shows what it showed then |
| A file the agent changed with a file tool | from a record of each change, with the content before and after, undone newest first |
| A file the agent created | removed, when it is still as the agent left it |

- A file is put back only if it is still as the agent left it. One you
  changed in between is left alone, and named.
- What a command changed is not undone: only the file tools are recorded. A
  file a formatter rewrote, a package a command installed and a commit a
  command made all stay.
- A file of more than 2,000,000 characters is not recorded. It is named, and
  left as it is.
- The last 30 turns can be gone back to.
- While a background subagent is still working, `/rewind` is refused, since
  the subagent may change files. `/tasks stop` ends it.

## Other ways back

| To | Use |
|---|---|
| try another approach and keep this one | `/fork`, which saves the conversation so far as a second session. See [Sessions](sessions.md) |
| keep risky work away from your checkout | a [worktree](worktrees.md): the session works on a branch of its own |
| undo what a command did | git, or the command's own undo. Ask the agent to commit before a risky step |
| start over on a new task | `/clear`, which starts a new session |

The record is kept with the session, in the `rewind` folder of
[the session's folder](files.md). It goes when the session's folder is
deleted.
