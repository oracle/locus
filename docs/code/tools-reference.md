---
description: "Every tool the Locus Code agent can call, by name: files, shell, subagents, the web, skills, memory and MCP, with what each does and whether it asks first."
---

# Tools reference

The tools the agent can call, by the names used in hook matchers and
subagent files. Permission rules have names of their own for file and shell
tools: see [Naming a tool](#naming-a-tool). `/status` lists the tools of the
session you are in: some are offered only
[where they can work](#when-a-tool-is-offered).

How a call is decided depends on the [permission mode](permissions.md#modes)
and your [rules](permission-rules.md). The last column says what a tool
counts as.

## Files and search

| Tool | What it does | Counts as |
|---|---|---|
| `read` | reads a file, a part of a long one, or a picture | a read |
| `ls` | lists a folder | a read |
| `glob` | finds files by a name pattern | a read |
| `grep` | searches file contents | a read |
| `edit` | replaces a piece of text in a file | a file change |
| `multi_edit` | several replacements in one file, as one change | a file change |
| `write` | creates a file or replaces its contents | a file change |
| `apply_patch` | applies a patch that can add, update and delete files; given to models that write patches well | a file change |
| `notebook_edit` | replaces, inserts or deletes a cell of a Jupyter notebook | a file change |

Where ripgrep (`rg`) is installed outside the project, `glob` and `grep`
leave out the files that `.gitignore` names. Without it they search every
file outside folders such as `.git`, `node_modules` and `.venv`.

## Shell

| Tool | What it does | Counts as |
|---|---|---|
| `bash` | runs a command line in the project folder, in the foreground or the background | a command; a read-only command such as `ls` or `git status` runs without a question |
| `bash_output` | reads what a background command has printed so far | a read |
| `wait_shell` | waits until a background command exits or prints a line that matters | a read: it never asks. A `deny` rule that names it refuses it |
| `write_stdin` | types into a background command that is waiting for input | a command, never a read-only one. The text is read as a command line, so the never-run list and your `Bash` rules hold for it. "Don't ask again" is not offered. See [Asked each time](working.md#asked-each-time) |
| `kill_shell` | ends a background command | nothing to decide |

## Planning and questions

| Tool | What it does | Counts as |
|---|---|---|
| `todo_write`, `todo_read` | keeps the task list shown while the agent works | nothing to decide |
| `ask_user` | puts a question to you, with choices | nothing to decide |
| `enter_plan_mode` | moves the session into plan mode | a change of mode, shown to you |
| `exit_plan_mode` | presents the plan and waits for your answer | a change of mode, decided by you |

## Subagents and background work

| Tool | What it does | Counts as |
|---|---|---|
| `task` | hands a piece of work to a [subagent](subagents.md), waited for or in the background | a read; what the subagent then does is decided call by call. Giving the subagent [a worktree of its own](worktrees.md#a-subagent-in-a-worktree-of-its-own) is a command, asked for before the worktree is made, like `enter_worktree` |
| `list_agents` | lists the subagent types | a read |
| `task_output` | reads what a background subagent reported | a read |
| `task_send` | sends a subagent a message | nothing to decide |
| `task_stop` | ends a background subagent | nothing to decide |
| `team` | puts a [saved team](teams.md) to work | a read; the members' calls are decided one by one |
| `run_workflow` | runs a [saved workflow](teams.md) | a read: it starts without a question, inside the sandbox for programs, and each call it makes is decided like any other. Offered with `"programs": {"unconfined": true}` on a machine with no sandbox, it is asked for, also in `auto`. Where it is asked for, the dialog shows the file that would run, and a file that changed after you saw it is not run |
| `run_code` | runs a [program that calls tools](tools.md#programs-that-call-tools) | a read: it starts without a question, inside the sandbox for programs, and each call it makes is decided like any other. Offered with `"programs": {"unconfined": true}` on a machine with no sandbox, each program is asked for with its code shown, also in `auto` |
| `enter_worktree`, `exit_worktree` | moves the session into a [git worktree](worktrees.md#moving-a-session-that-is-already-running) and back | making a worktree is a command; removing one that holds work is asked every time |

## Loops and schedules

| Tool | What it does | Counts as |
|---|---|---|
| `continue_later` | ends the turn and has the agent started again after a wait | nothing to decide |
| `schedule_create` | schedules a prompt, once or on a repeat | nothing to decide |
| `schedule_list` | lists what is scheduled | a read |
| `schedule_delete` | removes a schedule | nothing to decide |

See [Loops and scheduled prompts](schedules.md).

## The web and documentation

| Tool | What it does | Counts as |
|---|---|---|
| `web_fetch` | fetches a page and returns its text | a use of the network: asked for in the `default`, `accept-edits` and `plan` modes, unless a rule allows it. In `auto` it runs after the second look |
| `web_search` | searches the web | a use of the network: asked for in the `default`, `accept-edits` and `plan` modes, unless a rule allows it. In `auto` it runs |
| `locus_docs` | searches the Locus documentation | a read |
| `browser_open`, `browser_click`, `browser_type` | opens a page, clicks and types in a browser | see [Browser](tools.md#browser) |
| `browser_read`, `browser_links`, `browser_screenshot`, `browser_tabs` | reads the page that is open, its links, a picture of it, and the open tabs | see [Browser](tools.md#browser) |

## Skills and memory

| Tool | What it does | Counts as |
|---|---|---|
| `skills` | loads the instructions of a [skill](skills.md) | a read |
| `skill_file` | reads, lists and searches the files that come with a skill | a read; a `deny` or `ask` rule that names it holds |
| `recall` | reads a [note kept between sessions](memory.md#notes-between-sessions) in full | a read |
| `remember` | saves a note | a note about the project is kept without a question. A note [kept for every project](memory.md#notes-between-sessions) is asked for, with the note shown, in every mode but bypass, unless a rule allows it. A note that reads like a credential is refused |
| `forget` | deletes a note | nothing to decide |

## What a session produced

| Tool | What it does | Counts as |
|---|---|---|
| `record_artifact` | records a file made for you to take away | nothing to decide |
| `record_source` | records a page or file a piece of research rests on | nothing to decide |
| `report_findings` | reports the problems a review found, as a list | nothing to decide |

See [What a session produced](sessions.md#what-a-session-produced).

## Code intelligence and a second opinion

| Tool | What it does | Counts as |
|---|---|---|
| `lsp` | asks a language server for a definition, references, symbols or diagnostics | a read; starting a server asks first, except in the `auto` and bypass modes. Your `Read` rules hold for the file it is pointed at. It reads only files inside the project, never where the sign-ins are stored |
| `advisor` | puts a question to a second model | a read |

See [Code intelligence](tools.md#code-intelligence) and
[A second opinion](tools.md#a-second-opinion).

## Long results

| Tool | What it does | Counts as |
|---|---|---|
| `fetch_tool_result` | reads the rest of a result that was too long to keep in the conversation | a read |
| `drop_tool_result` | takes a result the agent no longer needs out of the conversation | nothing to decide |
| `obs_recall` | reads back the exact text of an earlier result that was [archived and replaced by a placeholder](context.md#old-results-as-placeholders). Offered while `observationPack` is on | a read |
| `tool_search` | finds and loads an MCP tool that was held back | a read |

## Pictures, speech and video

| Tool | What it does | Counts as |
|---|---|---|
| `zoom_image` | sends the model a region of a picture at full size | a read; your `Read` rules hold for the picture it is pointed at. It reads only a picture inside the project, never where the sign-ins are stored: a PNG, JPEG, GIF or WebP by its content |
| `generate_image`, `generate_speech`, `generate_video` | has a media model make a picture, a clip of speech or a video | billed to your account: asked for in the `default` and `accept-edits` modes, and refused in `plan`. See [Pictures, speech and video made for you](tools.md#pictures-speech-and-video-made-for-you) |

## MCP servers

| Tool | What it does | Counts as |
|---|---|---|
| `mcp__<server>__<tool>` | a tool of a connected [MCP server](mcp.md) | asked for in the `default`, `accept-edits` and `plan` modes, unless a rule allows it. In `auto` it runs after the second look |
| `list_mcp_resources` | lists what the connected servers publish | a read |
| `read_mcp_resource` | reads one resource of a server | like a tool of that server |

## When a tool is offered

Most tools are in every session. These depend on where the session runs:

| Tool | Offered when |
|---|---|
| `ask_user` | somebody can be asked: not in a run with `-p` |
| `task_output`, `task_send`, `task_stop` | the session has an interface. A run with `-p` waits for every subagent |
| `continue_later`, `schedule_create`, `schedule_list`, `schedule_delete` | the interface can start a turn for the agent, and `"wake"` is not turned off |
| `enter_worktree`, `exit_worktree` | the folder is in a git repository |
| `apply_patch` | the model writes patches well, or `LOCUS_CODE_EDIT_TOOLS` is `patch` or `both` |
| `edit`, `multi_edit`, `write` | always, unless `LOCUS_CODE_EDIT_TOOLS` is `patch` |
| `run_code`, `run_workflow` | programs are not turned off with `"programs": false`, and the machine has a sandbox for them or `"programs": {"unconfined": true}` is set |
| `web_search` | the session's provider can search, or `webSearch.model` names a model that can |
| the `browser_` tools | a browser is set up; see [Browser](tools.md#browser) |
| `lsp` | a language server for one of its languages is installed outside the project, or the settings spell out its path |
| `advisor` | `advisor.model` names a model |
| `remember`, `recall`, `forget` | notes are not turned off with `"memory": false` |
| `zoom_image` | the model can see pictures, and the machine has a program that cuts them, installed outside the project |
| `list_mcp_resources`, `read_mcp_resource` | a connected server publishes resources |

## Naming a tool

- In a [permission rule](permission-rules.md), file and shell tools are
  written with their rule names: `Bash(npm test)` for `bash` and for the
  text `write_stdin` types, `Read(.env)` for `read`, `ls`, `glob`, `grep`
  and the file `zoom_image` or `lsp` is pointed at, `Edit(infra/**)` for every
  tool that changes a file, `Write(docs/**)` for `write` alone, `WebFetch`
  and `WebSearch`. Any other tool is named as on this page, and an MCP tool
  in full: `mcp__notes__shout`.
- In a [hook matcher](hooks.md#where-hooks-are-set), use the names on this
  page: `write|edit|multi_edit|apply_patch|notebook_edit` for every tool that
  changes a file.
- In a [subagent file](subagents.md#front-matter), names are compared
  without case, `_` and `-`, so `WebFetch` names `web_fetch`.
