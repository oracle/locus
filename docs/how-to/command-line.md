---
title: The locus command
description: "Every subcommand of the locus command line, from run, resume and approvals to serve, mcp, eval and deploy, with its actions and exit codes."
---

# The `locus` command

The `locus` command runs an agent, decides what it is waiting on and checks
its record. It installs with the package; `locus --help` prints this table's
first column and `locus <command> --help` the options of one command.

`AGENT`, where a command takes one, is `module:attr` or `path/to/file.py:attr`,
naming an `Agent` or a zero-argument function that returns one:

```bash
locus run app.py:agent "refund order 4821" --thread t1
locus approvals --store approvals.json list
locus resume app.py:agent --thread t1 --answer approved --perform
locus serve app.py:agent --port 8000
```

## Commands

{{ locus_cli_reference }}

## Locus Code on the same command

[Locus Code](https://github.com/oracle/locus/tree/main/locus-code), the coding
agent for the terminal built on the SDK, answers to the same `locus` command
once it is installed: in the same Python environment, or anywhere else on the
machine, where its own installer puts a `locus-code` command on the `PATH`.

| You type | What runs |
|---|---|
| `locus run`, `locus serve`, `locus eval` and the other commands above | the SDK |
| `locus`, `locus "a prompt"`, `locus -p "..."`, any other line | Locus Code |
| `locus code ...` | Locus Code, whatever follows |

Without Locus Code installed, `locus` is the SDK's command alone, and a line
that names no command is a usage error.

In a project's environment that holds the SDK and not Locus Code, `locus`
looks for the `locus-code` command and starts it with the line as typed.
Only that name is looked for: a mistyped subcommand is still a usage error
where Locus Code is not installed.

## Exit codes

| Code | Meaning |
|---|---|
| `0` | Success |
| `1` | A check or a decision failed: a gate did not pass, a verification found a problem, an approval was rejected |
| `2` | Usage error |
| `3` | The run is paused, waiting for a person; `locus resume` continues it |

## See also

- [Quickstart](quickstart.md): the first install and a first run.
- [First controlled action](first-controlled-action.md): the hold, the approval and the resume, end to end.
- [Build it with Codex](codex.md): `locus codex` and the Locus skill.
- [Deploy to OCI](deploy-oci.md): `locus deploy` from `init` to `destroy`.
