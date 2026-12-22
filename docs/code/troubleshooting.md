---
description: "Fix common Locus Code problems: the install check with locus doctor, sign-in and model errors, settings that are not applied, refused calls, and debug logs."
---

# Troubleshooting

Start with the check of the install. It prints one line per thing a session
needs, and marks what is missing with `FAIL`:

```bash
locus doctor
```

Inside a session, `/status` shows the facts of that session: the model, the
mode, the tools, the skills, and every problem found when it started.

## Starting

| What you see | Cause | What to do |
|---|---|---|
| `No model is connected yet` | nothing is signed in and no model is named | `locus login`, or name a model with `--model`. `--model demo:coder` tries the interface without a model |
| `'...' is not a model string` | the model is written without its provider | write it as `provider:model`, for example `oci:openai.gpt-5.5` |
| On Windows, `which loses keys in a Windows console` | the Node.js on the `PATH` is older than 22.17, or is 23, 24.0 or 24.1: in a Windows console those hand Shift+Tab over as Tab and drop a paste | install Node.js 22.17 or newer, or 24.2 or newer, or point `LOCUS_CODE_NODE` at its binary. `locus -p` works without it. The one-line install is not affected: it carries its own Node.js |
| `Node.js 22 or newer is needed` | the interface needs Node.js, and none or an older one is on the `PATH` | install Node.js 22 or newer, or point `LOCUS_CODE_NODE` at its binary. `locus -p` works without Node.js |
| `locus` prints the Locus SDK's usage, asks for a subcommand, or answers `invalid choice: 'code'` | a Python environment with a `locus-sdk` before 6.11.2 is active, and its own `locus` comes first on the `PATH` | type `locus-code`, which is Locus Code on every install, or upgrade `locus-sdk` in that environment. See [One command, shared with the SDK](install.md#one-command-shared-with-the-sdk) |
| A prompt is answered with an error of the Locus SDK | the prompt was typed without quotes, and its first word is one of the SDK's subcommands: `a2a`, `approvals`, `audit`, `codex`, `deploy`, `eval`, `mcp`, `policy`, `resume`, `run`, `serve` | put the prompt in quotes, as in `locus "run the tests"`, or write `locus code run the tests` |
| `locus: command not found` after installing | `~/.local/bin` is not on the `PATH` | add the line the installer printed to your shell's startup file, and open a new terminal |
| On Windows, `locus` is not recognized after installing | the window was open before the install, or `LOCUS_CODE_NO_MODIFY_PATH` was set | open a new terminal. If it is still not found, add `%LOCALAPPDATA%\Programs\locus-code\bin` to your `PATH` |
| On Windows, the installer says the folder is too deep | Windows stops at paths of 260 characters, and Locus Code does not fit under the folder it was given | name a shorter folder with `LOCUS_CODE_PREFIX`, for example `C:\locus-code` |
| On Windows, the installer says Locus Code is running | a session is open from the copy being replaced or removed | close the sessions of Locus Code and run the installer again |
| `cannot write to ...` with a note about sessions | the home folder for Locus Code cannot be written | set `LOCUS_CODE_HOME` to a folder you can write to |
| `The administrator's settings cannot be used` | the machine's managed settings file has an error | nothing runs until the file is corrected; the message names the file and the error |

## Signing in

| What you see | What to do |
|---|---|
| The provider rejects the key | a key is tried before it is stored, so one that is rejected is not kept. Check the key and sign in again with `locus login <provider>` |
| A session on OCI Generative AI stops with a sign-in error | the Oracle Cloud session has run out. Run the command the message names to sign in again, then send the message once more |
| A stored key seems to be ignored | a key in the environment, such as `ANTHROPIC_API_KEY`, is used in place of the stored one for the same provider. `locus login --status` says where each sign-in comes from |
| The wrong provider is used for a new session | name the model: `--model`, `LOCUS_CODE_MODEL`, or `"model"` in the settings |
| `locus login` shows numbered lines, not a dialog | the terminal cannot draw one: it is under 41 columns wide, `TERM` is `dumb`, or the locale is not UTF-8. Type the number of a choice, or set `LANG` to a UTF-8 locale such as `en_US.UTF-8` |

## Settings that are not applied

