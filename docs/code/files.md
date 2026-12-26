---
description: "The files Locus Code keeps: every file and folder under its home folder, what each holds, which are safe to delete and who can read them."
---

# Files and folders

Every file Locus Code keeps for itself, and what each holds. The files a
project checks in are listed under
[Project files and settings](configuration.md#project-files).

## The Locus Code home folder

Everything is under `~/.locus`, or under `LOCUS_CODE_HOME` when that is set.

| Path | Content |
|---|---|
| `settings.json` | your settings |
| `credentials.json` | your sign-ins to model providers: a plain file that only your account can read. It is not encrypted |
| `mcp-tokens/` | your sign-ins to [MCP servers](mcp.md#servers-that-ask-for-a-sign-in) made in the browser, and the tokens and values you typed at `/mcp add`, one file a server: plain files that only your account can read. They are not encrypted |
| `preferences.json` | the effort level you last chose for each model |
| `trusted.json` | the folders you trusted |
| `bypass-accepted.json` | that you accepted the bypass-permissions mode once |
| `history.jsonl` | the messages you sent, the last 500 of each project, readable by you only |
| `sessions/<project>/<session>/` | one session: its transcript, checkpoints, audit log, what it produced, and what `/rewind` needs |
| `<repository>/.locus/worktrees/<name>/` | the checkout of a session started with `--worktree` (in the project, not under `~/.locus`) |
| `locks/` | empty files that let two Locus Code processes take turns writing one file |
| `serve/<port>.json` | the address and the token of an engine started with [`locus acp --port`](editors.md#an-engine-that-is-already-running), readable by you only, while it runs |
| `keys/` | where you may keep the key the [audit log is signed with](audit.md#sign-the-log); nothing is put there for you |
| `memory/<project>/`, `memory/user/` | the notes kept between sessions |
| `logs/` | debug logs, with `--debug` |
| `cache/docs/` | the index and the pages of the Locus documentation, fetched at most once a day |
| `run-code/`, `sandbox/` | what the sandbox for programs and for commands starts with, and the record that it was tried on this machine |
| `engine/<version>/` | the Python engine of an install made with npm |

- A saved session stays until you delete its folder.
- Deleting `cache`, `run-code` or `sandbox` costs only the time to make them
  again.
- A session's transcript and audit log are written with your account's usual
  file permissions. On a machine other people sign in to, close the folder
  to them: `chmod 700 ~/.locus`.

## A session's folder

`sessions/<project>/<session>/` holds one session:

| Path | Content |
|---|---|
| `meta.json` | the title, the folder, the model, the mode, the totals and the times of the session |
| `transcript.jsonl` | the conversation as you saw it, one event per line |
| `checkpoints/` | the conversation as the model sees it, saved as the session runs |
| `audit.jsonl` | every permission decision. See [Audit log](audit.md) |
| `produced.json` | the artifacts, findings and sources the session recorded |
| `results/` | tool results too long to keep in the conversation, kept whole |
| `rewind/` | what [`/rewind`](rewind.md) needs: the turns, the file changes of each, and the conversation before each |
| `<session>/observation-pack/` | with [`observationPack`](context.md#old-results-as-placeholders) on: the tool results that were replaced by placeholders, whole, as plain text |
| `schedules.json` | the session's [loops and schedules](schedules.md) |

## The administrator's file

One file is outside the home folder: the settings an administrator enforces,
at a path only an administrator can write. See
[For administrators](administrators.md).
