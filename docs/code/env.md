---
description: "Every environment variable Locus Code reads: for a session, for the interface, for model providers and for the installers, with what each one sets."
---

# Environment variables

Every environment variable Locus Code reads. A variable holds for one start;
what should hold every time belongs in a [settings file](settings.md), whose
`env` key also sets variables for a session.

## A session

| Variable | Effect |
|---|---|
| `LOCUS_CODE_MODEL` | the model to use when `--model` is not given |
| `LOCUS_CODE_EFFORT` | the effort level to start at when `--effort` is not given |
| `LOCUS_CODE_SERVE_TOKEN` | the token clients of `locus acp --port` have to send, in place of one made when the engine starts. See [An engine that is already running](editors.md#an-engine-that-is-already-running) |
| `LOCUS_CODE_SERVE_LINGER` | with `locus acp --port`: how many seconds a turn goes on after its client went, waiting for one to come back (`120`); `0` ends it with the connection |
| `LOCUS_CODE_WORKSPACE` | the [workspace somewhere else](remote.md) to work on when `--workspace` is not given: an `ssh://` or `openshell://` address |
| `LOCUS_CODE_BUDGET` | the [spending limit](models.md#a-spending-limit) of the session, as `--budget` takes it: `5`, `500k tokens` or `off`. A value that is not a limit runs nothing |
| `LOCUS_CODE_HOME` | where settings and sessions are kept, instead of `~/.locus` |
| `LOCUS_CODE_TRUST` | `1` trusts the folder for this run, without recording it |
| `LOCUS_CODE_SHELL` | `bash` or `powershell`: the shell the agent's commands run in, for this start. It comes before `"shell"` in the settings |
| `LOCUS_CODE_POWERSHELL` | the full path of the PowerShell to use, when it is not on `PATH` |
| `LOCUS_CODE_GIT_BASH` | on Windows, the full path of the `bash.exe` of Git for Windows, when it is not where its installer puts it |
| `LOCUS_CODE_COMMAND` | set by Locus Code itself: it hands a command to the shell in this variable, and the shell removes it before the command runs. Setting it does nothing |
| `LOCUS_CODE_LOG` | the level of the engine's log: `DEBUG`, `INFO`, `WARNING` or `ERROR`. With `-p` the log goes to standard error, at `ERROR` when unset. In the interface it is kept only with `--debug`, at `WARNING` when unset. See [Debug logs](troubleshooting.md#debug-logs) |
| `LOCUS_CODE_EDIT_TOOLS` | the editing tools the model is given: `replace`, `patch` or `both` |
| `LOCUS_NO_UPDATE_CHECK` | `1` stops Locus Code and the SDK from looking for a newer release. It is off in CI already |
| `LOCUS_CODE_OFFLINE` | `1` keeps the Locus documentation to the guide shipped with the SDK |
| `LOCUS_CODE_NO_SANDBOX` | `1` leaves programs that call tools without their sandbox, so `run_code` is offered only with `"programs": {"unconfined": true}` |
| `LOCUS_CODE_IN_SANDBOX` | `1` says the session runs in a container made for it, which lets an administrator account use the bypass-permissions mode |
| `LOCUS_CODE_DEMO_DELAY` | seconds the stand-in model `demo:coder` waits between pieces of text; `0` for a script |

Without `LOCUS_CODE_EDIT_TOOLS` the choice follows the model: models that
write patches well get both sets, the others get the replace set.

## The interface

| Variable | Effect |
|---|---|
| `LOCUS_CODE_NODE` | the `node` binary that runs the interface |
| `LOCUS_CODE_CLIENT` | the built interface to run, a `cli.js`, in place of the one in the package |
| `LOCUS_CODE_THEME` | `light` or `dark`, when the terminal's background is guessed wrong |
| `LOCUS_CODE_GLYPHS` | `common` draws the result corner and the mode marks with characters common fonts have, `full` with the marks themselves; unset, fontconfig is asked on Linux and BSD which of them a font draws |
| `NO_COLOR` | any value turns colour and text styling off |

## Model providers

| Variable | Effect |
|---|---|
| `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` and the other providers' key variables | a key in the environment is used in place of the stored sign-in for the same provider |
| `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN` and the key variable of every other provider that can be connected, such as `OPENROUTER_API_KEY` or `GEMINI_API_KEY` | not passed on to the commands the agent runs or to a language server; `env` in the settings passes one on purpose |
| `OCI_PROFILE`, `LOCUS_OCI_PROFILE` | the Oracle Cloud profile to use; with one set, a session can start on OCI Generative AI without a stored sign-in. `LOCUS_OCI_PROFILE` is read first |
| `OCI_REGION`, `LOCUS_OCI_REGION` | the region that serves the models. `LOCUS_OCI_REGION` is read first |
| `OCI_COMPARTMENT_ID` | the compartment the calls are made in; without it, the profile's tenancy |
| `OCI_AUTH_TYPE` | `security_token` for a profile that signs in through the browser; `api_key` when unset |
| `OCI_CONFIG_FILE` | the OCI configuration file `locus login oci` reads, in place of `~/.oci/config` |

## Installing

The installer's variables (`LOCUS_CODE_VERSION`, `LOCUS_CODE_PREFIX`,
`LOCUS_CODE_BIN`, `LOCUS_CODE_DOWNLOADS`, `LOCUS_CODE_NO_MODIFY_PATH`,
`LOCUS_CODE_INSTALL_SH`) and the npm package's (`LOCUS_CODE_PYTHON`,
`LOCUS_CODE_ENGINE`) are on the [Install](install.md) page.
