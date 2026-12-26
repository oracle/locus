---
description: "The locus command line: every command and option of Locus Code, from starting a session and running one prompt in a script to sign-in, sessions and worktrees."
---

# CLI reference

Every command and option of `locus`, the command that starts Locus Code.

## Commands

| Command | What it does |
|---|---|
| `locus` | start a session in the current folder |
| `locus "fix the failing test"` | start a session with that prompt |
| `locus -p "explain this package"` | run one prompt, print the answer and exit |
| `git diff \| locus -p "review this diff"` | the same, with what is piped in as part of the prompt |
| `locus -c` | continue the most recent session of this folder |
| `locus -r` | choose a saved session to resume |
| `locus -r <id>` | resume a session by its id |
| `locus login [provider]` | sign in to a model provider |
| `locus logout [name]` | remove a stored sign-in |
| `locus sessions` | list the saved sessions of this folder |
| `locus worktree` | list the worktrees of sessions in this repository |
| `locus worktree remove <name>` | remove a worktree and its branch |
| `locus doctor` | check that everything a session needs is in place |
| `locus upgrade` | install the latest release, the way Locus Code was installed |
| `locus code eval [suite]` | run Locus Code on a set of tasks and score the results |
| `locus acp` | run the engine on standard input and output, for an editor |
| `locus --version` | print the version, and the version of the Locus SDK under it |
| `locus --help` | print the options |

The Locus SDK has a `locus` command of its own. The two share the name: a
line whose first word is one of the SDK's subcommands (`a2a`, `approvals`,
`audit`, `codex`, `deploy`, `eval`, `mcp`, `policy`, `resume`, `run`, `serve`)
is the SDK's, and everything else is Locus Code.

- Put a prompt in quotes, so that its first word is not read as a subcommand.
- `locus code ...` is Locus Code, whatever follows.
- `locus-code` is the same program under a name that is only its own.

