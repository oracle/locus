---
description: "Subagents in Locus Code: the built-in explore and general types, your own types as Markdown files in .locus/agents, and how the agent starts and steers them."
---

# Subagents

A subagent is a second agent the session's agent hands a piece of work to. It
has its own conversation, so what it reads does not fill the context of the
main one, and it reports back in a few lines.

The agent starts subagents by itself when a task splits into parts or needs
a wide search. You can also define your own types: a reviewer with read-only
tools, a test writer with its own instructions, a planner on another model.

## Built-in types

| Type | What it is for | Tools |
|---|---|---|
| `explore` | read-only research across the codebase: finding files, searching code, working out how something is built | `read`, `ls`, `glob`, `grep`, `skill_file`, `locus_docs` |
| `general` | a self-contained task with several steps, changes included | the session's tools, without the ones that belong to the main conversation |

Some tools stay with the main conversation, whatever the type:

- questions to you, and plan mode
- starting and steering subagents
- programs that call tools, saved teams and saved workflows
- the browser
- the notes kept between sessions
- the record of sources, findings and files made
- schedules, worktrees and the second opinion

What a subagent does goes through the same
[permission modes and rules](permissions.md) as the main agent.

## Define a type

A subagent type is a Markdown file: a front matter block for the settings,
and the body as its instructions.

```markdown
---
name: reviewer
description: Reviews a change for bugs. Use after a change, before a commit.
tools: read, grep, glob, bash
disallowed_tools: [write, edit]
max_turns: 20
effort: high
---
You review code changes. Read the diff, then enough of the surrounding code
to judge each change in context. Report real problems only, most serious
first, each with its file and line and the input that triggers it.
```

| Folder | Applies to |
|---|---|
| `.locus/agents/<name>.md` | the project |
| `~/.locus/agents/<name>.md` | you, in every project |

A project's file wins over yours of the same name, and either replaces a
built-in type of that name. The agent sees every type with its description
through `list_agents`, and picks one when it starts a subagent.

A project's file takes a name that is already in use only in a
[trusted folder](security.md#trust). Before that the built-in type or your
own stays, the project's is left out, and the session says so with what else
is held back. `/trust` puts it in force.

- The project is the folder `locus` is started in. Its `.locus/` folder is
  read from that folder only, not from the folders above it. In a repository,
  start `locus` at the top, where `.locus/` is.
- A session reads the types when it starts, and again when the model is
  changed or the folder is trusted. After you add or change a file, start a
  new session to be sure; `locus --continue` keeps the conversation.
- To check, ask the agent which subagent types it has.

### Front matter

| Field | Meaning |
|---|---|
| `name` | the type's name; the file name without `.md` when left out |
| `description` | when to use this type, written for the agent that chooses |
| `tools` | the tools it may use: names separated by commas or spaces, or a list. `*` and `?` match as in a file pattern, so `mcp__github__*` names every tool of one server |
| `disallowed_tools` | tools it may never use, whatever `tools` says |
| `model` | the model it runs on, as `provider:model`; the session's model when left out or set to `inherit` |
| `effort` | how hard its model thinks: `low`, `medium`, `high`, `xhigh` or `max` |
| `max_turns` | the most model calls it makes for one task; 40 when left out |
| `token_budget` | the most tokens, in and out, one task may spend before it is stopped |
| `temperature` | the sampling temperature of its model |
| `mode` | `subagent` or `all` for a type the agent can start; a file with `primary` is not offered as a subagent |
| `disable` | `true` skips the file |

- A file can only narrow what a subagent may do. A tool the session does not
  have is not granted by naming it.
- Tool names are compared without case, `_` and `-`, so `WebFetch` names
  `web_fetch`. Files written for other coding tools that use the same format
  work unchanged.
- In a folder that is not trusted, a project file's `model` and `effort` are
  held back: the subagent runs on the session's model at your level, and the
  session says so. `/trust` puts them in force.

## How subagents run

| What | How |
|---|---|
| In the foreground | the agent waits for the report and goes on with it |
| In the background | the agent goes on with other work; the report arrives when the subagent is done |
| Several at once | the agent starts them in one step, and they work at the same time |
| In a worktree of its own | a subagent that changes files while other work goes on gets its own checkout and branch. Making it is asked for like a command |
| Continued | the agent sends a finished subagent a follow-up, and it goes on with its conversation intact |

- `/tasks` lists what runs in the background. `/tasks stop <id>` ends one
  background subagent, and `/tasks stop` ends them all.
- `/tasks tell <id> <message>` sends a background subagent a message.
- At most six subagents work in the background at once. A seventh is
  refused, and the agent waits for one to finish or stops one.
- `/swarm <goal>` has the agent split a goal into parts and work on them
  with several subagents at once.
- While subagents work, each has a row under the prompt, and Enter on a row
  shows its calls with what they wrote or changed. See
  [the interface](interface.md#subagents-at-work).
- A team of subagents that proved useful can be saved and used again with
  `/team`.

[Working with the agent](background.md) covers background work
and saved teams, and [the interface and sessions](worktrees.md#a-subagent-in-a-worktree-of-its-own)
covers a subagent's worktree.

## What a subagent costs

A subagent's tokens are counted in the session's cost. A type on a cheaper
model, or at a lower effort level, costs less for work that does not need the
main model: a search, a mechanical change, a first review.

## When a type does not show up

| What you see | What to check |
|---|---|
| The agent does not know the type | the file is in `.locus/agents/` or `~/.locus/agents/` and ends in `.md`, and the session was started after the file was saved |
| A problem is reported at the start of the session | the front matter: an unknown `mode`, or an `effort` that is not one of the five levels |
| The subagent runs on the session's model | the folder is not trusted, so the file's `model` is held back; `/trust` |
| A project's type named like a built-in one or one of yours is not the one that runs | the folder is not trusted, so the one you know stays; `/trust` |
| The agent never picks it | the description does not say when to use it; ask for the type by name |
