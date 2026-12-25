---
description: "Worktrees in Locus Code: a session in a git worktree and branch of its own, moving a running session into one, and a subagent in a worktree."
---

# Worktrees

A git worktree is a second checkout of a repository, on a branch of its own.
Locus Code uses worktrees to keep work apart: two sessions on different
tasks, a session that moves in the middle of the work, and a subagent that
changes files while other work goes on. The project has to be a git
repository.

## A session in a worktree of its own

`--worktree` gives a session its own checkout and its own branch:

```bash
locus --worktree fix-parser      # a worktree named fix-parser
locus -w                         # a name is chosen
locus -w fix-parser --continue   # go back to it, and to its conversation
locus worktree                   # the worktrees of this repository
locus worktree remove fix-parser
```

- The worktree is `.locus/worktrees/<name>` in the repository, on the branch
  `worktree-<name>`, made from the commit you are on. Changes you have not
  committed are not in it.
- The session works only there. What it changes reaches your checkout when you
  merge the branch.
- When the session ends, a worktree nothing was changed in is removed with its
  branch. One with changes or commits is kept, and the last lines say where it
  is, how to go back to it and how to remove it.
- `locus worktree remove` refuses a worktree with changes that are not
  committed, and keeps a branch with commits that are on no other branch.
  `--force` removes both.
- Your settings and instruction files that are not committed
  (`.locus/settings.json`, `.locus/settings.local.json`, `AGENTS.md`,
  `LOCUS.md`) are copied into a new worktree. Other files git ignores, such as
  an installed dependency folder, are not: a worktree may need its own install.
- The worktrees folder is kept out of `git status` through the repository's
  own exclude file (`.git/info/exclude`). No file of the project is changed.
- With `-w` and a prompt, name the worktree or write the option last:
  `locus -w fix "the parser drops the last token"` takes `fix` as the name.

## Moving a session that is already running

A session can move into a worktree in the middle of the work, and back.

| Command | Effect |
|---|---|
| `/worktree` | where the session is working |
| `/worktree enter [name]` | make a worktree and continue there, with the same conversation |
| `/worktree exit` | go back; the worktree and its branch are kept |
| `/worktree exit remove` | go back and remove the worktree, when nothing in it would be lost |
| `/worktree exit discard` | go back and remove it with the work it holds |

- The agent can do the same with `enter_worktree` and `exit_worktree`.
  Making a worktree is asked for like a command. Removing one that holds
  work is asked for every time.
- After a move, every path and every command is in the new folder. The
  project's notes stay the same: a worktree is the same project.
- The session keeps the settings it had. From the settings files of the new
  folder it takes the `deny` and `ask` rules and nothing else: their `allow`
  rules, hooks and environment variables take no force in a session that is
  already running. A session started in the worktree reads them like any
  project's.
- A session resumed after its worktree was removed opens in the folder it
  came from, and says so.

## A subagent in a worktree of its own

A subagent that changes files while other work goes on in the same checkout
can be given its own worktree. The agent asks for it when it starts the
subagent.

- Making the worktree is asked of you like a command, as it is for
  `enter_worktree`, before anything is added to the repository. Plan mode
  refuses it.
- The subagent's file tools and commands work only in that worktree. Its
  calls are decided by the session's mode and rules, as they stand when each
  call is made.
- A worktree the subagent left unchanged is removed when it ends.
- One with changes or commits is kept, and the subagent's report says where
  it is, on which branch, and how to bring the work over.