See [One command, shared with the SDK](install.md#one-command-shared-with-the-sdk).

## Options

| Option | What it does |
|---|---|
| `-p`, `--print` | run the prompt, print the answer and exit, with no interface. See [Without the interface](automation.md#without-the-interface) |
| `-m`, `--model <provider:model>` | the model to use, as in `oci:openai.gpt-oss-120b` |
| `--mode <mode>` | the [permission mode](permissions.md#modes) to start in: `default`, `accept-edits`, `plan`, `auto` or `bypass` |
| `--effort <level>` | how hard the model thinks in this run: `low`, `medium`, `high`, `xhigh` or `max`, on a model that has the setting |
| `--budget <limit>` | the most this session may spend: dollars (`5`), tokens (`"500k tokens"`), or `off`. No model call starts past it. See [A spending limit](models.md#a-spending-limit) |
| `--workspace <address>` | work [somewhere else](remote.md): `ssh://[user@]host[:port]/absolute/folder` for a folder of another machine, `openshell://[gateway]/[workspace/]sandbox` for an OpenShell sandbox. Not with `--worktree` |
| `-c`, `--continue` | continue the most recent session of this folder |
| `-r`, `--resume [id]` | resume a saved session: choose from a list, or name its id |
| `-w`, `--worktree [name]` | work in a [git worktree of its own](worktrees.md#a-session-in-a-worktree-of-its-own), on its own branch: a new one, or the one named |
| `--cwd <folder>` | work in this folder instead of the current one |
| `--output-format <format>` | with `-p`: `text` (the default), `json` for one result object, or `stream-json` for one event per line |
| `--json-schema <schema>` | with `-p`: the answer is JSON that matches this JSON Schema, given as text or as a file. See [An answer in a shape you name](automation.md#an-answer-in-a-shape-you-name) |
| `--quiet` | with `-p`: do not print tool activity to standard error |
| `--dangerously-skip-permissions` | start in the [bypass-permissions mode](permission-modes.md#bypass-permissions); the same as `--mode bypass` |
| `--debug` | write the messages between the engine and the interface, and the engine's log, to `~/.locus/logs/client-<process id>.log`; with `-p` the engine's log goes to standard error at the `DEBUG` level. See [Debug logs](troubleshooting.md#debug-logs) |
| `-v`, `--version` | print the version |
| `-h`, `--help` | print the options |

- `--resume` and `--continue` cannot be combined: the interface refuses the
  pair. With `-p`, `--resume` is the one that counts.
- With `-p` there is no list to choose from: `-r` needs an id, and without
  one a new session starts.
- With `-r` or `-w` and a prompt, give the id or the name, or write the
  option last: `locus -w fix "the parser drops the last token"` takes `fix`
  as the name, and `locus -r "fix the test"` takes the prompt as an id.

`-p` ends with one of four exit statuses:

| Status | Meaning |
|---|---|
| `0` | the run ended without an error: also when calls were refused, or when it stopped at a step, time or cost limit |
| `1` | the run failed |
| `2` | nothing ran: no model is connected, an option is wrong, or `-r` names no saved session |
| `130` | the run was interrupted |

[Without the interface](automation.md#without-the-interface) has the rest.

## locus login

```bash
locus login                 # choose a provider from a menu
locus login oci             # the Oracle Cloud sign-in
locus login dedicated       # an endpoint of a Dedicated AI Cluster
locus login openai          # an API key for one provider
locus login --status        # what is signed in, and how
```

| Option | What it does |
|---|---|
| `provider` | `oci`, `oci-dedicated` (or `dedicated`), `openai`, `anthropic`, `openrouter`, `custom`, or another provider by name |
| `--url <address>` | the address of an endpoint of your own: a gateway, a proxy, a local server |
| `--api <openai\|anthropic>` | the API that endpoint speaks. Asked for when left out; with `--key-stdin` nothing is asked, and it is taken to be `openai` |
| `--name <name>` | what to call the connection; its models are written `name:model` |
| `--model <model>` | the model sessions on it start with; for a Dedicated AI Cluster, the endpoint's name or OCID |
| `--key-stdin` | read the API key from standard input, for a script. [In a script](connect.md#in-a-script) says which other options it then needs |
| `--no-check` | store the key without trying it first |
| `--status` | show what is signed in, and stop |
| `--all` | offer every provider in the menu |

[Sign in](models.md#sign-in) explains what happens to a stored key.

In a terminal each question is a dialog, the same as a question inside a
session. A dialog is taken away once it is answered: the answers stay, one
line each, and the last lines say what was connected and where it is stored.

| Key | What it does |
|---|---|
| Up, Down | move between the choices |
| a number | move to that row |
| Enter | choose the row, or confirm what was typed |
| any other key | start an answer of your own: a provider by name, another model id |
| Esc | go back from a typed answer to the choices; with nothing to go back to, leave and store nothing |
| Ctrl+C | leave and store nothing |

A key that is typed or pasted is drawn as dots and counted, never shown.

Started with no model connected, `locus` asks the same questions. There,
Esc in a later question returns to the list of providers, and Esc at that
list stops.

The questions are numbered lines instead where a dialog cannot be drawn: a
terminal under 41 columns wide, `TERM=dumb`, or a locale that is not UTF-8.
`NO_COLOR` keeps the dialog and drops its colour. With no terminal at all,
name the provider and pass the key with `--key-stdin`.

## locus logout

| Option | What it does |
|---|---|
| `name` | the connection to remove; with one stored sign-in it can be left out |
| `--all` | remove every stored sign-in |

With several stored sign-ins and no name, a terminal asks which one to
remove. A script is told to name one, and the command ends with status `2`.

## locus sessions

| Option | What it does |
|---|---|
| `--all` | the sessions of every project, not only this folder |
| `--json` | print the list as JSON |

Each line shows the first eight characters of a session's id, when it was
last used, its number of turns and its title; with `--all`, its folder too.
`locus --resume <id>` opens one, and those eight characters are enough as
the id. A session that was never sent a message is not listed.

## locus worktree

| Command | What it does |
|---|---|
| `locus worktree`, `locus worktree list` | the worktrees of this repository and what each holds |
| `locus worktree remove <name>` | remove a worktree and its branch |
| `locus worktree remove <name> --force` | also when it holds changes that are not committed or commits that are not merged |

## locus doctor

`locus doctor` prints one line per thing a session needs: the Python it runs
on, the Locus SDK, Node.js and the terminal client for the interface, the
settings files it read, the model a session would start on, and what is
signed in. It exits with `0` when everything is in place and `1` when
something is missing.

| A line starts with | Meaning |
|---|---|
| `ok` | in place |
| `--` | not there and not needed, such as a settings file you have not written |
| `FAIL` | something a session needs is missing; the line says what |

Before a model is connected the `model` line is `FAIL`. That is expected:
[Connect a model](connect.md) is the next step.

## locus upgrade

`locus upgrade` installs the latest release of Locus Code the way it was
installed: the install line of that release, `npm install -g` of its package,
or `pipx` or `pip` of its wheel. On Windows it prints the PowerShell line to
run, and a copy run from a clone of the repository is updated with git.

| Command | Does |
|---|---|
| `locus upgrade` | install the latest release, when it is newer than this one |
| `locus upgrade --check` | only say whether a newer release is out |
| `locus upgrade --version <number>` | install that release |

A session says in one line when a newer release is out.
[Update, pin, uninstall](install.md#update-pin-uninstall) says how the check
works and how to turn it off.

## locus code eval

`locus code eval [suite]` runs Locus Code on each case of a suite, in a
folder of its own, and scores what it did.
[Scoring it on a set of tasks](eval.md)
describes suites and reports.

| Option | What it does |
|---|---|
| `suite` | a cases file, a folder that holds one, or a suite that comes with Locus Code |
| `--list` | list the cases of the suite; with no suite, the suites that come with Locus Code |
| `-m`, `--model <provider:model>` | the model the sessions run on |
| `--mode <mode>` | the permission mode of the sessions: `default`, `accept-edits`, `plan` or `auto`; `auto` when left out |
| `--effort <level>` | how hard the model thinks |
| `--case <name>` | run only this case; may be given more than once |
| `--tag <tag>` | run only cases with this tag; may be given more than once |
| `--repeats <n>` | run each case this many times; 1 when left out |
| `--jobs <n>` | this many cases run side by side; 1 when left out |
| `--report <file>` | save the report: JSON, or Markdown for a name that ends in `.md` |
| `--baseline <file>` | a report saved earlier: a case that passed there and fails now fails the run |
| `--min-pass-rate <rate>` | the share of cases that must pass, from 0 to 1; 1 when left out |
| `--keep` | keep each case's folder and session, and say where |
| `--json` | print the report as JSON |

## locus acp

`locus acp` runs the engine alone and speaks the Agent Client Protocol on
standard input and output. An editor or another client starts it; a person
does not. [The protocol](protocol.md) is the contract.

| Option | What it does |
|---|---|
| `--model <provider:model>` | the model new sessions start on |
| `--mode <mode>` | the mode new sessions start in |
| `--effort <level>` | how hard the model thinks in the sessions of this run |
| `--port <port>` | speak the protocol on a WebSocket of this machine instead of standard input and output, at `ws://127.0.0.1:<port>/acp`; `0` takes any free port. See [An engine that is already running](editors.md#an-engine-that-is-already-running) |
| `--idle-exit <seconds>` | with `--port`: end once no client has been connected, and no turn at work, for this long |
| `--version` | print the engine's version |
