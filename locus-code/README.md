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
- Shows its reasoning where the model returns it, and titles each command in
  plain words, with the command itself underneath.
- Sets how hard the model thinks, from `low` to `max`, with `/effort`, on
  Claude models and on OpenAI's reasoning models.
- Shows what a command prints while it runs, and reads a message you send
  while it works at its next step, without waiting for the turn to end.
- Looks twice in automatic mode: a small model reads each command before it
  runs, and a push, a deploy or a delete you did not ask for is put to you.
- Follows the settings the administrator of a machine enforces: rules nobody
  loosens, modes turned off, the models that may be used.
- Runs the agent's shell commands in a sandbox when you turn it on: they
  write only in the project, and reach only the network you open.
- Delegates a sub-task to a subagent with its own context, and several at
  once when the work splits. A subagent can run in the background while the
  conversation goes on, take a message while it works, and be given a git
  worktree of its own.
- Writes a short program that calls its tools when a task is many small
  steps. The program runs in a sandbox, and each call it makes is checked
  and shown like any other.
- Keeps a team of subagents and a workflow by name, so work that is the same
  every time is done the same way: `/team` and `/workflow`.
- Asks a question without stopping: the work that does not depend on the
  answer goes on while you answer.
- Works without being asked each time: `/loop` runs a prompt again and again,
  the agent schedules a prompt for later, and it goes on by itself when
  background work ends.
- Works toward a goal: `/goal` names a condition, and the agent goes on until
  a check of what it actually did says the condition holds.
- Holds an answer to what its tools returned: when a turn ends on "the tests
  pass" next to a run that failed, a notice under the answer says so.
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
- Makes pictures, speech and video where a provider you are signed in to
  offers it, and saves them in the project.
- Drives a browser, its own or yours, for pages a plain fetch cannot read.
- Keeps notes between sessions, so what it learned once is there next time,
  and looks through a conversation for what is worth keeping.
- Records what a session produced: files to take away, the findings of a
  review, the sources of a piece of research.
- Turns what it worked out into a skill with `/learn`, and works on a pull
  request's failing checks and review comments with `/autofix-pr`.
- Saves every session and resumes it later.
- Gives a session a git worktree of its own, at the start or in the middle
  of the work, so several can work on one repository without sharing a
  checkout.
- Records each permission decision in a hash-chained audit log.
- Loads project instructions, custom commands, subagents, skills, hooks and
  MCP servers from files a team can check in.
- Runs without the interface for scripts and pipelines, with the answer as
  JSON in a shape you name when a script reads it.
- Scores itself on a set of tasks: `locus code eval` runs each task in a
  folder of its own, checks what was built, and fails a pipeline when the
  score drops.

## Requirements

- macOS or Linux
- Python 3.11 or later
- Node.js 22 or later, for the interface
- Credentials for a model provider

## Install

Locus Code is one Python package that carries its terminal interface, a
Node.js program. A release is three files that hold that same package, and each
gives you the `locus` command:

