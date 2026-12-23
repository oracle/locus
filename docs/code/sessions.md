---
description: "Sessions in Locus Code: every session is saved as it runs. Continue the latest, resume one by id, rename, fork, and list what a session produced."
---

# Sessions

Each session is saved as it runs: the conversation, its checkpoints, the
audit log and what it produced. This page covers taking a session up again,
forking one, several sessions in one project, and what a session produced.

## Resume a session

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
  `sessions/` in the [Locus Code home folder](files.md).
  `locus sessions --json` prints the list for a script.

## Fork a session

`/fork [title]` saves the conversation so far as a second session and stays in
the first. Use it to try another approach from the same point: open the copy
with `/resume`, or in a second terminal with `--resume <id>`. The two sessions
share nothing after the fork, and the audit log stays with the first.

## Several sessions in one project

A session that is already open in another Locus Code says so when it is opened
again. It still works; two programs writing one conversation overwrite each
other, so a fork is the better choice.

Sessions, subagents and separate Locus Code processes can work in one project
at the same time. Changes to one file take turns. A change that arrives after
another session changed the file is refused, and the agent reads the file
again before it retries, so no edit is overwritten without notice.

Two sessions that work on different things in one repository are better
kept apart, each in a [worktree](worktrees.md) of its own.

## Take a conversation away

| Command | Effect |
|---|---|
| `/export [file]` | writes the conversation to a Markdown file in the project folder. Without a name it is `locus-code-<date>-<time>-<title>.md`; a file that exists is not replaced |
| `/copy` | copies the last answer to the clipboard |

Tool output over 4,000 characters and changes over 200 lines are cut in an
export.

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

## Related

- [Going back](rewind.md) returns a session to before a turn.
- [Long conversations](context.md) says what a summary of the older turns
  keeps.
- [Files and folders](files.md) shows what a session's folder holds.
