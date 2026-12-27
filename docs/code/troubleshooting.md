---
description: "Fix common Locus Code problems: the install check with locus doctor, sign-in and model errors, settings that are not applied, refused calls, and debug logs."
---

# Troubleshooting

Start with the check of the install. It prints one line per thing a session
needs, and marks what is missing with `FAIL`:

```bash
locus doctor
```

A line marked `--` is something that is not there and is not needed, such as
a settings file you have not written. Before a model is connected, the
`model` line reads `FAIL`: `locus login` settles it.

Inside a session, `/status` shows the facts of that session: the model, the
mode, the tools, the skills, and every problem found when it started.

## Starting

| What you see | Cause | What to do |
|---|---|---|
| `No model is connected yet` | nothing is signed in and no model is named | `locus login`, or name a model with `--model`. `--model demo:coder` tries the interface without a model |
| `'...' is not a model string` | the model is written without its provider | write it as `provider:model`, for example `oci:openai.gpt-oss-120b` |
| `Unknown model provider '...'` | the part before the colon is not a provider of the SDK, or the name of a connection of yours | choose one of the providers the message lists, or connect the endpoint with `locus login`. `locus login --status` shows the names in use |
| On Windows, `which loses keys in a Windows console` | the Node.js on the `PATH` is older than 22.17, or is 23, 24.0 or 24.1: in a Windows console those hand Shift+Tab over as Tab and drop a paste | install Node.js 22.17 or newer, or 24.2 or newer, or point `LOCUS_CODE_NODE` at its binary. `locus -p` works without it. The one-line install is not affected: it carries its own Node.js |
| `Node.js 22 or newer is needed` | the interface needs Node.js, and none or an older one is on the `PATH` | install Node.js 22 or newer, or point `LOCUS_CODE_NODE` at its binary. `locus -p` works without Node.js |
| A program `was found only at ..., inside the project folder`, or `the only Node.js on PATH is ..., inside the folder locus was started in` | Locus Code starts its helper programs by a full path found outside the project: `git`, `node`, `rg`, `npm`, `pipx`, `oci`, ImageMagick, a language server. One that is only inside the project is not started from there | install the program outside the project. `LOCUS_CODE_NODE` still names the Node.js to use. For a language server, spell out its full path [in the settings](tools.md#code-intelligence) |
| `locus` prints the Locus SDK's usage, asks for a subcommand, or answers `invalid choice: 'code'` | a Python environment with a `locus-sdk` before 6.11.2 is active, and its own `locus` comes first on the `PATH` | type `locus-code`, which is Locus Code on every install, or upgrade `locus-sdk` in that environment. See [One command, shared with the SDK](install.md#one-command-shared-with-the-sdk) |
| The same answer, with `locus-sdk` 6.11.2 or later in that environment | its `locus` finds no `locus-code` command on the `PATH`: Locus Code is not installed, or the folder it was installed into is not on the `PATH` yet, as right after the one-line install | run `locus-code --version`. If it is not found, add the line the installer printed to your shell's startup file and open a new terminal, or [install Locus Code](install.md) |
| A prompt is answered with an error of the Locus SDK | the prompt was typed without quotes, and its first word is one of the SDK's subcommands: `a2a`, `approvals`, `audit`, `codex`, `deploy`, `eval`, `mcp`, `policy`, `resume`, `run`, `serve` | put the prompt in quotes, as in `locus "run the tests"`, or write `locus code run the tests` |
| `locus: command not found` after installing | `~/.local/bin` is not on the `PATH` | add the line the installer printed to your shell's startup file, and open a new terminal |
| On Windows, `locus` is not recognized after installing | the window was open before the install, or `LOCUS_CODE_NO_MODIFY_PATH` was set | open a new terminal. If it is still not found, add `%LOCALAPPDATA%\Programs\locus-code\bin` to your `PATH` |
| On Windows, the installer says the folder is too deep | Windows stops at paths of 260 characters, and Locus Code does not fit under the folder it was given | name a shorter folder with `LOCUS_CODE_PREFIX`, for example `C:\locus-code` |
| On Windows, the installer says Locus Code is running | a session is open from the copy being replaced or removed | close the sessions of Locus Code and run the installer again |
| `cannot write to ...` or `cannot create ...`, with a note about sessions | the home folder for Locus Code cannot be written | set `LOCUS_CODE_HOME` to a folder you can write to |
| `The administrator's settings cannot be used` | the machine's managed settings file has an error | nothing runs until the file is corrected; the message names the file and the error |
| `Python 3.11 or newer`, with `none was found` | the npm package, and the installer file without its own Python, build the engine with a Python of the machine, and found none new enough | install Python 3.11 or newer, or [uv](https://docs.astral.sh/uv/), and run the command again. `LOCUS_CODE_PYTHON` names a Python that is not on the `PATH` |
| `LOCUS_CODE_PYTHON is ..., which is not a Python 3.11 or newer` | the variable names a program that is older, or is not a Python | point it at a Python 3.11 or newer, or unset it |
| `Another locus is setting up the engine. Waiting for it.` | a second `locus` was started while the first run after an npm install sets the engine up | wait: it starts when the set-up is done |
| The installer says `release <version> was not found` or `the download did not arrive` | the release's files could not be fetched: the version does not exist, or the network does not let this machine reach the downloads | check the version on the releases page. Behind a block, point `LOCUS_CODE_DOWNLOADS` at a mirror of the downloads, or fetch the file on another machine and install it [by hand](install.md#the-download-by-hand) |
| The installer says `the download does not match the checksum` | the file changed on the way, and nothing was installed | run the installer again. If it happens twice, [report it](#report-a-problem) |
| `The engine stopped unexpectedly` | the engine's process ended while the interface was open | type `/exit`, then start again with `locus -c --debug`, which continues the session and keeps a log. If it happens again, [report it](#report-a-problem) with the log |

## Signing in

| What you see | What to do |
|---|---|
| `did not accept that key. Try again.` | the provider rejected the key at sign-in. A key is tried before it is stored, so a rejected one is not kept. Check that the key is whole, not revoked and made for this provider, and sign in again with `locus login <provider>` |
| `The provider did not accept the API key`, in a session | the stored key, or the key in the environment variable the message names, is no longer accepted. Run the `/login` command the message names, then send the message again |
| `OCI did not accept the sign-in`, in a session | the Oracle Cloud session has run out, or the credentials are wrong. Run the `/login` command the message names, then send the message again. The conversation stays |
| A stored key seems to be ignored | a key in the environment, such as `OPENAI_API_KEY`, is used in place of the stored one for the same provider. `locus login --status` says where each sign-in comes from |
| The wrong provider is used for a new session | name the model: `--model`, `LOCUS_CODE_MODEL`, or `"model"` in the settings |
| `locus login` shows numbered lines, not a dialog | the terminal cannot draw one: it is under 41 columns wide, `TERM` is `dumb`, or the locale is not UTF-8. Type the number of a choice, or set `LANG` to a UTF-8 locale such as `en_US.UTF-8` |

[When it does not work](connect.md#when-it-does-not-work) lists the other
messages of `locus login`, by their own words.

## Behind a proxy or a company network

A sign-in with an API key, and an endpoint of your own, read two variables
from the environment `locus` is started in:

| Variable | What it names |
|---|---|
| `HTTPS_PROXY` | the proxy that requests to the provider go through |
| `SSL_CERT_FILE` | a file of certificate authorities to trust, in PEM form, where the network inspects TLS traffic with an authority of its own. `REQUESTS_CA_BUNDLE` alone is not read |

| What you see | Cause | What to do |
|---|---|---|
| `The key could not be tried`, with `CERTIFICATE_VERIFY_FAILED`, at sign-in | the provider's certificate was signed by an authority this machine does not trust, as on a network that inspects TLS traffic | set `SSL_CERT_FILE` to your organization's bundle, and sign in again |
| `The model call failed; retrying in ...` several times with `timeout`, then `The turn failed: Connection error.` | the provider cannot be reached, or its certificate is not trusted. The message does not say which | check `HTTPS_PROXY` and `SSL_CERT_FILE`, then send the message again |
| The installer cannot download | the network does not let this machine reach the downloads | see the installer rows under [Starting](#starting) |

## Sessions

| What you see | Cause | What to do |
|---|---|---|
| `no saved session <id>` | with `-p`, no saved session has an id that starts with what `-r` was given, or more than one has. With input piped in, a prompt written straight after `-r` is taken as the id | `locus sessions --all` lists every session with its folder; the eight characters it shows are enough as the id. Write the prompt before `-r` |
| `-p needs a prompt, as an argument or on standard input` | no prompt was given, or the prompt was written straight after `-r` and taken as the session's id | write the prompt before `-r`: `locus -p "the prompt" -r <id>` |
| `No session <id> in this directory` | the id is not among the sessions of this folder | find the session's folder with `locus sessions --all`, and run `locus -r <id>` there |
| `No earlier session in this directory` | `-c` was used in a folder with no saved session, so a new one starts. A session that was never sent a message is not kept in the list | `locus sessions --all` shows where the earlier sessions are |
| `Could not load session <id>` | the session is listed, and its files cannot be read; the reason follows the message | correct what the reason names, or start a new session |
| `The model no longer has this conversation` | the session's saved state is missing or cannot be read, so what is shown is a record only | say again what matters: the next message starts from there |

## Settings that are not applied

| What you see | What to check |
|---|---|
| A project's hooks, MCP servers, allow rules or model are not in force | the folder is not trusted: the session says what is held back when it starts. `/trust` puts it in force |
| `not valid JSON` in `locus doctor` or `/status` | the file named in the message; the line number is given. A file with an error is left out whole |
| A setting in your file has no effect | a later file sets the same key (see [Settings files](settings.md#settings-files)), or the administrator's file fixes it |
| `allowedModels`, `managedRulesOnly` or `disableModes` is reported and not used | those keys count only in the administrator's file |
| A skill, a subagent type or a command of your own does not show up | [Skills](skills.md#when-a-skill-is-not-used), [Subagents](subagents.md#when-a-type-does-not-show-up), [Commands of your own](custom-commands.md#when-a-command-does-not-show-up) |

## Calls that are refused

| What you see | Cause | What to do |
|---|---|---|
| `Needs approval` in a run with `-p` | a run without the interface cannot ask, so a call that would be asked for is refused | choose `--mode accept-edits` or `--mode auto`, or add `allow` rules |
| A call is refused in every mode | a `deny` rule matches it, or it is on the list of commands that never run unattended | the refusal names the rule. Remove the rule if it is yours and wrong |
| A command is refused for characters a terminal does not show | the line holds a carriage return, an escape character or another character that is not drawn as written | nothing: the agent writes the command again without it |
| `Not a prompt to loop`, or a scheduled prompt that `was not run` | the prompt is a command the engine answers itself, such as `/workflow` or `/worktree`: those are yours to run | run the command yourself, or schedule the request in words. See [Loops and schedules](schedules.md#what-can-be-scheduled) |
| A command fails inside the sandbox | it needs the network, or a folder outside the project | allow the host or the folder in the `sandbox` settings, or list the command under `excluded`. See [Sandbox for shell commands](sandbox.md) |
| On Windows, `No command was run` and a note about Git Bash | `"shell": "bash"` is set and Git for Windows is not installed | install [Git for Windows](https://gitforwindows.org), or set `"shell": "powershell"`. See [The shell commands run in](permissions.md#the-shell-commands-run-in) |
| `No command was run` and a note about PowerShell | `"shell": "powershell"` is set and no PowerShell is on the `PATH` | install PowerShell, or set `LOCUS_CODE_POWERSHELL` to the full path of `pwsh` |
| A command that only reads is asked about | it is handed a variable other than the everyday ones (`HOME`, `PATH` and the like); or a program whose arguments decide what it does, such as `find`, `sort` or `git`, is handed a variable or an unquoted file-name pattern | answer it, or quote the pattern: `find . -name '*.py'`. See [Modes](permissions.md#modes) |
| A PowerShell command that only reads is asked about | the line has parentheses, braces, a backtick or a character outside ASCII, so the check does not vouch for it; or it reads a variable of the environment outside the everyday ones or the `Env:` drive, or only writes out a value | answer it, or write the command plainly. See [The shell commands run in](permissions.md#the-shell-commands-run-in) |
| With the sandbox on, every PowerShell command is refused | the sandbox confines `sh`, not PowerShell | set `"shell": "bash"`, or turn the sandbox off for that project |
| Automatic mode asks about a command | the second look held it: the answer says why | answer it, or state what you want in `autoMode.rules`. See [The check on automatic mode](auto-mode.md) |
| A file change is refused with "changed since you last read it" | another session, or you, changed the file meanwhile | nothing: the agent reads the file again and retries |

## The interface

| What you see | What to do |
|---|---|
| Shift+Enter does not start a new line | use Alt+Enter, Ctrl+J, or a backslash followed by Enter |
| On Windows, the prompt and the marks show as boxes or question marks | the classic console window draws with a font that lacks those characters. Start Locus Code in Windows Terminal, which Windows 11 opens by default |
| On Windows, Ctrl+C in a `locus -p` run is followed by `Terminate batch job (Y/N)?` | Windows asks this of every command file, and `locus` is one there (`locus.cmd`). Answer `Y` |
| The corner under a result or the marks before the mode in the status row show as boxes | no font the terminal can use has those characters, and the interface could not tell: over SSH and under WSL the fonts are another machine's. `LOCUS_CODE_GLYPHS=common` draws them with characters common fonts have |
| Colours are hard to read | `LOCUS_CODE_THEME=light` or `dark` when the terminal's background is guessed wrong; `NO_COLOR=1` turns colour off |
| Ctrl+V does not paste a picture | the terminal keeps Ctrl+V for itself: use Alt+V, or drag the file into the terminal |
| The model is not sent a picture | the model cannot see pictures. `/model` marks the ones that can with `vision` |
| `/cost` or `/status` says `no price is known for this model` | the model has no list price in Locus Code, as with models served by OCI Generative AI. Set what you pay under [`prices`](models.md#cost) |
| A session says it is open in another Locus Code | two programs writing one conversation overwrite each other. Use `/fork` for a second line of work |

## A turn that stops by itself

| What you see | Cause | What to do |
|---|---|---|
| `Stopped at the step limit` | the turn made 250 model calls, the most one turn may make | say "continue": the next turn takes up where this one stopped |
| `Out of context` | the conversation no longer fits the model's context window | `/compact`, or `/clear` for a new session |
| `Stopped at the spending limit` | the session reached its [spending limit](models.md#a-spending-limit) while the turn was at work | `/budget +2` allows two dollars more and `/budget off` lifts the limit; then say "continue" |
| `The spending limit is reached` | a turn was not run, because the session is at its limit, or because the limit is in dollars and the model has no price | as above; for a model without a price, set it under [`prices`](models.md#cost) or limit tokens with `/budget 500k tokens` |
| `The audit log cannot be signed` | the settings name a signing key that is missing, that others on the machine can read, or that is not an Ed25519 key in PEM form; no turn runs | put the key right (`chmod 600` for one others can read), or take `audit.signingKey` out of the settings. See [Sign the log](audit.md#sign-the-log) |
| `The spending limit cannot be read` | `LOCUS_CODE_BUDGET` holds something that is not a limit, so nothing runs | set it to an amount (`5`), a number of tokens (`500k tokens`) or `off`, or unset it |
| `The model was going in circles` | its last 16 tool calls repeated earlier ones and returned the same results | say what to do next; a different instruction breaks the circle |
| `The turn failed` | the provider or the engine returned an error, shown under the notice. A rejected key, a quota that is used up and a request the provider does not accept are not tried again | send the message again; for a sign-in error, see [Signing in](#signing-in) |
| `<model> did not answer` | the provider of that model was overloaded, limited the rate, returned an error, did not start in time, rejected the sign-in or refused the request, and [`fallback`](models.md#when-the-model-does-not-answer) names another model. A refusal is quoted in the provider's words, as in `Proxy model is not enabled in this region.` for a model OCI does not serve there | nothing: the next model was asked. For a rejected sign-in, see [Signing in](#signing-in); for a model the region does not serve, choose another model or region |
| `<model> is left out for now` | it failed three times within a minute | nothing: it is tried again in half a minute |
| `The model call failed; retrying in ...` | the provider answered with a rate limit (HTTP 429), was overloaded, returned a server error, or did not answer in time | nothing: the call is made again after the wait shown, a few times. When every try fails, the turn fails with the last reason |
| `Conversation compacted` | the conversation neared the limit, and its older turns were summarized | nothing: the work goes on. See [Long conversations](context.md) |
| `The message is too long` | one message, with the files it mentions, is more than three quarters of the model's context window | send a smaller part, or put the content in a file and ask about that file |
| `This session is not being saved` | the session's folder cannot be written | the conversation goes on, but may not be there to resume. Free space, or set `LOCUS_CODE_HOME` to a folder you can write to |

A turn you stop with Esc ends where it is: what was done stays done, and
`/rewind` takes file changes back.

## Slow or long sessions

- **The context fills up.** The status row shows how full it is. `/compact`
  summarizes the conversation so far, and `/clear` starts a new session when
  the task has changed.
- **A long conversation costs more per turn.** Everything said so far is
  sent with each request. `/cost` shows what the session has cost.
- **Many MCP tools.** Their descriptions are sent with every request. Above
  12 they are loaded on demand; see [Many tools](mcp.md#many-tools).
- **A subagent for a wide search.** What it reads stays out of the main
  conversation. See [Subagents](subagents.md).

## Debug logs

```bash
locus --debug
```

With `--debug`, the interface writes one file per run,
`~/.locus/logs/client-<process id>.log`: the messages between the engine and
the interface, and what the engine logs.

| You want | Run |
|---|---|
| The messages, and the engine's warnings and errors | `locus --debug` |
| The engine's full log as well | `LOCUS_CODE_LOG=DEBUG locus --debug` |
| The engine's full log of one prompt, on standard error | `locus -p "..." --debug` |
| Another level for one prompt | `LOCUS_CODE_LOG=INFO locus -p "..."` |

Without `--debug` the interface keeps no log, whatever `LOCUS_CODE_LOG` says.

## Report a problem

Open an issue at [github.com/oracle/locus](https://github.com/oracle/locus/issues)
with the output of `locus doctor`, what you ran and what happened. Leave keys
and account identifiers out of what you paste.
