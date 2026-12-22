---
description: "Recipes for everyday work with Locus Code: understand a codebase, fix a bug, write tests, plan a change, review a branch, run sessions side by side, script it."
---

# Common tasks

Recipes for everyday work. Each one is a request to type and the commands
that go with it. They work in any codebase; swap in your own file and
function names. Where a recipe shows several requests, send them one after
the other.

## Understand a codebase

```text
give me an overview of this codebase: the main parts and how they fit together
```

```text
how does a request get from the HTTP handler to the database?
```

```text
where is the retry limit set, and what reads it?
```

- Start wide, then narrow. The agent searches and reads; it asks nothing for
  that.
- `@src/server/routes.py` puts a file in front of it. `@` completes names as
  you type.
- In a project without an `AGENTS.md`, `/init` writes down what it found, so
  later sessions start with it.

## Fix a bug

```text
the import fails on a file with an empty last line. Here is the error: ...
```

```text
reproduce it with a test first, then fix it, then run the suite
```

- Paste the error, and say how to run the failing case when you know it.
- Asking for the test first gives the agent a check to run after the fix.
- Each file change is shown as a diff before it is made. Shift+Tab moves to
  accept-edits when you have seen enough of them.

## Write tests

```text
find the functions in src/billing/ that have no test
```

```text
add tests for the empty-input and the negative-amount cases of charge(),
in the style of tests/test_refunds.py
```

```text
run them and fix what fails
```

Pointing at an existing test file gets tests that match the project's style.

## Plan a larger change first

Shift+Tab until the mode is plan, or start with `locus --mode plan`. In plan
mode nothing is changed or run: the agent reads, then presents a plan and
waits.

```text
move the session store from files to SQLite. Plan it first.
```

- Approve the plan and the agent carries it out. Decline it with a line of
  direction and it plans again.
- `/rewind` goes back to before a turn, the conversation and the files, when
  a change went the wrong way.

## Review a change

| When | Command |
|---|---|
| Before a commit, or on a branch | `/review` reads the changes and reports the problems as a list, most serious first |
| On an open pull request | `/autofix-pr` reads its failing checks and review comments, fixes what is the code's fault, and pushes to the pull request's branch |
| From a script | `git diff main \| locus -p "review this diff"` |

`/review` changes no file.

`/autofix-pr [number]` reads the pull request with the GitHub CLI (`gh`). It
never force-pushes, merges or closes, and reports what it left for a person.
Where the checks take long it schedules itself to look again, which works
while the session is open.

## Work on two things at once

Give each line of work its own git worktree, so two sessions do not edit the
same checkout:

```bash
locus --worktree fix-parser
locus --worktree add-export     # in a second terminal
```

Each session works on its own branch. A worktree nothing was changed in is
removed when its session ends; one with work in it is kept and reported.
[A session in a worktree of its own](interface.md#a-session-in-a-worktree-of-its-own)
has the details.

## Hand a part to a subagent

```text
use a subagent to find every place the old config format is still read
```

```text
split this migration into parts and work on them in parallel
```

- A subagent has its own conversation, so a wide search does not fill the
  main one.
- `/swarm <goal>` has the agent split a goal and run the parts at once.
- `/tasks` shows what runs in the background.

See [Subagents](subagents.md).

## Come back to a session

```bash
locus -c          # continue the most recent session of this folder
locus -r          # choose from the saved sessions
```

`/rename <title>` gives a session a name you will recognize in the list.
`/fork` saves the conversation as a second session, to try another way from
the same point.

## Show it a picture

- Ctrl+V pastes a picture from the clipboard; Alt+V where the terminal keeps
  Ctrl+V.
- Drag a picture file into the terminal, or mention it as `@screenshot.png`.

```text
this is what the page looks like now. Make the header match the mock-up
in @design/header.png
```

The model has to be one that sees pictures. `/model` marks those with
`vision`.

## Use it in a script

```bash
locus -p "list the public functions in src/ that have no test"
git diff --staged | locus -p "write a commit message for this diff"
locus -p "fix the failing test" --mode auto --output-format json
```

- `-p` runs one prompt, prints the answer and exits.
- A run like this cannot ask. Choose `--mode accept-edits` or `--mode auto`,
  or add `allow` rules, for work that changes things.
- `--output-format json` prints one result object for a program to read.

See [Scripts, scoring and editors](automation.md).

## Run something on a schedule

```text
/loop 10m check whether the deploy finished, and say so when it has
```

```text
/goal the test suite passes
```

`/loop` runs a prompt again and again while the session is open. `/goal`
keeps the agent working until a check says the condition is met. See
[Loops and scheduled prompts](working.md#loops-and-scheduled-prompts) and
[Goals](working.md#goals).

## Teach it how your team works

| What | Where | Page |
|---|---|---|
| What holds for every task: build, test, conventions | `AGENTS.md` | [Instructions and memory](memory.md) |
| A procedure for one kind of task | a skill in `.locus/skills/` | [Skills](skills.md) |
| A request you type often | a command in `.locus/commands/` | [Commands of your own](commands.md#commands-of-your-own) |
| What must happen every time, whatever the model decides | a hook | [Hooks](hooks.md) |
| More tools: a tracker, a database | an MCP server | [MCP servers](mcp.md) |

After a session that worked something out, `/learn` writes the procedure
down as a skill.
