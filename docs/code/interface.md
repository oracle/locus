---
description: "The Locus Code terminal interface: every key, prompt history, your own commands, long conversations, saved sessions, worktrees, and what a session produced."
---

# The interface and sessions

This page covers the terminal interface and its keyboard shortcuts, long
conversations, saved sessions and worktrees, and what a session produced.

## In the interface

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

| Key | Action |
|---|---|
| Enter | send; while a turn runs the message waits, and the agent reads it at its next step |
| Shift+Enter | new line, for a multi-line message; also Alt+Enter, Ctrl+J, or a backslash followed by Enter. A Windows console hands Shift+Enter over as Enter: use one of the others |
| Esc | interrupt the running turn, or close a menu |
| Shift+Tab | cycle the permission modes |
| Tab, on an empty prompt | put the example shown in grey into the prompt, to edit or send |
| Up, Down | move within a message of several lines, then walk the [prompt history](#prompt-history-and-pastes) |
| Up, on an empty prompt | take the last waiting message back, when one waits |
| Ctrl+O | show tool output, diffs and thinking in full |
| Ctrl+L | clear the screen and draw it again |
| Ctrl+C | clear the input; twice on an empty input quits |
| Ctrl+D | quit, when the input is empty |
| Ctrl+Z | suspend; `fg` in the shell brings the session back. Windows has no suspend: the key says so and the session stays |
| Ctrl+V | paste a picture from the clipboard; Alt+V where the terminal keeps Ctrl+V. A picture file dragged into the terminal is attached too |
| PgUp, PgDn | scroll a long change in an approval dialog; also Shift+Up and Shift+Down |
| `@` | [mention a file or a folder](#mentions) |
| `!` | [run a shell command yourself](#your-own-commands) |
| `/` | commands |

`/` opens the list of commands, and typing narrows it. The list holds the
built-in commands, the commands of the project and of your `~/.locus`, and
the skills. [Slash commands](commands.md) describes each one. In an open list, Up
and Down move, Tab completes the name, Enter runs it and Esc closes the list.

### Editing keys

The same keys edit the prompt, the text field of a dialog and a free answer
to a question.

| Key | Action |
|---|---|
| Left, Right | one character |
| Ctrl+Left, Ctrl+Right; Alt+B, Alt+F | one word |
| Home, End; Ctrl+A, Ctrl+E | the start and the end of the line |
| Backspace, Delete; Ctrl+H, Ctrl+D | delete one character |
| Ctrl+W; Alt+Backspace | delete the word before the cursor |
| Alt+D; Alt+Delete | delete the word after the cursor |
| Ctrl+K, Ctrl+U | delete to the end, and to the start, of the line |
| Ctrl+Y | put back what a word or line deletion last removed |

### Keys in a dialog

| Dialog | Key | Action |
|---|---|---|
| Approval | Up, Down, then Enter | choose an answer |
| Approval | a digit | move to the answer with that number; Enter confirms |
| Approval | Tab, on "No" | type what the agent should do instead |
| Approval | Esc | decline, and end the turn |
| A question from the agent | Up, Down, or a digit | move to a choice |
| A question from the agent | Space | tick a choice, where several may be chosen |
| A question from the agent | Enter | answer; on the last line, type an answer of your own |
| A question from the agent | Left, Right | the question before, and the next one |
| A question from the agent | Esc | leave the question unanswered |

"No, and tell the agent what to do instead" opens a text field. Enter with
text sends it to the agent and the turn goes on. Enter on an empty field
declines and ends the turn, and Esc goes back to the answers.

### Prompt history and pastes

- Up and Down walk the messages you sent before in this project, newest
  first. What you were typing comes back when you walk past the newest.
- The last 500 messages of each project are kept, your `!` commands among
  them, in `history.jsonl` in the [Locus Code home folder](configuration.md#where-it-keeps-its-files),
  a file only you can read.
- A paste of more than 2,000 characters or 30 lines is shown as one label,
  such as `[Pasted text #1 +42 lines]`. The whole text is sent with the
  message.

### Mentions

`@` opens a list of the project's files, and typing narrows it. A name with
spaces is written `@"my file.md"`.

- A mentioned file is read into the message under the same rules as the
  agent's own `read`, so a `deny` rule for `Read` holds here too.
- A file of more than 60,000 characters is cut there, with a note that the
  agent reads the file for the rest.
- A mentioned folder is listed, not read.
- A mentioned picture is attached for a model that can see pictures.

### Your own commands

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

### While the agent works

A command that runs longer than half a second shows what it prints as it
prints it: the last lines under the command, more with Ctrl+O. When the
command ends, its result takes their place.

- A command you run yourself with `!` shows its output when it ends.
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

### Long conversations

The status row under the prompt shows how full the model's context window
is, as `42% context`, beside the model, the effort level and the cost.

- When the conversation nears the limit, the older turns are summarized
  and the work goes on. A notice says so, with the size before and after in
  tokens.
- `/compact` does the same when you ask. The session's model writes the
  summary, the last two turns are kept word for word, and everything older
  becomes the summary.
- `/compact keep the decisions about the schema` tells the summary what to
  hold on to.
- The conversation as it was stays in the session's checkpoints.
- `/clear` starts a new session when the task has changed.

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

A session taken up again opens on the model, the effort level and the
permission mode it was left in. `--model`, `--effort` and `--mode` on the
same command line replace them.

- A session left in a mode that has been turned off since opens in
  `default`.
- A session left in bypass mode goes back into it only where the mode is
  still allowed and was accepted. Otherwise it opens in `default` and says
  so.
- Saved sessions are kept until you remove them: each is a folder under
  `sessions/` in the [Locus Code home folder](configuration.md#where-it-keeps-its-files).
  `locus sessions --json` prints the list for a script.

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