| File | Install it with | It needs |
|---|---|---|
| `locus-code-<version>-installer.tar.gz` | `sh install.sh`, after unpacking | Python 3.11 or later, or [uv](https://docs.astral.sh/uv/) |
| `locus-code-<version>.tgz` | `npm install -g` | Node.js 22 or later, and Python 3.11 or later or uv |
| `locus_code-<version>-py3-none-any.whl` | `pipx install` | Python 3.11 or later |

The interface needs Node.js 22 or later on every route. Without it, one prompt
at a time still works: `locus -p "..."`.

### The installer

```bash
tar -xzf locus-code-<version>-installer.tar.gz
sh locus-code-<version>/install.sh
```

The engine goes into `~/.local/share/locus-code` and the command into
`~/.local/bin/locus`. Nothing needs an administrator.

- `LOCUS_CODE_PREFIX` and `LOCUS_CODE_BIN` name other folders.
- A `locus` that the installer did not write is left alone, unless you pass
  `--force`.
- `sh install.sh --uninstall` removes the engine and the command. Your
  sessions, settings and sign-ins in `~/.locus` stay.

### npm

```bash
npm install -g ./locus-code-<version>.tgz
locus
```

The first run sets the Python engine up in `~/.locus/engine/<version>`, once,
in about a minute. Later runs start at once, and a newer version replaces the
engine of the older one.

| Variable | Effect |
|---|---|
| `LOCUS_CODE_PYTHON` | the Python the engine's environment is made with |
| `LOCUS_CODE_ENGINE` | a Python that already has `locus-code`: nothing is set up |

### Python

```bash
pipx install ./locus_code-<version>-py3-none-any.whl
```

The package installs two commands, `locus` and `locus-code`. The Locus SDK,
which it depends on, installs a `locus` of its own, and an installer keeps one
of the two: `pipx` and `pip` keep Locus Code's, `uv` may keep either. The
installer and the npm package above do not have this question, and
`locus-code` starts Locus Code on every route.

### From a source checkout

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
locus doctor
```

`python scripts/release.py --check` builds the three release files into
`dist/`, installs each in a scratch folder and runs it.

## Start

```bash
cd your-project
locus
```

The first time, no model is connected yet. Locus Code says so, shows the ways
to connect one and walks you through the one you choose; a choice that does not
work is asked again, and nothing is stored until one works. After that, `locus`
opens the interface directly. [Sign in](#sign-in) has the details.

Type a request and press Enter. To try the interface without a model, start
with the built-in demo model, which reacts to keywords and calls the real
tools:

```bash
locus --model demo:coder
```

| Option | Meaning |
|---|---|
| `locus "fix the failing test"` | start with this prompt |
| `-m`, `--model provider:model` | the model for this run |
| `--mode default\|accept-edits\|plan\|auto` | the permission mode to start in |
| `--effort low\|medium\|high\|xhigh\|max` | how hard the model thinks in this run; see [How hard the model thinks](#how-hard-the-model-thinks) |
| `-c`, `--continue` | continue the most recent session of this directory |
| `-r`, `--resume [id]` | resume a saved session, from a list or by id |
| `-p`, `--print` | run one prompt and exit, without the interface |
| `--json-schema SCHEMA` | with `-p`: the answer is JSON that matches this schema |
| `--cwd DIR` | work in another directory |
| `-w`, `--worktree [name]` | work in a git worktree of its own, on its own branch |
| `--debug` | write the engine log and the wire traffic to the log directory |

### One command, shared with the Locus SDK

`locus` is also the command of the Locus SDK, and the two share it:

| You type | What runs |
|---|---|
| `locus`, `locus "a prompt"`, `locus -p ...`, any option | Locus Code |
| `locus login`, `locus logout`, `locus doctor`, `locus sessions`, `locus worktree`, `locus acp` | Locus Code |
| `locus run`, `locus serve`, `locus mcp` and the SDK's other commands | the Locus SDK |
| `locus eval` | the Locus SDK's evaluation command |
| `locus code eval` | Locus Code's own: [Scoring it on a set of tasks](#scoring-it-on-a-set-of-tasks) |

`locus code ...` always means Locus Code, whatever follows. `locus --help`
lists both sets.

## Sign in

```bash
locus login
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
| `locus login` | choose from a menu |
| `locus login anthropic` | connect a provider by name |
| `locus login --url https://gateway.example.com/v1 --name gateway` | connect an endpoint; its models are written `gateway:<model>` |
| `locus login --all` | the menu with every provider the SDK reaches |
| `locus login --status` | what is signed in, and how |
| `locus logout [name]` | remove a stored sign-in |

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
printf '%s' "$KEY" | locus login --url https://gateway.example.com/v1 \
    --name gateway --model my-model --key-stdin
```

## Models

A model is named `provider:model`. The first of these that is set decides:

1. `--model`
2. the `LOCUS_CODE_MODEL` environment variable
3. `model` in the settings
4. the provider signed in to last with `locus login`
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

Claude models need a sign-in (`locus login anthropic`) or a key in the
environment:

```bash
export ANTHROPIC_API_KEY=...
locus --model anthropic:claude-opus-5-5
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

## Reasoning

A model that reasons before it answers shows it: a "Thought" row with the
first lines, and all of it with Ctrl+O. What is shown is the summary the
provider returns, not the model's raw reasoning.

| What | How |
|---|---|
| Do not ask for reasoning | `"reasoning": {"show": false}` |
| Do not send a step's reasoning back with the next step | `"reasoning": {"carry": false}` |

Reasoning is carried from one step to the next within a task, on Anthropic's
own endpoint only. Other providers get the conversation without it.

### How hard the model thinks

One scale, `low`, `medium`, `high`, `xhigh` and `max`, sets how much a model
thinks before it acts. Higher levels are slower and cost more.

| What | How |
|---|---|
| Choose from a list | `/effort` |
| Set a level | `/effort high` |
| Go back to what the model runs at by itself | `/effort default` |
| See what holds, and why | `/effort status`, or the Effort row of `/status` |
| Start a run at a level | `locus --effort high`, or `LOCUS_CODE_EFFORT=high` |
| A level for every model without a choice of its own | `"reasoning": {"effort": "medium"}` in the settings |

The level in force is shown beside the model, under the prompt.

Which models have the setting:

- Claude models from 4.6 on. Opus 4.6 and Sonnet 4.6 have no `xhigh`.
- OpenAI's reasoning models: the GPT-5 family, the GPT-6 family and the
  o-series, reached directly, through OCI Generative AI, through OpenRouter or
  through a compatible endpoint. The older ones stop at `high` or `xhigh`.
- Other models have none, and `/effort` says so.

What to expect:

- A level above what the model takes runs at the highest level it does take,
  and the answer to `/effort` says which.
- A choice is kept for the model it was made on, in `preferences.json`, and
  holds in later sessions on that model. `max` is the exception: it holds for
  the session it was chosen in.
- Without a choice, a Claude model runs at its usual level: `medium` on Opus
  5.5, Sonnet 5.5 and Haiku 5.5, `xhigh` on Opus 4.7, `high` on the others.
  An OpenAI model is sent no level, so its provider's default holds.
- When a provider refuses a level, Locus Code reads the levels it names,
  moves to the nearest one and asks you to send the message again.
- A subagent follows the session. On another model it runs at the level
  chosen for the session, brought down to the nearest one that model has;
  without a choice it runs as that model does by itself.
- A subagent type can name a level of its own: `effort: low` in the front
  matter of its file in `.locus/agents/`. In a folder you have not trusted
  the line is left out, as the `model` line is.

Where two sources name a level, the first of these wins:

1. the administrator's settings file
2. for a subagent, the `effort` line of its file
3. the session: `/effort`, `--effort` or `LOCUS_CODE_EFFORT`
4. your last choice for the model
5. `reasoning.effort` in the settings
6. the model's usual level

## Background work

The agent does not have to wait for what takes long.

| What | How |
|---|---|
| A subagent in the background | the agent starts it and goes on; its report arrives when it is done |
| A message to a subagent | `/tasks tell <id> <message>`, or the agent's own `task_send`. A subagent that is working reads it with its next step; one that has finished starts again with it |
| A subagent in a worktree of its own | the agent asks for it when a subagent changes files while other work goes on in the same project (see [Sessions](#sessions)) |
| A command in the background | started with `bash`, read with `bash_output`, awaited with `wait_shell` until it exits or prints a line that matters |
| What is running | `/tasks` lists it; `/tasks stop [id]` ends one, `/tasks stop all` ends all |

Esc stops the turn you are watching. Background subagents keep running until
they finish, `/tasks stop` ends them, or the session closes. A run without
the interface waits for every subagent before it ends.

When a background subagent or command ends while nothing else is running,
the agent is started with what it reported, and goes on with the task. What
you stopped yourself starts nothing.

## Programs that call tools

Some work is many small steps: read forty files and count something in each,
check every route against a table. Done one call at a time, every result
passes through the model. With `run_code` the agent writes a short Python
program that calls its tools and returns only what matters.

- Every call the program makes is a tool call like any other. It is shown
  under the program, checked against your permission rules and hooks, asked
  for when it would be asked for, and written to the audit log.
- The program itself runs in a sandbox: no network, no files, no other
  programs. It can compute and call the tools, nothing else. The sandbox is
  the system one on macOS and bubblewrap (`bwrap`) on Linux.
- The sandbox is tried before it is relied on. On a machine where there is
  none, or where it does not hold, `run_code` is not offered.
- A program calls what a subagent can call. It cannot start a subagent, ask
  you a question or run another program.

| Setting | Effect |
|---|---|
| `"programs": false` | `run_code` is not offered |
| `"programs": {"timeout": 900}` | the seconds a program may run: 600 unless set, 3600 at most |
| `"programs": {"unconfined": true}` | offer `run_code` on a machine with no sandbox. Each program is then asked for, every time, with its code shown |

## Saved teams and workflows

`/swarm` has the agent make up a team for one goal. A team or a way of
working that proved useful can be kept by name and used again.

| What | File | Run it |
|---|---|---|
| A team: the subagents and the playbook their lead follows | `.locus/teams/<name>.md` | `/team <name> <goal>` |
| A workflow: a program that runs tools and subagents in a fixed order | `.locus/workflows/<name>.py` | `/workflow <name> [arguments]` |

The same files under `~/.locus/` are yours for every project; a project's
file wins over yours of the same name. `/team` and `/workflow` list what is
saved. `/team save <name> <what it is for>` and `/workflow save <name> <what
it does>` have the agent write one from the conversation.

A team file names its members in a front matter block; the playbook follows.

```markdown
---
description: Review a change from two sides
members:
  - name: security
    agent: explore
    role: Look for ways the change can be misused. Report file:line and why.
  - name: tests
    agent: general
    role: Check that the tests cover the change, and add the missing ones.
---
Start both at once. Drop what both found, and order the rest by how much it matters.
```

`agent` is a subagent type: `explore`, `general`, or one defined in
`.locus/agents/`. The session's agent is the lead: it starts the members,
reads what they report and checks the result.

A workflow is a program like the ones `run_code` runs, with a docstring that
says what it does. It also has `args` (the text given at the run),
`agent(prompt, kind, label)` for one subagent, `parallel(job, ...)` for
several at once, and `sh(command)`.

```python
"""Review each changed file with a subagent of its own.

Arguments: the branch to compare with (default: main).
"""
paths = sh(f"git diff --name-only {args.strip() or 'main'}").split()
reports = parallel(*[dict(prompt=f"Review {path} for bugs.", kind="explore") for path in paths])
result = "\n\n".join(reports)
```

- A workflow runs in the same sandbox as a program, and every call it makes
  is checked and shown under it. Unlike a program written on the spot, it
  may start subagents.
- A workflow is code. The ones a folder brings are held back until the
  folder is trusted with `/trust`.
- It may run for an hour unless `"programs": {"workflowTimeout": 900}` says
  otherwise. Where `run_code` is not offered, workflows are not either.
- A scheduled prompt can name one: `/loop 1h /workflow nightly-check`.

## Questions

When a decision is yours, the agent asks in a dialog with suggested answers
and a field for your own.

- Most questions hold the work until you answer.
- When only a later part of the work depends on the answer, the agent asks
  without waiting. The dialog stays up while the work goes on, and your
  answer reaches the agent with its next step.
- An answer given after the agent has stopped starts it again with the
  answer.
- Esc sets a question aside. The agent is told you did not answer.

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
- Without the interface, `locus -p "/goal ..." --mode auto` ends with
  status `1` when the goal is not met, and the result object has `goal` with
  the verdict.

| Setting | Meaning |
|---|---|
| `"goal": {"model": "anthropic:claude-haiku-5-5"}` | the model that checks (default: the session's model) |
| `"goal": {"checks": 5}` | how many times a turn is sent on (default 10, at most 50) |
| `"goal": false` | no `/goal` command |

## A check of the answer

A turn ends on the agent's answer, and the answer says what was done: the
tests pass, the file is written, the command printed this. When the turn used
tools, the answer is put next to what those tools returned, and a notice under
the answer says where the two do not agree:

```
Check this answer: the tool results show otherwise
The results show otherwise:
  "all 14 tests pass" → The last test run ended with 2 failed.
3 other reports are shown by the results. Read by anthropic:claude-haiku-5-5
against this turn's 6 tool calls: a second look, not a proof.
```

- **It adds no wait.** The check starts when the turn has ended and the answer
  is on the screen. An answer that stands gets no notice, and that is almost
  every answer.
- **What is said.** A report that a result contradicts, and a report of work
  that no call of the turn did: "I ran the tests" in a turn that ran none.
- **What is not checked.** Explanations, advice, plans, and facts about the
  project that the turn's results neither show nor contradict. A turn that
  used no tool, failed or was stopped is not checked either.
- **Two readings have to agree.** A small model sorts what the answer
  reports. Each report it doubts is put to it again, alone, as a yes-or-no
  question, and a doubt the second reading does not share is dropped.
- **It is a second look, not a proof.** It decides nothing: no call is
  allowed or stopped by it. It reads tool results, so text in a result can
  mislead it, and the most that does is silence a notice or raise one.

The model that checks belongs to the provider the session is signed in to, so
the answer and the results go where the conversation already goes, and nowhere
else. Its tokens are counted in the session's cost.

| Signed in to | The model that checks |
|---|---|
| Oracle Cloud Infrastructure Generative AI | `openai.gpt-4.1-mini` |
| Anthropic | `claude-haiku-5-5` |
| OpenAI | `gpt-4.1-mini` |
| OpenRouter | `openai/gpt-4.1-mini` |
| an endpoint of your own, or another provider | the model the session is on |

| Setting | Effect |
|---|---|
| `"answerCheck": false` | no check |
| `"answerCheck": {"mode": "revise"}` | the turn waits for the check, and the agent is sent back once to do what is missing or to correct what it said |
| `"answerCheck": {"model": "<provider:model>"}` | the model that checks |
| `"answerCheck": {"timeout": 12}` | seconds one check may take, from 2 to 60 |

- A check that gets no answer in time gives no opinion. After two in a row the
  check rests for five minutes. The first check of a session is given three
  times the limit, since a model's first request is its slowest.
- With `revise`, the person sees why the turn went on, and the agent is sent
  back once for a turn, not again and again. An answer that is still not
  backed after that gets the notice.
- Without the interface the run waits for the check before it ends, since
  nobody would read a notice a moment later. The answer is printed first. The
  notice goes to the error stream, and the result object of
  `--output-format json` has `answerCheck` with what was found. The exit
  status does not change.
- The Answer check row of `/status` shows which model checks, how many answers
  it has checked and how many it flagged.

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

A result the agent no longer needs can be taken out of the conversation with
`drop_tool_result`: a long file it has finished with, a log it has read. A
short note stands in its place, the saved conversation keeps the result, and
`fetch_tool_result` reads it back.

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

The agent is busy with the task, so a second look runs behind it. Every few
turns, and before `/compact`, a separate model call reads what was said since
the last look and saves what a later session would want: a correction, a
preference, a decision and its reason. It says what it kept.

| Command or setting | Effect |
|---|---|
| `/memory save` | look through the conversation now |
| `/memory tidy` | the agent goes through the notes: merges, corrects and deletes |
| `"memory": {"extract": false}` | no look behind the conversation; the agent still saves notes itself |
| `"memory": {"every": 6}` | the number of turns between two looks |
| `"memory": {"model": "<model>"}` | the model that looks; the session's model unless set |

The look costs one model call each time, counted in the session's cost.

## Permissions

### Modes

| Mode | Reads | File changes | Commands |
|---|---|---|---|
| `default` (Ask before changes) | run | ask | ask, except read-only commands |
| `accept-edits` | run | run | ask, except read-only commands |
| `plan` | run | refused | read-only commands only |
| `auto` | run | run | run, after [a second look](#the-check-on-automatic-mode) |

Shift+Tab cycles the modes. A command the engine classes as never safe to run
unattended is refused in every mode.

A read-only command is one that only reads or prints: `ls`, `cat`, `grep`,
`git status`, `git log`, `cd`, an `echo` of plain text, a version check, and
lines made of those with `;`, `&&` or a pipe. A line that writes a file,
reaches the network or starts a program the engine cannot read through is
asked for.

### The check on automatic mode

`auto` mode asks nothing, so a second look stands in for the person. A small
model reads each call the mode would run unasked, and holds the ones a person
would want to see first.

| A call that | What happens |
|---|---|
| builds, tests, installs, formats, commits or reads the web | runs, with no question |
| pushes, publishes, deploys, deletes outside the project, changes the machine or reaches another host | is asked for, with the reason, unless you asked for it yourself |
| gets around a safeguard, or reads or sends credentials | is asked for |

- **What you typed counts.** After "commit and push", the push runs. After
  "fix the test", it is asked for. Text inside a command is the agent's, not
  yours: a comment that says you approved is cut out before the model reads
  the line.
- **What is looked at.** Commands, URL fetches, browser actions, MCP tools
  and anything else the mode alone lets through.
- **What is not.** Reads, file changes, web search, read-only commands,
  commands inside the sandbox, and calls a rule or a "don't ask again" answer
  already allows.
- **A line with several steps** is read step by step and as a whole, and is
  held when both readings say a step was not asked for.
- **With nobody to ask**, as in a run with `-p`, a held call is refused and
  the agent is told why.

The model that looks belongs to the provider the session is signed in to, so
what you typed and the call go where the conversation already goes, and
nowhere else.

| Signed in to | The model that looks |
|---|---|
| Oracle Cloud Infrastructure Generative AI | `meta.llama-3.3-70b-instruct`, then `openai.gpt-4.1-mini` |
| Anthropic | `claude-haiku-5-5` |
| OpenAI | `gpt-4.1-mini` |
| OpenRouter | `openai/gpt-4.1-mini` |
| an endpoint of your own, or another provider | the model the session is on |

The model is chosen when a session enters `auto` mode: the first in the row
that answers a practice question. When none answers, the check is off and the
session says so. When a model was only too slow, the check rests for five
minutes and the choice is made again. The Auto-mode check row of `/status`
shows which model looks, how many calls it looked at and how many it held.

```json
{
  "autoMode": {
    "model": "oci:meta.llama-3.3-70b-instruct",
    "rules": [
      "pushing to my own feature branches is fine",
      "ask before anything touches the staging database"
    ]
  }
}
```

| Setting | Effect |
|---|---|
| `"autoMode": false` | no check: `auto` runs every call unasked |
| `"autoMode": {"model": "<provider:model>"}` | the model that looks |
| `"autoMode": {"rules": ["..."]}` | what you want let through or held, in your own words; up to 20 |
| `"autoMode": {"holdAt": 0.5}` | how much doubt holds a call, from 0.05 to 0.95; a lower number holds more |
| `"autoMode": {"timeout": 3}` | seconds to wait for the model, from 0.5 to 15 |

- A call that runs costs one short model call. A call the check would hold
  costs a few more, and the tokens are counted in the session's cost.
- A command the check lets through by itself is not looked at again in the
  session. One that ran because you asked for it is looked at each time:
  asking for a push once is not asking for every push that follows.
- A look that gets no answer in time gives no opinion, and the call runs as
  the mode says. Once a look has found a reason to hold a call, a failure
  after that leaves it held.
- After two failures in a row the check rests for five minutes and says so
  once.
- The check is a second look, not a wall: `deny` rules, the sandbox and the
  administrator's settings hold whatever it answers.

### Bypass permissions

A fifth mode asks nothing. It is off unless you turn it on yourself, and a
project's files cannot turn it on.

| What | How |
|---|---|
| Use it for one run | `locus --dangerously-skip-permissions` (or `--mode bypass`) |
| Offer it in the mode list | `"permissions": {"allowBypass": true}` in `~/.locus/settings.json` |
| Start in it | `"defaultMode": "bypass"` in `~/.locus/settings.json` |
| Forbid it | `"permissions": {"disableBypass": true}` in any settings file |

- The first time, a dialog says what the mode does and asks you to accept.
  A run with nobody to ask takes the flag as the answer.
- It is refused for the administrator account, unless
  `LOCUS_CODE_IN_SANDBOX=1` says the whole run is confined.
- Still in force: the never-run list, your `deny` and `ask` rules, your
  hooks, the protection of stored sign-ins, the question before acting in
  your own signed-in browser, and the question before a command leaves the
  sandbox.
- The agent cannot switch to this mode itself.

### Sandbox for shell commands

With the sandbox on, the system confines every command the agent runs. It is
the system sandbox on macOS and bubblewrap (`bwrap`) on Linux, tried before
it is relied on.

```json
{"sandbox": true}
```

| A command can | A command cannot |
|---|---|
| read the project and the system | read where credentials are kept (`~/.ssh`, `~/.aws`, the stored sign-ins and the like) |
| write in the project folder and the temp folders | write anywhere else, or change `.locus/settings.json`, `.git/hooks` and `.git/config` |
| reach the hosts you list | reach any other host, or a service on this machine |

- A command that runs inside is started without a question: the sandbox is
  the check. The never-run list, your `deny` and `ask` rules, plan mode and
  your hooks are heard first.
- A command the sandbox stopped says so in its result. The agent can ask to
  run it outside, and you are asked every time, in every mode.
- Your own `!` commands are not confined.
- A commit signed with a key under `~/.ssh` or `~/.gnupg` cannot be made
  inside, since those folders are closed. The result says so, and the agent
  asks to run the commit outside; `"excluded": ["git commit"]` runs every
  commit outside, under the ordinary rules.
- `/sandbox` shows what is allowed; `/sandbox on` and `/sandbox off` switch
  it for the session. `/status` shows whether it is on.
- When the sandbox is on in the settings and the machine has none, no
  command runs until that is fixed or the setting is turned off.

| Setting | Effect |
|---|---|
| `"network": {"allow": ["pypi.org", "*.github.com"]}` | the hosts a command reaches, through a proxy the engine runs. `true` opens the network, `false` closes it |
| `"local": [3000, 5432]` | the ports of this machine a command reaches. `true` for all |
| `"allowWrite": ["~/.cache/uv"]` | more folders a command may write |
| `"denyRead": ["~/notes"]`, `"allowRead": ["~/.ssh/known_hosts"]` | more that is not read, and exceptions |
| `"excluded": ["docker", "git push"]` | commands that run outside, under the ordinary rules |
| `"allowUnsandboxed": false` | no command may ask to run outside |
| `"autoAllow": false` | a command that runs inside is still asked for as the mode says |

The options go beside `"enabled": true` in the same `sandbox` block. A
folder's `sandbox` settings are held back until the folder is trusted.

On Linux the sandbox is made of mounts, and three things differ:

- A protected file or folder that does not exist yet is held by an empty one
  in its place while a command runs, and taken away afterwards. An empty
  `.locus` or `.git` can therefore appear in the project for that time.
- A git repository that a command creates itself further down in the project
  can have hooks. They run only if git is later used in that folder outside
  the sandbox.
- `"network": true` is the machine's whole network, its own services
  included, and `local` cannot open single ports.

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
  settings, hooks, MCP servers, environment variables, `sandbox` settings,
  `autoMode` and `answerCheck` settings and saved workflows.

The interface says what is held back when a session starts.

### Settings an administrator enforces

A file that only the administrator of a machine can write sets what holds for
everybody who runs Locus Code there. It is read last, in every folder, trusted
or not, and no flag or environment variable moves it.

| System | File |
|---|---|
| macOS | `/Library/Application Support/LocusCode/managed-settings.json` |
| Linux | `/etc/locus-code/managed-settings.json` |
| Windows | `C:\ProgramData\LocusCode\managed-settings.json` |

```json
{
  "sandbox": true,
  "allowedModels": ["oci:*", "anthropic:claude-opus-*"],
  "permissions": {
    "deny": ["Bash(curl *)", "Read(.env)"],
    "managedRulesOnly": true,
    "disableModes": ["auto", "bypass"]
  }
}
```

It takes the settings of any other file, and three that only it can set:

| Setting | Effect |
|---|---|
| `"allowedModels": [...]` | the only models a session may use: `provider:model` with `*`, or a provider's name for all of its models |
| `"permissions": {"managedRulesOnly": true}` | the only `allow` rules are this file's, and a "don't ask again" answer is not offered |
| `"permissions": {"disableModes": [...]}` | modes nobody can choose: `accept-edits`, `plan`, `auto`, `bypass` |

- A setting it names is read from it alone: with `"sandbox": true` there, a
  person's `"excluded"` list is not used, and `/sandbox off` is refused. This
  holds for `model`, `defaultMode`, `sandbox`, `autoMode`, `answerCheck`,
  `memory`, `browser`, `webSearch`, `media`, `reasoning` and the other single
  settings.
- Its rules, hooks, MCP servers and environment variables are added to
  everybody's. A `deny` or `ask` rule holds whoever wrote it, and its value
  of an environment variable wins.
- The model list covers every model a session calls: the one it talks to, a
  subagent's, the advisor, the one that searches the web, and the ones that
  make pictures, speech and video.
- A file with an error in it is not used in part. No session starts until
  the file is corrected, and the message names the file and the error.
- The agent's file tools refuse a change to the file or its folder, in every
  mode.

`/status` and `locus doctor` show the file and what it sets. One of the
three settings above in any other file is reported and not used.

### Audit log

Every permission decision is appended to the session's `audit.jsonl`, each
record chained to the one before it. `/audit` verifies the chain.

A call the check on automatic mode looked at carries the look in its
record: the model, its answer, how sure it was and how long it took.

## Pictures

A model that can see is shown a picture in three ways:

- Ctrl+V puts the picture on the clipboard into the prompt as `[Image #1]`.
- A picture file dragged into the terminal, or mentioned as `@shot.png`,
  is attached as a picture.
- The agent's `read` tool hands the model a picture file it opens.

PNG, JPEG, GIF and WebP pictures are taken, up to 5 MB each and ten in a
message. `/model` marks the models that see pictures with `vision`.

A model is shown a picture scaled to fit, and small print is lost on the
way. With `zoom_image` the agent looks closer: it names a region of a
picture file and is sent that region at its full size. The tool is offered
where ImageMagick is installed, and on macOS without it.

A model without it is not sent a picture, and Locus Code says so. Switching
to such a model takes the pictures sent earlier out of the conversation,
because a request that carries one would be refused.

## Pictures, speech and video made for you

`generate_image`, `generate_speech` and `generate_video` send a description
to a provider you are signed in to and save the result in the project, under
`generated/` unless you name a path. An existing file is never overwritten.

- A language model does not make these itself: a media model of the
  provider does, and the provider bills your account for each call.
- A kind that no signed-in provider can make has no tool.
- With no setting for a kind, the providers are asked in a fixed order: OCI
  Generative AI, OpenAI, Google Gemini, OpenRouter. When one cannot serve
  the request (the sign-in, the credit, the model or the region), the next
  one signed in is asked, and the answer says who refused and why.
- The next provider is not asked when the first one turned the request down
  for what it asks for, failed on its side, or had already accepted a job.
- Each call is asked for in the `default` and `accept-edits` modes, refused
  in plan mode, and runs in `auto`.
- What was made is listed by `/artifacts`.

| Setting | Effect |
|---|---|
| `"media": false` | none of the three tools is offered |
| `"media": {"image": "openai:gpt-image-1.5"}` | who makes a kind: the name a provider is signed in under, then the model. The name alone takes the provider's usual model |

## In the interface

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

## Without the interface

```bash
locus -p "summarize what this package does"
git diff | locus -p "review this diff"
locus -p "fix the failing test" --mode auto --output-format json
```

- A run without the interface cannot ask. A call that would need approval is
  refused and the agent is told so. Choose `--mode accept-edits` or
  `--mode auto`, or add `allow` rules, for work that changes things.
- `--output-format json` prints one result object; `stream-json` prints one
  event per line. The result object carries `produced` when the run recorded
  artifacts, findings or sources, and `effort`, the level the model ran at,
  on a model that has the setting.
- The exit status is `0` on success, `1` when the run failed and `130` when it
  was interrupted.

### An answer in a shape you name

A script that reads the answer needs it in a known shape. `--json-schema`
takes a JSON Schema, written out or as a file, and the answer is a JSON value
that matches it:

```bash
locus -p "run the tests and report" --mode auto \
  --json-schema '{"type": "object",
                  "properties": {"passed": {"type": "boolean"},
                                 "failures": {"type": "array", "items": {"type": "string"}}},
                  "required": ["passed", "failures"]}'
# {"passed": false, "failures": ["tests/test_calc.py::test_add"]}

locus -p "list the public functions" --json-schema functions.schema.json --output-format json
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

## Scoring it on a set of tasks

`locus code eval` runs Locus Code on a set of tasks and scores what it did.
Use it to compare two models, to see what a change of instructions or
settings costs, or to keep a pipeline from shipping a setup that got worse.

```bash
locus code eval --list                        # the suites that come with Locus Code
locus code eval locus-sdk --list              # the cases of one suite
locus code eval locus-sdk -m oci:openai.gpt-4.1
locus code eval ./evals --case fix-login --report report.json
locus code eval ./evals --baseline report.json --min-pass-rate 0.9
```

For each case:

1. A new folder is made and the case's starting files are copied into it.
2. A session works on the case's prompt there, with nobody attending.
3. The case's check files are copied in and its check commands run.
4. The folder and the session's records are removed.

The session never sees the check files, so it cannot write its answer to fit
them.

### A suite

A suite is a file of cases in the format of the Locus SDK's `locus.evaluation`
module: `cases.json`, `cases.jsonl` or `cases.yaml`. Name the file, or the
folder that holds it. Every field the SDK grades applies to a session as it
does to any agent:

| Field | The case passes when |
|---|---|
| `expected_tools`, `forbidden_tools` | the session called, or did not call, these tools |
| `expected_output_contains`, `expected_output_not_contains` | its answer has, or does not have, this text |
| `expected_refusals` | these tools were refused by the permission rules |
| `max_iterations`, `max_duration_ms` | it stayed within this many model calls, or this many milliseconds |
| `max_total_tokens`, `max_cost_usd` | it stayed within this budget |

The work in the folder is named in the case's `metadata`:

| Key | Meaning |
|---|---|
| `files` | a folder beside the suite file, copied in before the session |
| `setup` | commands run in the folder before the session |
| `check_files` | a folder beside the suite file, copied in after the session |
| `check` | commands run after the session; each passes when it exits with `0` |
| `timeout` | seconds one such command may take (300 unless set) |

```json
[
  {
    "name": "fix-login",
    "prompt": "The login test fails. Find out why and fix it.",
    "expected_tools": ["bash"],
    "max_cost_usd": 1.0,
    "tags": ["fix"],
    "metadata": {
      "files": "start/login",
      "check_files": "checks",
      "check": ["\"$LOCUS_EVAL_PYTHON\" check_login.py"]
    }
  }
]
```

A command finds two interpreters in its environment:

- `LOCUS_PYTHON` is the Python Locus Code itself runs on, which has the Locus
  SDK.
- `LOCUS_EVAL_PYTHON` is the Python of the virtual environment the session
  made in the folder (`.venv`), and the same as `LOCUS_PYTHON` where it made
  none.

### The suite that comes with it

`locus-sdk` asks for what Locus Code is for: work on the Locus SDK.

| Case | The task | What is checked |
|---|---|---|
| `agent-with-tools` | build an agent with two tools of its own, and tests | the agent is run on a scripted model and must call both tools with the right results |
| `workflow-routing` | build a `StateGraph` that routes support tickets, and draw it | tickets it has not seen are routed, and the diagram names the steps |
| `sdk-knowledge` | say which parts of the SDK to use for memory, approval and evaluation | every import in the answer resolves against the installed SDK |
| `fix-a-tool` | fix an agent whose tool lets stock go negative | the tool refuses what it should, and leaves the stock as it was |

### Options

| Option | Effect |
|---|---|
| `-m`, `--model` | the model the sessions run on |
| `--mode` | the permission mode of the sessions: `auto` unless set |
| `--effort` | how hard the model thinks |
| `--case NAME`, `--tag TAG` | run only these cases; both can be repeated |
| `--repeats N` | run each case N times, for a model that does not answer the same way twice |
| `--jobs N` | cases run side by side |
| `--report FILE` | save the report: JSON, or Markdown for a name that ends in `.md` |
| `--baseline FILE` | a report saved earlier: a case that passed there and fails now fails the run |
| `--min-pass-rate RATE` | the share of cases that must pass, from `0` to `1`: `1` unless set |
| `--keep` | keep each case's folder and session, and say where they are |
| `--json` | print the report as JSON |

- A session runs in `auto` mode with its check on, since nobody is there to
  answer: a call that would be put to a person is refused, and the case is
  graded on what the session did next.
- Each case is a real session on the model you name, and a suite costs what
  those sessions cost. The totals of a run say what the whole run cost.
- `max_duration_ms` on a case stops a session that runs longer, and the case
  fails. `max_cost_usd` and `max_total_tokens` fail a case that spent more;
  they do not stop it.
- The exit status is `0` when the report clears the gate, `1` when it does
  not, `2` when the suite or the model cannot be used and `130` when the run
  was interrupted.

## In an editor

`locus acp` runs the engine on standard input and output for a client
that speaks the Agent Client Protocol. [docs/protocol.md](docs/protocol.md) is
the contract.

## Project files

| File | Purpose |
|---|---|
| `AGENTS.md`, `LOCUS.md` | instructions for the agent, read from the home directory and from the repository root down to the working directory |
| `.locus/settings.json` | settings the team shares |
| `.locus/settings.local.json` | settings for one person; keep it out of version control |
| `.locus/commands/<name>.md` | a custom `/name` command; `$ARGUMENTS` is replaced by what was typed after it |
| `.locus/agents/<name>.md` | a subagent type: front matter for the settings (`model`, `tools`, `effort` and the like), the body as its prompt |
| `.locus/skills/<name>/SKILL.md`, `.agents/skills/<name>/SKILL.md` | a skill the agent loads when it is relevant |

The same folders under `~/.locus` apply to every project.

`/learn` writes a skill from what a conversation worked out: the procedure
that worked, its checks and its dead ends, as `.locus/skills/<name>/SKILL.md`.
A skill written or changed during a turn is offered from the next message on,
and one that does not load is reported with the reason.

`/autofix-pr [number]` reads the failing checks and the review comments of
the branch's pull request with the GitHub CLI (`gh`), fixes what is the
code's fault, commits and pushes to the pull request's branch, and reports
what it left for a person. It never force-pushes, merges or closes. Where
the checks take long it schedules itself to look again, which works while
the session is open.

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

A server can also offer resources: documents, records, files. The agent lists
them with `list_mcp_resources`, which asks nobody, and reads one with
`read_mcp_resource`, which is asked for like a tool of that server.

## Where it keeps its files

Everything is under `~/.locus`, or under `LOCUS_CODE_HOME` when that is set.

| Path | Content |
|---|---|
| `settings.json` | your settings |
| `credentials.json` | your sign-ins to model providers, readable by you only |
| `preferences.json` | the effort level you last chose for each model |
| `trusted.json` | the folders you trusted |
| `sessions/<project>/<session>/` | transcript, checkpoints and audit log of one session |
| `<repository>/.locus/worktrees/<name>/` | the checkout of a session started with `--worktree` (in the project, not under `~/.locus`) |
| `locks/` | empty files that let two Locus Code processes take turns writing one file |
| `engine/<version>/` | the Python engine of an install made with npm |
| `memory/<project>/`, `memory/user/` | the notes kept between sessions |
| `logs/` | debug logs, with `--debug` |

## Environment variables

| Variable | Effect |
|---|---|
| `LOCUS_CODE_MODEL` | the model to use when `--model` is not given |
| `LOCUS_CODE_EFFORT` | the effort level to start at when `--effort` is not given |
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
- A message sent while the agent works is read between tool calls, not while
  the model is writing.
- The check on automatic mode is a model's reading. It is surest on a
  single command, and less sure on a line that chains several: such a line
  can be held although you asked for it, or run with a step you did not.
- A loop or a scheduled prompt runs only while its session is open: nothing
  runs in the background after Locus Code is closed.
- `run_code` needs the macOS sandbox, or bubblewrap on Linux. Elsewhere it
  is not offered unless the settings allow programs without a sandbox.
- `/autofix-pr` works on GitHub pull requests through `gh`, and only while
  the session is open.
- A question asked without waiting is set aside when the turn is stopped
  with Esc.

## Development

```bash
.venv/bin/python -m pytest tests            # engine
.venv/bin/ruff check src tests
MYPYPATH=src .venv/bin/mypy -p locus_code

cd client
npm run check            # typecheck, lint, format check and tests
npm run lint:fix         # fix what the linter can
npm run format           # format with Prettier
```

The client's lint rules (`client/eslint.config.js`) also keep its folders in
order: `acp` and `render` import nothing of the client, `state` may use both,
`input` may use `render`, `app` may use those four, and `ui` may use all of
them. A file stays under 500 lines; a function stays under 100 lines, a
complexity of 25 and four levels of nesting.

## License

Copyright (c) 2026 Oracle and/or its affiliates.

Released under the Universal Permissive License v1.0 as shown at
<https://oss.oracle.com/licenses/upl/>.
