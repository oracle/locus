---
description: "Every tool the Locus Code agent can call, by name: files, shell, subagents, the web, skills, memory and MCP, with what each does and whether it asks first."
---

# Tools reference

The tools the agent can call, by the names used in permission rules, hook
matchers and subagent files. `/status` lists the tools of the session you
are in: some are offered only where they can work.

How a call is decided depends on the [permission mode](permissions.md#modes)
and your [rules](permissions.md#rules). The last column says what a tool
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

## Shell

| Tool | What it does | Counts as |
|---|---|---|
| `bash` | runs a command line in the project folder, in the foreground or the background | a command; a read-only command such as `ls` or `git status` runs without a question |
| `bash_output` | reads what a background command has printed so far | a read |
| `wait_shell` | waits until a background command exits or prints a line that matters | a read |
| `write_stdin` | types into a background command that is waiting for input | nothing to decide: the command was decided when it started |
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
| `task` | hands a piece of work to a [subagent](subagents.md), waited for or in the background | what the subagent then does is decided call by call |
| `list_agents` | lists the subagent types | a read |
| `task_output` | reads what a background subagent reported | a read |
| `task_send` | sends a subagent a message | nothing to decide |
| `task_stop` | ends a background subagent | nothing to decide |
| `team` | puts a [saved team](working.md#saved-teams-and-workflows) to work | a read; the members' calls are decided one by one |
| `run_workflow` | runs a [saved workflow](working.md#saved-teams-and-workflows) | a program; each call it makes is decided too |
| `run_code` | runs a [program that calls tools](working.md#programs-that-call-tools) | a program; each call it makes is decided too |
| `enter_worktree`, `exit_worktree` | moves the session into a [git worktree](interface.md#moving-a-session-that-is-already-running) and back | making a worktree is a command; removing one that holds work is asked every time |

## Loops and schedules

| Tool | What it does | Counts as |
|---|---|---|
| `continue_later` | ends the turn and has the agent started again after a wait | nothing to decide |
| `schedule_create` | schedules a prompt, once or on a repeat | nothing to decide |
| `schedule_list` | lists what is scheduled | a read |
| `schedule_delete` | removes a schedule | nothing to decide |

See [Loops and scheduled prompts](working.md#loops-and-scheduled-prompts).

## The web and documentation

| Tool | What it does | Counts as |
|---|---|---|
| `web_fetch` | fetches a page and returns its text | a use of the network: asked for, unless a rule allows it |
| `web_search` | searches the web | a use of the network: asked for, unless a rule allows it |
| `locus_docs` | searches the Locus documentation | a read |
| `browser_open`, `browser_click`, `browser_type` | opens a page, clicks and types in a browser | see [Browser](tools.md#browser) |
| `browser_read`, `browser_links`, `browser_screenshot`, `browser_tabs` | reads the page that is open, its links, a picture of it, and the open tabs | see [Browser](tools.md#browser) |

## Skills and memory

| Tool | What it does | Counts as |
|---|---|---|
| `skills` | loads the instructions of a [skill](skills.md) | a read |
| `skill_file` | reads, lists and searches the files that come with a skill | a read |
| `recall` | reads a [note kept between sessions](memory.md#notes-between-sessions) in full | a read |
| `remember` | saves a note | nothing to decide; a note that reads like a credential is refused |
| `forget` | deletes a note | nothing to decide |

## What a session produced

| Tool | What it does | Counts as |
|---|---|---|
| `record_artifact` | records a file made for you to take away | nothing to decide |
| `record_source` | records a page or file a piece of research rests on | nothing to decide |
| `report_findings` | reports the problems a review found, as a list | nothing to decide |

See [What a session produced](interface.md#what-a-session-produced).

## Code intelligence and a second opinion

| Tool | What it does | Counts as |
|---|---|---|
| `lsp` | asks a language server for a definition, references, symbols or diagnostics | a read; starting a server asks first, in every mode but auto |
| `advisor` | puts a question to a second model | a read |

See [Code intelligence](tools.md#code-intelligence) and
[A second opinion](tools.md#a-second-opinion).

## Long results

| Tool | What it does | Counts as |
|---|---|---|
| `fetch_tool_result` | reads the rest of a result that was too long to keep in the conversation | a read |
| `drop_tool_result` | takes a result the agent no longer needs out of the conversation | nothing to decide |
| `tool_search` | finds and loads an MCP tool that was held back | a read |

## Pictures, speech and video

| Tool | What it does | Counts as |
|---|---|---|
| `zoom_image` | sends the model a region of a picture at full size | a read |
| `generate_image`, `generate_speech`, `generate_video` | has a media model make a picture, a clip of speech or a video | billed to your account: asked for in the `default` and `accept-edits` modes. See [Pictures, speech and video made for you](tools.md#pictures-speech-and-video-made-for-you) |

## MCP servers

| Tool | What it does | Counts as |
|---|---|---|
| `mcp__<server>__<tool>` | a tool of a connected [MCP server](mcp.md) | asked for, unless a rule allows it |
| `list_mcp_resources` | lists what the connected servers publish | a read |
| `read_mcp_resource` | reads one resource of a server | like a tool of that server |

## Naming a tool

- In a [permission rule](permissions.md#rules), file and shell tools are
  written with their rule names, as in `Bash(npm test)`, `Read(.env)` and
  `Edit(infra/**)`. An MCP tool is named in full: `mcp__notes__shout`.
- In a [hook matcher](hooks.md#where-hooks-are-set), use the names on this
  page: `edit|multi_edit|write`.
- In a [subagent file](subagents.md#front-matter), names are compared
  without case, `_` and `-`, so `WebFetch` names `web_fetch`.
