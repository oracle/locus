---
description: "Start Locus Code in a project, connect a model, give it a task and answer its questions: the first session, step by step, with the keys and commands to know."
---

# Your first session

Locus Code works in the folder it is started in. Start it in a project:

```bash
cd your-project
locus
```

## 1. Connect a model

The first time, no model is connected yet. Locus Code says so, shows the ways
to connect one and walks you through the one you choose: the arrow keys
move, Enter chooses. Nothing is stored until a sign-in works.

| You have | Choose |
|---|---|
| An Oracle Cloud profile in `~/.oci/config` | OCI Generative AI |
| An API key of a hosted provider | that provider |
| A gateway, a proxy or a local server | an endpoint: its URL and a key |

After that, `locus` opens the interface directly. `locus login` adds another
sign-in at any time, and [Signing in, models and cost](models.md) has the
details.

To look at the interface before connecting anything, start the built-in demo
model. It reacts to keywords and calls the real tools:

```bash
locus --model demo:coder
```

## 2. Give it a task

A session opens with a banner: the name, the model, the permission mode and
the folder. Type a request and press Enter.

```text
> what does this project do, and how is it built?
```

Good first requests in a codebase you know:

- `explain how the tests are run`
- `find where the retry limit is set and raise it to 5`
- `add a test for the empty-input case, then run the suite`

In a project with no `AGENTS.md`, `/init` writes one: the agent's notes on
how the project is built and tested, read at the start of every session.

## 3. Answer what it asks

Reading never asks. A file change or a command does, the first time:

- A file change shows its diff. A command shows the line that will run, with
  a title in plain words above it.
- **Yes** approves this one call. The answer below it also stops the
  question for calls like it, for the rest of the session.
- **No, and tell the agent what to do instead** declines and takes a line of
  direction. Esc cancels the call.

Shift+Tab moves between the permission modes:

| Mode | What it means |
|---|---|
| Ask before changes | the default: file changes and commands are asked for |
| Accept edits | file changes run; commands are still asked for |
| Plan | nothing changes until you approve the plan |
| Auto | nothing is asked; a second look holds what a person would want to see first |

[Permissions](permissions.md) has the rules behind each mode.

## 4. Keep working

| Key or command | What it does |
|---|---|
| Enter, while a turn runs | sends a message the agent reads at its next step |
| Esc | interrupts the running turn |
| `@` | mentions a file |
| `!` | runs a shell command in the workspace |
| `/model`, `/effort` | changes the model, or how hard it thinks |
| `/rewind` | goes back to before a turn: the conversation and the files |
| `/help` | lists every command and key |

Every session is saved. Come back to one later:

```bash
locus -c          # continue the most recent session of this folder
locus -r          # choose from the saved sessions
```

## Without the interface

One prompt, one answer, for a script or a pipeline:

```bash
locus -p "list the public functions in src/ that have no test"
```

[Scripts, scoring and editors](automation.md) covers JSON output and the
other options.

## Where next

- [Common tasks](workflows.md): recipes for understanding a codebase,
  fixing a bug, writing tests and reviewing a change.
- [Building agents on the SDK](building-agents.md): what Locus Code knows
  about the SDK it runs on.
- [Working with the agent](working.md): background work, subagents, loops
  and goals.
- [The interface and sessions](interface.md): every key, and saved sessions.
- [Commands](commands.md): every `/` command, and how to add your own.
- [Skills](skills.md): teach it a procedure it loads when a task calls for
  it.