| What you see | What to check |
|---|---|
| A project's hooks, MCP servers, allow rules or model are not in force | the folder is not trusted: the session says what is held back when it starts. `/trust` puts it in force |
| `not valid JSON` in `locus doctor` or `/status` | the file named in the message; the line number is given. A file with an error is left out whole |
| A setting in your file has no effect | a later file sets the same key (see [Settings files](settings.md#settings-files)), or the administrator's file fixes it |
| `allowedModels`, `managedRulesOnly` or `disableModes` is reported and not used | those keys count only in the administrator's file |
| A skill, a subagent type or a command of your own does not show up | [Skills](skills.md#when-a-skill-is-not-used), [Subagents](subagents.md#when-a-type-does-not-show-up), [Commands of your own](commands.md#commands-of-your-own) |

## Calls that are refused

| What you see | Cause | What to do |
|---|---|---|
| `Needs approval` in a run with `-p` | a run without the interface cannot ask, so a call that would be asked for is refused | choose `--mode accept-edits` or `--mode auto`, or add `allow` rules |
| A call is refused in every mode | a `deny` rule matches it, or it is on the list of commands that never run unattended | the refusal names the rule. Remove the rule if it is yours and wrong |
| A command fails inside the sandbox | it needs the network, or a folder outside the project | allow the host or the folder in the `sandbox` settings, or list the command under `excluded`. See [Sandbox for shell commands](permissions.md#sandbox-for-shell-commands) |
| On Windows, `No command was run` and a note about Git Bash | `"shell": "bash"` is set and Git for Windows is not installed | install [Git for Windows](https://gitforwindows.org), or set `"shell": "powershell"`. See [The shell commands run in](permissions.md#the-shell-commands-run-in) |
| `No command was run` and a note about PowerShell | `"shell": "powershell"` is set and no PowerShell is on the `PATH` | install PowerShell, or set `LOCUS_CODE_POWERSHELL` to the full path of `pwsh` |
| A PowerShell command that only reads is asked about | the line has parentheses, braces, a backtick or a character outside ASCII, so the check does not vouch for it | answer it, or write the command plainly. See [The shell commands run in](permissions.md#the-shell-commands-run-in) |
| With the sandbox on, every PowerShell command is refused | the sandbox confines `sh`, not PowerShell | set `"shell": "bash"`, or turn the sandbox off for that project |
| Automatic mode asks about a command | the second look held it: the answer says why | answer it, or state what you want in `autoMode.rules`. See [The check on automatic mode](permissions.md#the-check-on-automatic-mode) |
| A file change is refused with "changed since you last read it" | another session, or you, changed the file meanwhile | nothing: the agent reads the file again and retries |

## The interface

| What you see | What to do |
|---|---|
| Shift+Enter does not start a new line | use Alt+Enter, Ctrl+J, or a backslash followed by Enter |
| On Windows, the prompt and the marks show as boxes or question marks | the classic console window draws with a font that lacks those characters. Start Locus Code in Windows Terminal, which Windows 11 opens by default |
| On Windows, Ctrl+C in a `locus -p` run is followed by `Terminate batch job (Y/N)?` | Windows asks this of every command file, and `locus` is one there (`locus.cmd`). Answer `Y` |
| Colours are hard to read | `LOCUS_CODE_THEME=light` or `dark` when the terminal's background is guessed wrong; `NO_COLOR=1` turns colour off |
| Ctrl+V does not paste a picture | the terminal keeps Ctrl+V for itself: use Alt+V, or drag the file into the terminal |
| The model is not sent a picture | the model cannot see pictures. `/model` marks the ones that can with `vision` |
| The cost shows as not reported | the model has no list price in Locus Code, as with models served by OCI Generative AI. Set what you pay under [`prices`](models.md#cost) |
| A session says it is open in another Locus Code | two programs writing one conversation overwrite each other. Use `/fork` for a second line of work |

## A turn that stops by itself

| What you see | Cause | What to do |
|---|---|---|
| `Stopped at the step limit` | the turn made 250 model calls, the most one turn may make | say "continue": the next turn takes up where this one stopped |
| `Out of context` | the conversation no longer fits the model's context window | `/compact`, or `/clear` for a new session |
| `The model was going in circles` | its last 16 tool calls repeated earlier ones and returned the same results | say what to do next; a different instruction breaks the circle |
| `The turn failed` | the provider or the engine returned an error, shown under the notice | send the message again; for a sign-in error, see [Signing in](#signing-in) |
| `The model call failed; retrying in ...` | the provider refused or dropped one call | nothing: the call is made again after the wait shown |
| `Conversation compacted` | the conversation neared the limit, and its older turns were summarized | nothing: the work goes on. See [Long conversations](interface.md#long-conversations) |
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

With `--debug`, the engine's log and the messages between the engine and
the interface are written to `~/.locus/logs`. With `-p` the engine's log goes
to standard error. `LOCUS_CODE_LOG=DEBUG` sets the level without the option.

## Report a problem

Open an issue at [github.com/oracle/locus](https://github.com/oracle/locus/issues)
with the output of `locus doctor`, what you ran and what happened. Leave keys
and account identifiers out of what you paste.
