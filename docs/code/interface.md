---
description: "The Locus Code terminal interface: every key and slash command, saved sessions, a session in a git worktree of its own, and what a session produced."
---

# The interface and sessions

The terminal interface, saved sessions and worktrees, and what a session
produced.

## In the interface

While the engine starts, the banner's box is already there and the Locus mark
in it turns. It comes to rest when the session opens, so it adds no wait.

A session opens with a banner:

- the name and version, and under it the official name of the SDK that Locus
  Code is part of
- the model with its effort level, the permission mode and the folder
- a tip, when there is one to give: `/init` in a project without an
  `AGENTS.md`, or a note that it was started in the home folder
- the last three sessions of the folder, which `/resume` opens

The list of sessions is asked for before the session opens and waited for
less than half a second. A list that takes longer is left out.

| Key | Action |
|---|---|
| Enter | send; while a turn runs the message waits, and the agent reads it at its next step |
| Up, on an empty prompt | take the last waiting message back |
| Shift+Enter | new line |
| Esc | interrupt the running turn, or close a menu |
| Shift+Tab | cycle the permission modes |
| Tab, on an empty prompt | put the example shown in grey into the prompt, to edit or send |
| Ctrl+O | show tool output, diffs and thinking in full |
| Ctrl+C | clear the input; twice on an empty input quits |
| Ctrl+Z | suspend; `fg` in the shell brings the session back |
| Ctrl+V | paste a picture from the clipboard; Alt+V where the terminal keeps Ctrl+V |
| PgUp, PgDn | scroll a long change in an approval dialog |
| `@` | mention a file; a name with spaces is written `@"my file.md"` |
| `!` | run a shell command in the workspace |
| `/` | commands |

| Command | Action |
|---|---|
| `/help` | commands and keys |
| `/model`, `/mode` | choose the model or the permission mode |
| `/login [provider]`, `/logout [name]` | sign in to a model provider, or remove a sign-in |
| `/status`, `/cost` | model, mode, context, tokens, cost and tools |
| `/compact [instructions]` | summarize the conversation to free context |
| `/clear`, `/resume` | start a new session, or resume an earlier one |
| `/rename <title>` | give this session a title |
| `/fork [title]` | save the conversation so far as a second session |
| `/rewind [turn]` | go back to before a turn: the conversation, and the files the agent changed |
| `/tasks`, `/tasks stop [id]`, `/tasks tell <id> <message>` | what runs in the background, ending it, and sending a background subagent a message |
| `/worktree`, `/worktree enter [name]`, `/worktree exit [keep \| remove \| discard]` | move this session into a git worktree of its own, and back |
| `/loop [interval] <prompt>`, `/loop stop [id]` | run a prompt again and again; list and end what is scheduled |
| `/goal <condition>`, `/goal clear` | work until a check says the condition is met; show or drop the goal |
| `/export [file]` | write the conversation to a Markdown file |
| `/memory`, `/memory save`, `/memory tidy` | show the notes kept between sessions, look for new ones, put them in order |
| `/remember <what to keep>` | keep a note for later sessions |
| `/artifacts` | what this session produced: files, review findings, sources |
| `/learn [subject]` | turn what was worked out in this conversation into a skill |
| `/init` | write an `AGENTS.md` for this project |
| `/review` | review the uncommitted changes, and report the findings as a list |
| `/autofix-pr [number]` | fix the failing checks and the review comments of this branch's pull request |
| `/swarm <goal>` | split a goal into parts and work on them with several subagents at once |
| `/team [<name> <goal>]`, `/team save <name> <what it is for>` | put a saved team of subagents to work; list the teams; write one |
| `/workflow [<name> [arguments]]`, `/workflow save <name> <what it does>` | run a saved workflow; list them; write one |
| `/effort [level]` | choose how hard the model thinks: a list without a level; `default` forgets the choice |
| `/sandbox [on \| off]` | show what the sandbox for shell commands allows, or switch it for the session |
| `/audit` | verify the session's audit log |
| `/trust` | put this folder's own settings in force |
| `/exit` | quit |

### While the agent works

A command that runs longer than half a second shows what it prints as it
prints it: the last lines under the command, more with Ctrl+O. When the
command ends, its result takes their place.

- A command you run yourself with `!` shows its output when it ends.
- A run without the interface reports a command's result only.

A message sent while a turn runs waits under the prompt. The agent reads it
after the tool call it is making, and takes it into account in the same turn.

- A turn that ends without another tool call leaves the message waiting, and
  it runs as the next turn.
- A `/` command, a `!` line and a message with a picture are turns of their
  own: they wait for the turn to end, and so does what was sent after them.
- Until the agent has read a message, Up on an empty prompt takes it back.

## Sessions

Each session is saved as it runs.

```bash
locus sessions          # sessions of this directory
locus sessions --all    # every saved session
locus --continue        # pick up the most recent one
locus --resume          # choose from a list
locus --resume <id>     # open one by its id
```

`/rename <title>` sets the title a session is listed under.

`/fork [title]` saves the conversation so far as a second session and stays in
the first. Use it to try another approach from the same point: open the copy
with `/resume`, or in a second terminal with `--resume <id>`. The two sessions
share nothing after the fork, and the audit log stays with the first.

A session that is already open in another Locus Code says so when it is opened
again. It still works; two programs writing one conversation overwrite each
other, so a fork is the better choice.

Sessions, subagents and separate Locus Code processes can work in one project
at the same time. Changes to one file take turns. A change that arrives after
another session changed the file is refused, and the agent reads the file
again before it retries, so no edit is overwritten without notice.

### A session in a worktree of its own

Two sessions that work on different things in one repository are better kept
apart. `--worktree` gives a session its own checkout and its own branch:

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

### Moving a session that is already running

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
- A session resumed after its worktree was removed opens in the folder it
  came from, and says so.

### A subagent in a worktree of its own

A subagent that changes files while other work goes on in the same checkout
can be given its own worktree. The agent asks for it when it starts the
subagent.

- The subagent's file tools and commands work only in that worktree.
- A worktree the subagent left unchanged is removed when it ends.
- One with changes or commits is kept, and the subagent's report says where
  it is, on which branch, and how to bring the work over.

## What a session produced

A conversation scrolls away. Three kinds of things are kept where you find
them again, and `/artifacts` lists them:

| Kind | What it is | Recorded with |
|---|---|---|
| Artifact | a file the agent made for you to take away: a report, a diagram, a plan | `record_artifact` |
| Finding | one problem a review found: where, how serious, what is wrong, what sets it off | `report_findings` |
| Source | a page or a file a piece of research rests on | `record_source` |

- `/review` ends with a report of findings. Reported again after the fixes,
  each finding says whether it was fixed or left.
- They are kept with the session in `produced.json`, and `/export` carries
  them.
- A run without the interface returns them as `produced` in its result
  object.
