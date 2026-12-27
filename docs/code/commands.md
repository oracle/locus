---
table_filter: groups
description: "Every slash command of Locus Code, by what it is for: sessions, models, permissions, memory, subagents and review, and which ones work in a script."
---

# Slash commands

Type `/` in the prompt to open the list of commands. Keep typing to narrow
it, move with the arrow keys, and press Enter to run the one that is marked.
`/help` shows the commands and the keys.

## Commands by task

### Start in a project

| Command | What it does |
|---|---|
| `/init` | reads the codebase and writes an `AGENTS.md`: how to build and test it, how it is put together, its conventions |
| `/login [provider]` | sign in to a model provider: an API key, a URL and a key, or Oracle Cloud. `/login status` shows what is signed in |
| `/logout [name]` | remove a stored sign-in |
| `/mcp` | list the [MCP servers](mcp.md) and where each stands. `/mcp add` connects one, and `/mcp login <name>` signs in to one in the browser |
| `/trust` | trust this folder, which puts its own settings in force. Offered while they are held back |
| `/help` | commands and keys |

### Model and mode

| Command | What it does |
|---|---|
| `/model [id]` | choose the model from a list, or name it |
| `/effort [level]` | how hard the model thinks: `low`, `medium`, `high`, `xhigh`, `max`, or `default` to forget the choice. A list without a level |
| `/budget [amount \| <n> tokens \| +amount \| off]` | show or set [the most this session may spend](models.md#a-spending-limit): dollars, tokens, that much more than was spent so far, or no limit |
| `/suggest [provider:model \| off]` | choose the model that [suggests your next message](suggestions.md), a small model of your provider until you do, or turn the suggestions off. A list without a model, with what a suggestion costs |
| `/mode [id]` | choose the permission mode from a list, or name it: `default`, `accept-edits`, `plan`, `auto` |
| `/sandbox [on \| off]` | show what the sandbox lets the agent's commands do, or switch it for this session |

### The session

| Command | What it does |
|---|---|
| `/status` | model, mode, context, tokens, cost, tools, skills, and any problem found at the start |
| `/cost` | tokens and cost of this session |
| `/compact [what to keep]` | summarize the conversation so far to free context |
| `/clear`, `/new` | start a new session and clear the screen |
| `/resume [id]` | resume an earlier session: choose from a list, or name its id |
| `/rename <title>` | give this session a title |
| `/fork [title]` | save the conversation so far as a second session, to try another way from here |
| `/rewind [turn \| last]` | go back to before a turn: the conversation, and the files the agent changed |
| `/export [file]` | write the conversation to a Markdown file in the project folder. Without a name it is `locus-code-<date>-<time>-<title>.md`; a file that exists is not replaced. Tool output over 4,000 characters and changes over 200 lines are cut |
| `/copy` | copy the last answer to the clipboard |
| `/audit` | verify the session's audit log |
| `/exit`, `/quit` | quit |

### Memory and skills

| Command | What it does |
|---|---|
| `/remember <what to keep>` | keep a note for later sessions |
| `/memory` | show the notes kept between sessions, and where they are |
| `/memory save` | look through this conversation for what is worth keeping |
| `/memory tidy` | the agent goes through the notes: merges, corrects and deletes |
| `/skills` | list the skills of the session, where each comes from, and any skill folder that did not load |
| `/learn [subject]` | turn what was worked out in this conversation into a skill |
| `/<skill-name> [request]` | run a [skill](skills.md) by its name: the agent loads it first and applies it to the request |

### Bigger pieces of work

| Command | What it does |
|---|---|
| `/review` | review the changes on this branch and report the findings as a list |
| `/autofix-pr [number]` | fix the failing checks and the review comments of this branch's pull request |
| `/swarm <goal>` | split a goal into parts and work on them with several subagents at once |
| `/team [<name> <goal>]` | put a saved team of subagents to work; without a name, list the teams |
| `/team save <name> <what it is for>` | write a team from the conversation |
| `/workflow [<name> [arguments]]` | run a saved workflow; without a name, list them |
| `/workflow save <name> <what it does>` | write a workflow from the conversation |
| `/goal <condition>` | work until a check says the condition is met. `/goal` shows it, `/goal clear` drops it |
| `/loop [interval] <prompt>` | run a prompt again and again: every interval, or at the agent's own pace. `/loop` lists what is scheduled, `/loop stop <id>` ends one, `/loop stop` ends all |
| `/tasks` | what runs in the background: subagents and commands. `/tasks stop <id>` ends one background subagent, and `/tasks stop` ends every one. `/tasks tell <id> <message>` sends a background subagent a message. A background command is ended by the agent: ask it to stop the command |
| `/worktree` | where the session is working. `/worktree enter [name]` moves it into a git worktree of its own, `/worktree exit [keep \| remove \| discard]` moves it back |
| `/artifacts` | what this session produced: files to take away, the findings of a review, the sources of a piece of research |

## When a command is offered

Most commands are always in the list. The commands of the project and of
your `~/.locus`, and the skills of the session, are in it under their own
names. A few depend on where the session runs:

| Command | Offered when |
|---|---|
| `/worktree` | the folder is in a git repository |
| `/trust` | the folder's own settings are held back |
| `/goal` | goals are not turned off with `"goal": false` |
| `/loop` | the interface can start a turn for the agent, and `"wake"` is not turned off |

A scheduled prompt can run a command that is itself a prompt, as in
`/loop 1h /review`. A command of your own and a skill are prompts too.

The commands the engine answers itself are yours to run. `/loop` does not
start on one, and a scheduled prompt that names one is not run:
`/artifacts`, `/budget`, `/compact`, `/effort`, `/export`, `/fork`, `/goal`, `/login`,
`/logout`, `/loop`, `/mcp`, `/memory`, `/rename`, `/rewind`, `/sandbox`,
`/skills`, `/suggest`, `/tasks`, `/team`, `/trust`, `/workflow` and
`/worktree`.

The interface answers these itself, so they work only when typed in it:
`/audit`, `/clear`, `/new`, `/copy`, `/cost`, `/exit`, `/quit`, `/help`,
`/mode`, `/model`, `/resume` and `/status`. In a scheduled prompt or a run
with `-p` they are answered with `Unknown command`, unless a command file
has that name.

### In a script

With `-p`, a command that is a prompt (`/review`, a command of your own, a
skill) runs as it does in the interface. A command that only reports, such
as `/mcp list`, `/skills` or `/memory`, prints what it reported as the
answer:

```console
$ locus -p "/mcp list"
MCP servers
None is set. /mcp add adds one.
```

The `json` and `stream-json` formats carry the same text as `result`, and
`stream-json` also has each report as a `notice` event. A warning, such as
`Unknown command`, goes to standard error and is not part of the answer.

## Commands of your own

A Markdown file under `.locus/commands/` becomes a `/` command. See
[Commands of your own](custom-commands.md).
