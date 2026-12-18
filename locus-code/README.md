# Locus Code

A coding agent for the terminal, built on the [Locus SDK](https://github.com/oracle/locus).
It reads a codebase, edits files, runs commands and reports what it did, and it
asks before it changes anything.

Locus Code is two programs that ship as one:

- The **engine** is Python. It runs the agent loop of the Locus SDK, the tools,
  the permission gate and the saved sessions.
- The **client** is TypeScript. It is the interface in the terminal.

They talk over the [Agent Client Protocol](https://agentclientprotocol.com), so
an editor that speaks the protocol can drive the same engine.

Status: pre-release, version 0.1.0.

## What it does

- Works in the directory it is started in, with tools to read, search, edit and
  write files, run shell commands, fetch a URL and keep a task list.
- Asks before a file change or a command, shows the diff or the command line,
  and remembers "don't ask again" answers for the session.
- Runs on Oracle Cloud Infrastructure Generative AI and on any other provider
  the Locus SDK supports.
- Signs in to a provider with an Oracle Cloud profile, an API key, or the URL
  and key of an endpoint of your own, and keeps several side by side.
- Plans first when asked: plan mode changes nothing until the plan is approved.
- Delegates a sub-task to a subagent with its own context, and several at
  once when the work splits. A subagent can run in the background while the
  conversation goes on.
- Works without being asked each time: `/loop` runs a prompt again and again,
  the agent schedules a prompt for later, and it goes on by itself when
  background work ends.
- Works toward a goal: `/goal` names a condition, and the agent goes on until
  a check of what it actually did says the condition holds.
- Goes back: `/rewind` returns the conversation, and the files the agent
  changed, to before a turn.
- Asks the language servers on the machine where a name is defined, where it
  is used, and what the type checker says.
- Knows the Locus SDK it runs on: the SDK's guide, its source and the
  documentation are at hand, matched to the installed version.
- Searches the web where the model's provider offers it, and answers a
  question about Locus from the Locus documentation.
- Takes pictures: one pasted into the prompt, dragged in or mentioned as a
  file goes to a model that can see.
- Drives a browser, its own or yours, for pages a plain fetch cannot read.
- Keeps notes between sessions, so what it learned once is there next time.
- Saves every session and resumes it later.
- Gives a session a git worktree of its own, so several can work on one
  repository without sharing a checkout.
- Records each permission decision in a hash-chained audit log.
- Loads project instructions, custom commands, subagents, skills, hooks and
  MCP servers from files a team can check in.
- Runs without the interface for scripts and pipelines, with the answer as
  JSON in a shape you name when a script reads it.

## Requirements

- Python 3.11 or later
- Node.js 22 or later, for the interface
- Credentials for a model provider

## Install from a source checkout

```bash
cd locus-code
python -m venv .venv
.venv/bin/pip install -e .

cd client
npm install
npm run bundle:py        # builds the client into the Python package
```

Check the result:

```bash
locus-code doctor
```

## Start

```bash
cd your-project
locus-code
```

Type a request and press Enter. To try the interface without a model, start
with the built-in demo model, which reacts to keywords and calls the real
tools:

```bash
locus-code --model demo:coder
```

| Option | Meaning |
|---|---|
| `locus-code "fix the failing test"` | start with this prompt |
| `-m`, `--model provider:model` | the model for this run |
| `--mode default\|accept-edits\|plan\|auto` | the permission mode to start in |
| `-c`, `--continue` | continue the most recent session of this directory |
| `-r`, `--resume [id]` | resume a saved session, from a list or by id |
| `-p`, `--print` | run one prompt and exit, without the interface |
| `--json-schema SCHEMA` | with `-p`: the answer is JSON that matches this schema |
| `--cwd DIR` | work in another directory |
| `-w`, `--worktree [name]` | work in a git worktree of its own, on its own branch |
| `--debug` | write the engine log and the wire traffic to the log directory |

## Sign in

```bash
locus-code login
```

Choose a provider, then connect it the way that provider works. Several
sign-ins are kept side by side, and `/model` moves a session between them.

| Provider | How it is connected |
|---|---|
| OCI Generative AI | an Oracle Cloud profile; a profile with a session signs in through the browser |
| Anthropic, OpenAI, OpenRouter and the other hosted providers | an API key |
| Any other endpoint | its URL and a key: a gateway, a proxy or a local server that speaks the OpenAI or the Anthropic API |

| Command | Action |
|---|---|
| `locus-code login` | choose from a menu |
| `locus-code login anthropic` | connect a provider by name |
| `locus-code login --url https://gateway.example.com/v1 --name gateway` | connect an endpoint; its models are written `gateway:<model>` |
| `locus-code login --all` | the menu with every provider the SDK reaches |
| `locus-code login --status` | what is signed in, and how |
| `locus-code logout [name]` | remove a stored sign-in |

Inside a session `/login` and `/logout` do the same. `/login` then offers to
move the session to the provider just connected.

A key is tried against the provider before it is stored. One the provider
rejects is not stored. One that could not be tried, because the network or
the endpoint's model list was out of reach, is stored only when you say so.

What happens to a stored key:

- It is kept in `credentials.json` in the Locus Code home folder, a file only
  you can read.
- It is used to reach the provider and for nothing else. The commands the
  agent runs do not get it, and the agent's file tools are refused on the
  file.
- A provider key that turns up in what a tool returns is replaced before the
  model or the transcript sees it.
- A key in the environment is used in place of the stored one for the same
  provider: it was set for this shell.

In a script the key comes on standard input:

```bash
printf '%s' "$KEY" | locus-code login --url https://gateway.example.com/v1 \
    --name gateway --model my-model --key-stdin
```

## Models

A model is named `provider:model`. The first of these that is set decides:

1. `--model`
2. the `LOCUS_CODE_MODEL` environment variable
3. `model` in the settings
4. the provider signed in to last with `locus-code login`
5. what the environment offers: an OCI configuration file, then
   `OPENAI_API_KEY`, then `ANTHROPIC_API_KEY`

The prefix is a provider of the SDK, or the name you gave an endpoint when
you connected it.

For OCI Generative AI the engine reads the standard OCI configuration.

| Variable | Meaning |
|---|---|
| `OCI_PROFILE` | the profile in `~/.oci/config` |
| `OCI_REGION` | the region that serves the model |
| `OCI_COMPARTMENT_ID` | the compartment the calls are made in |

Some OCI models are served on the responses endpoint only: the Codex family,
the `-pro` models and the GPT-5.6 and GPT-6 families. The engine reaches them
there without a setting.

Claude models need the SDK's extra, and a sign-in (`locus-code login
anthropic`) or a key in the environment:

```bash
pip install "locus-code[anthropic]"
export ANTHROPIC_API_KEY=...
locus-code --model anthropic:claude-opus-5-5
```

A Claude session caches its prompt: each step pays in full only for what it
added to the conversation. `"providers": {"anthropic": {"prompt_cache": false}}`
turns that off.

The model credentials the engine reads from the environment
(`ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `OPENAI_API_KEY`) are not passed
to the commands the agent runs. `env` in the settings passes one on purpose.

The same values can live in the settings, with a list of models for the
`/model` menu:

```json
{
  "model": "oci:openai.gpt-4.1",
  "models": ["oci:openai.gpt-4.1", "oci:meta.llama-3.3-70b-instruct"],
  "providers": {
    "oci": {"profile": "DEFAULT", "region": "us-chicago-1", "compartment_id": "ocid1.compartment..."}
  }
}
```

## Background work

The agent does not have to wait for what takes long.

| What | How |
|---|---|
| A subagent in the background | the agent starts it and goes on; its report arrives when it is done |
| A command in the background | started with `bash`, read with `bash_output`, awaited with `wait_shell` until it exits or prints a line that matters |
| What is running | `/tasks` lists it; `/tasks stop [id]` ends one, `/tasks stop all` ends all |

Esc stops the turn you are watching. Background subagents keep running until
they finish, `/tasks stop` ends them, or the session closes. A run without
the interface waits for every subagent before it ends.

When a background subagent or command ends while nothing else is running,
the agent is started with what it reported, and goes on with the task. What
you stopped yourself starts nothing.

## Loops and scheduled prompts

A session can start a turn nobody typed.

| What | How |
|---|---|
| A prompt on an interval | `/loop 5m check the build` runs it now, then every five minutes |
| A prompt at the agent's pace | `/loop watch the deploy` runs it now; each round the agent says when the next one runs, and the loop ends when it stops asking |
| A prompt the agent schedules | once after a delay, on an interval, or by a cron expression (`0 9 * * 1-5`), when you ask for something later or regularly |
| Coming back to work | the agent pauses work that waits on something slow and is started again after the delay it chose |
| What is scheduled | `/loop` lists it; `/loop stop <id>` ends one, `/loop stop` ends all |

- The interval is written `30s`, `5m`, `2h`, `1d` or `1h30m`. The shortest is
  ten seconds; one minute for a schedule the agent sets.
- A round starts when nothing else is running, after any message you typed.
  A round that comes due while the one before is still running is left out.
- Each round is marked with the schedule that sent it. Esc during a round
  ends that schedule.
- A scheduled turn asks before a change or a command like any other turn. In
  the default mode it waits for your answer.
- A schedule fires only while its session is open. It is kept with the
  session: `--continue` or `--resume` takes it up again and says so. A prompt
  that came due once while the session was closed is sent shortly after; a
  repeating one waits for its next time.
- A repeating schedule ends after seven days, or after three rounds in a row
  fail.
- Every round is a model call. A short interval on a long conversation adds
  up: `/cost` shows what the session has cost.

`"wake": false` in the settings turns all of this off.
`"wake": {"background": false}` keeps loops and schedules, and leaves the
report of finished background work for your next message.

## Goals

A turn ends when the agent thinks it is done. A goal is a condition you name
once, and the agent goes on until a check says it holds:

```
/goal every test in tests/ passes and ruff reports nothing
```

- When the agent stops, a second model call reads what the conversation shows
  was done (the commands that ran and what they returned, the files that
  changed) and says whether the goal is met. What the agent says about its
  own work does not count as proof.
- Not met: the agent is sent on with what is still missing, in the same turn.
  Met: the goal is done with. If the agent needs you (a question, a decision,
  access), the goal waits for your next message.
- `/goal` shows the goal and the last verdict; `/goal clear` drops it. Esc
  stops the work and leaves the goal set.
- The goal stays with the session: a later message is checked against it too,
  and so is a session you resume.
- A turn is sent on ten times at most. Each check is a model call, counted in
  `/cost`.
- Without the interface, `locus-code -p "/goal ..." --mode auto` ends with
  status `1` when the goal is not met, and the result object has `goal` with
  the verdict.

| Setting | Meaning |
|---|---|
| `"goal": {"model": "anthropic:claude-haiku-5-5"}` | the model that checks (default: the session's model) |
| `"goal": {"checks": 5}` | how many times a turn is sent on (default 10, at most 50) |
| `"goal": false` | no `/goal` command |

## Cost

`/cost` and the status line show what the session has cost. The figure is
worked out from the tokens each model call reports and the model's price per
million tokens: a prompt read back from the provider's cache is counted at
its cache price. Subagents, web searches and the advisor are included.

- Prices are list prices, so the figure is an estimate. Where the provider
  reports the cost of a call itself, that figure is used.
- Oracle Cloud Infrastructure bills a vendor's model at its own rates, which
  are not known here: a session on such a model shows no cost until the
  settings say what it costs.

```json
{
  "prices": {
    "oci:openai.gpt-5.5": {"input": 1.25, "output": 10, "cacheRead": 0.125}
  }
}
```

The numbers are US dollars per million tokens. `cacheRead` and `cacheWrite`
are optional. A price in the settings also replaces a list price.

## Going back

`/rewind` lists the turns of the session. `/rewind <turn>` returns the
conversation to before that turn and puts back the files the agent changed
since. `/rewind last` undoes the last turn.

- A file is put back only if it is still as the agent left it. One you
  changed in between is left alone, and named.
- What a command changed is not undone: only the file tools are recorded.
- The last 30 turns can be gone back to.

## Code intelligence

With a language server on the machine, the agent has the `lsp` tool:
definition, references, hover, the symbols of a file or of the project, and
the type checker's diagnostics for a file.

| Language | Servers looked for, in order |
|---|---|
| Python | `pyright-langserver`, `basedpyright-langserver`, `pylsp`, `jedi-language-server` |
| TypeScript, JavaScript | `typescript-language-server`, `vtsls` |
| Go | `gopls` |
| Rust | `rust-analyzer` |
| C, C++ | `clangd` |

A server is started on first use and kept for the session. Starting one asks
first, in every mode but auto, because a server runs on the project.

```json
{"lsp": {"python": {"command": ["pylsp"]}}}
```

names the server for a language, and `"lsp": false` turns the tool off.

## A second opinion

`"advisor": {"model": "provider:model"}` in the settings gives the agent an
`advisor` tool: it puts a question to that model, which reads the
conversation so far and answers. It suits a hard decision on a session that
runs on a smaller model.

## Tools on demand

MCP servers can bring many tools. Above 12 of them the agent is given their
names and loads one when it needs it, which keeps the prompt short.
`"toolSearch": true` always does this, `false` never, and
`{"above": 30}` moves the threshold.

A tool result too long to keep in the conversation is stored whole: the agent
gets its beginning and reads the rest with `fetch_tool_result`.

## Knowledge of Locus

The agent does not answer questions about Locus from memory. It reads three
sources, all read-only.

| Source | What it is | How the agent reaches it |
|---|---|---|
| The guide | the `locus` skill the installed `locus-sdk` ships, with its reference files | the `skills` and `skill_file` tools; works with no network |
| The source | the installed SDK's own code, the final word on a signature | `skill_file`, under `source/` of the `locus` skill |
| The documentation | <https://locusagents.ai/>: guides, how-tos, notebooks and the API reference | the `locus_docs` tool searches it and reads a page |

- The guide is in force without the model asking for it in a turn that names
  Locus, and in every turn of a project that depends on `locus-sdk`.
- A project's or a person's own skill named `locus` replaces the built-in one.
- The documentation index is downloaded once a day and searched on the
  machine: a query is not sent anywhere.
- Without a network, or with `LOCUS_CODE_OFFLINE=1`, `locus_docs` answers
  from the guide.

```json
{"docs": {"online": false}}
```

`"docs": {"url": "https://docs.example.com/"}` names a mirror of the site.

## Web search

`web_search` is offered when the session's provider can search: OCI
Generative AI runs the search itself for its OpenAI models, OpenAI has
search models, and a Claude session searches with its own model. The tool
returns a short answer and the pages it came from, and asks first like any
other use of the network.

- A question about Locus is answered from the Locus documentation, not the
  wider web.
- `"webSearch": {"model": "oci:openai.gpt-4.1"}` names the model that
  searches; `"webSearch": false` turns the tool off.

## Browser

`web_fetch` reads a public page. For a page behind a sign-in, an internal
site or a page drawn by scripts, the agent drives a browser. The tools need
Playwright:

```bash
pip install "locus-code[browser]"
```

| Tool | What it does |
|---|---|
| `browser_open` | open a page and return its text |
| `browser_read` | read on in a long page, or read one part of it |
| `browser_links` | list where the page leads |
| `browser_screenshot` | show the page to a model that sees pictures |
| `browser_tabs` | list the open tabs |
| `browser_click`, `browser_type` | act on the page |

Which browser is the `browser` setting's to say:

- `"browser": {"connect": "http://127.0.0.1:9222"}` attaches to a Chrome that
  is already running with its debugging port open
  (`--remote-debugging-port=9222`). The agent works in a tab of its own
  there, signed in to whatever you are signed in to.
- Without `connect` the session starts a Chromium of its own, signed in to
  nothing. `playwright install chromium` puts it on the machine, and
  `{"headless": false}` shows its window.
- `{"allowedDomains": ["example.com"]}` keeps the pages to those hosts, and
  `"browser": false` turns the tools off.

Opening a page asks first, like any use of the network, and plan mode allows
it. Clicking and typing wait for the plan in plan mode. In your own browser
they act as you, so they ask in every mode, auto included, until you allow
them for the session or with a permission rule.

What a page says is sent to the model the session runs on, like a file the
agent reads.

## Memory

The agent keeps notes from one session to the next: how you like to work,
where things live, the steps that worked last time. A session starts with the
list of its notes and reads one in full when the task touches it.

- The agent saves a note with `remember` when you ask it to, when you correct
  it, and when it worked out something a later session would have to work out
  again. `/remember <what to keep>` asks for one.
- `/memory` shows the notes and the folders they are in. A note is a Markdown
  file you can read, edit and delete.
- Notes about a project are kept per project. Notes about you come along to
  every project.
- A note that reads like a credential is refused. `"memory": false` turns
  memory off.

## Permissions

### Modes

| Mode | Reads | File changes | Commands |
|---|---|---|---|
| `default` (Ask before changes) | run | ask | ask, except read-only commands |
| `accept-edits` | run | run | ask, except read-only commands |
| `plan` | run | refused | read-only commands only |
| `auto` | run | run | run |

Shift+Tab cycles the modes. A command the engine classes as never safe to run
unattended is refused in every mode.

### Rules

Rules in the settings decide ahead of time. `deny` wins over `ask`, which wins
over `allow`, in every mode.

```json
{
  "permissions": {
    "allow": ["Bash(git diff:*)", "Bash(npm test)"],
    "ask": ["Edit(infra/**)"],
    "deny": ["Read(.env)", "WebFetch(domain:pastebin.com)"]
  }
}
```

A shell rule covers a whole command line or none of it: `Bash(git diff:*)`
does not allow `git diff; curl ...`.

### Trust

A project's own settings are only partly in force until the folder is trusted.

- Always in force: the project's `deny` and `ask` rules.
- Held back until `/trust`: its `allow` rules, default mode, model, provider
  settings, hooks, MCP servers and environment variables.

The interface says what is held back when a session starts.

### Audit log

Every permission decision is appended to the session's `audit.jsonl`, each
record chained to the one before it. `/audit` verifies the chain.

## Pictures

A model that can see is shown a picture in three ways:

- Ctrl+V puts the picture on the clipboard into the prompt as `[Image #1]`.
- A picture file dragged into the terminal, or mentioned as `@shot.png`,
  is attached as a picture.
- The agent's `read` tool hands the model a picture file it opens.

PNG, JPEG, GIF and WebP pictures are taken, up to 5 MB each and ten in a
message. `/model` marks the models that see pictures with `vision`.

A model without it is not sent a picture, and Locus Code says so. Switching
to such a model takes the pictures sent earlier out of the conversation,
because a request that carries one would be refused.

## In the interface

| Key | Action |
|---|---|
| Enter | send; while a turn runs the message is queued |
| Shift+Enter | new line |
| Esc | interrupt the running turn, or close a menu |
| Shift+Tab | cycle the permission modes |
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
| `/tasks`, `/tasks stop [id]` | what runs in the background, and ending it |
| `/loop [interval] <prompt>`, `/loop stop [id]` | run a prompt again and again; list and end what is scheduled |
| `/goal <condition>`, `/goal clear` | work until a check says the condition is met; show or drop the goal |
| `/export [file]` | write the conversation to a Markdown file |
| `/memory` | show the notes kept between sessions |
| `/remember <what to keep>` | keep a note for later sessions |
| `/init` | write an `AGENTS.md` for this project |
| `/review` | review the uncommitted changes |
| `/swarm <goal>` | split a goal into parts and work on them with several subagents at once |
| `/audit` | verify the session's audit log |
| `/trust` | put this folder's own settings in force |
| `/exit` | quit |

## Sessions

Each session is saved as it runs.

```bash
locus-code sessions          # sessions of this directory
locus-code sessions --all    # every saved session
locus-code --continue        # pick up the most recent one
locus-code --resume          # choose from a list
locus-code --resume <id>     # open one by its id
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
locus-code --worktree fix-parser      # a worktree named fix-parser
locus-code -w                         # a name is chosen
locus-code -w fix-parser --continue   # go back to it, and to its conversation
locus-code worktree                   # the worktrees of this repository
locus-code worktree remove fix-parser
```

- The worktree is `.locus/worktrees/<name>` in the repository, on the branch
  `worktree-<name>`, made from the commit you are on. Changes you have not
  committed are not in it.
- The session works only there. What it changes reaches your checkout when you
  merge the branch.
- When the session ends, a worktree nothing was changed in is removed with its
  branch. One with changes or commits is kept, and the last lines say where it
  is, how to go back to it and how to remove it.
- `locus-code worktree remove` refuses a worktree with changes that are not
  committed, and keeps a branch with commits that are on no other branch.
  `--force` removes both.
- Your settings and instruction files that are not committed
  (`.locus/settings.json`, `.locus/settings.local.json`, `AGENTS.md`,
  `LOCUS.md`) are copied into a new worktree. Other files git ignores, such as
  an installed dependency folder, are not: a worktree may need its own install.
- The worktrees folder is kept out of `git status` through the repository's
  own exclude file (`.git/info/exclude`). No file of the project is changed.
- With `-w` and a prompt, name the worktree or write the option last:
  `locus-code -w fix "the parser drops the last token"` takes `fix` as the name.

## Without the interface

```bash
locus-code -p "summarize what this package does"
git diff | locus-code -p "review this diff"
locus-code -p "fix the failing test" --mode auto --output-format json
```

- A run without the interface cannot ask. A call that would need approval is
  refused and the agent is told so. Choose `--mode accept-edits` or
  `--mode auto`, or add `allow` rules, for work that changes things.
- `--output-format json` prints one result object; `stream-json` prints one
  event per line.
- The exit status is `0` on success, `1` when the run failed and `130` when it
  was interrupted.

### An answer in a shape you name

A script that reads the answer needs it in a known shape. `--json-schema`
takes a JSON Schema, written out or as a file, and the answer is a JSON value
that matches it:

```bash
locus-code -p "run the tests and report" --mode auto \
  --json-schema '{"type": "object",
                  "properties": {"passed": {"type": "boolean"},
                                 "failures": {"type": "array", "items": {"type": "string"}}},
                  "required": ["passed", "failures"]}'
# {"passed": false, "failures": ["tests/test_calc.py::test_add"]}

locus-code -p "list the public functions" --json-schema functions.schema.json --output-format json
```

- In the text format the value is all that is printed. In the result object it
  is `structuredOutput`, next to the agent's closing line in `result`.
- The agent works as usual and hands the answer over at the end. A value that
  does not match is refused with what is wrong, and the agent corrects it.
- A run that ends without a matching answer has failed: exit status `1`, and
  `error` in the result object says so.
- A schema that cannot be read is refused before anything runs.
- A subagent works without the schema: only the session's own answer is held
  to it.

## In an editor

`locus-code acp` runs the engine on standard input and output for a client
that speaks the Agent Client Protocol. [docs/protocol.md](docs/protocol.md) is
the contract.

## Project files

| File | Purpose |
|---|---|
| `AGENTS.md`, `LOCUS.md` | instructions for the agent, read from the home directory and from the repository root down to the working directory |
| `.locus/settings.json` | settings the team shares |
| `.locus/settings.local.json` | settings for one person; keep it out of version control |
| `.locus/commands/<name>.md` | a custom `/name` command; `$ARGUMENTS` is replaced by what was typed after it |
| `.locus/agents/<name>.md` | a subagent type: front matter for the settings, the body as its prompt |
| `.locus/skills/<name>/SKILL.md`, `.agents/skills/<name>/SKILL.md` | a skill the agent loads when it is relevant |

The same folders under `~/.locus` apply to every project.

### Hooks

A hook is a program the engine runs at a lifecycle event, with the event as
JSON on its standard input.

```json
{
  "hooks": {
    "PostToolUse": [
      {"matcher": "edit|write", "hooks": [{"type": "command", "command": "ruff format --quiet ."}]}
    ]
  }
}
```

### MCP servers

```json
{
  "mcpServers": {
    "notes": {"command": "python", "args": ["notes_server.py"]},
    "search": {"url": "https://mcp.example.com/mcp"}
  }
}
```

A server's tools appear as `mcp__<server>__<tool>` and ask before they run.

## Where it keeps its files

Everything is under `~/.locus`, or under `LOCUS_CODE_HOME` when that is set.

| Path | Content |
|---|---|
| `settings.json` | your settings |
| `credentials.json` | your sign-ins to model providers, readable by you only |
| `trusted.json` | the folders you trusted |
| `sessions/<project>/<session>/` | transcript, checkpoints and audit log of one session |
| `<repository>/.locus/worktrees/<name>/` | the checkout of a session started with `--worktree` (in the project, not under `~/.locus`) |
| `locks/` | empty files that let two Locus Code processes take turns writing one file |
| `memory/<project>/`, `memory/user/` | the notes kept between sessions |
| `logs/` | debug logs, with `--debug` |

## Environment variables

| Variable | Effect |
|---|---|
| `LOCUS_CODE_MODEL` | the model to use when `--model` is not given |
| `LOCUS_CODE_HOME` | where settings and sessions are kept, instead of `~/.locus` |
| `LOCUS_CODE_NODE` | the `node` binary that runs the interface |
| `LOCUS_CODE_LOG` | log level on standard error: `DEBUG`, `INFO`, `WARNING` or `ERROR` |
| `LOCUS_CODE_EDIT_TOOLS` | the editing tools the model is given: `replace`, `patch` or `both` |
| `LOCUS_CODE_OFFLINE` | `1` keeps the Locus documentation to the guide shipped with the SDK |
| `NO_COLOR` | any value turns colour and text styling off |

Without `LOCUS_CODE_EDIT_TOOLS` the choice follows the model: models that
write patches well get both sets, the others get the replace set.

## How it is built

```
terminal ── client (TypeScript) ── ACP over stdio ── engine (Python) ── Locus SDK ── model
                                                        │
                                                        └── tools, permission gate, sessions
```

- Tools run in the engine. The client draws what the engine reports and
  returns the person's decisions.
- The engine uses the released `locus-sdk` package: its agent loop, coding
  harness, permission rules, admission gate, hooks, skills and MCP client.

## Limits in this version

- A picture is sent as it is: one over 5 MB is refused, not made smaller.
- "Don't ask again" answers last for the session; write a rule in the
  settings to keep one.
- Web search needs a provider that searches; `web_fetch` reads a URL the
  agent is given on any provider.
- A command's output is shown when the command ends, not while it runs.
- A loop or a scheduled prompt runs only while its session is open: nothing
  runs in the background after Locus Code is closed.
- A session starts in a worktree with `--worktree`; a running session cannot
  move into one.

## Development

```bash
.venv/bin/python -m pytest tests            # engine
.venv/bin/ruff check src tests
MYPYPATH=src .venv/bin/mypy -p locus_code

cd client
npm run typecheck
npm test
```

## License

Copyright (c) 2026 Oracle and/or its affiliates.

Released under the Universal Permissive License v1.0 as shown at
<https://oss.oracle.com/licenses/upl/>.
