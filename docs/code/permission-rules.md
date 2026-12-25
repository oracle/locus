---
description: "Permission rules in Locus Code: the grammar of allow, ask and deny rules, patterns for paths, rules for commands, and what a rule does not cover."
---

# Permission rules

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

## The grammar

A rule is a tool's name, or the name with a pattern in brackets. Names are
read without regard to case.

- An entry that cannot be read as a rule, such as `Bash(git diff` without
  its closing bracket, is left out; the other rules stay in force. `/status`
  reports it, and the interface and an editor show a notice when the session
  starts. `locus doctor` and a run with `-p` do not report it.
- A tool's name is not checked: `Reed(.env)` is accepted and matches nothing.
  After you change `deny` rules, make a call you expect to be refused and see
  that it is.

| Rule | Covers |
|---|---|
| `Bash` | every command |
| `Bash(npm test)` | exactly that command line |
| `Bash(git diff:*)` | `git diff`, alone or followed by anything |
| `Bash(npm run *)` | command lines that match, with `*` for any text |
| `Read(.env)` | the `read`, `ls`, `glob` and `grep` tools, and `zoom_image` and `lsp`, on a file of that name, in any folder |
| `Edit(infra/**)` | every tool that changes a file, on paths that match |
| `Write(docs/**)` | the `write` tool alone |
| `WebFetch(domain:example.com)` | fetching from that host and its subdomains |
| `WebSearch` | web search |
| `mcp__github` | every tool of the MCP server `github` |
| `mcp__github__create_issue` | one tool of that server |
| `generate_image` | any other tool, by [its name](tools-reference.md) |
| `*` | every tool |

## Patterns for paths

| Pattern | Where it is anchored |
|---|---|
| `.env`, `*.pem` (no slash) | a file of that name in any folder |
| `infra/**`, `./infra/**`, `/infra/**` | under the project folder |
| `~/notes/**` | under your home folder |
| `//etc/hosts` | an absolute path |

- `*` and `?` stay within one folder; `**` crosses folders. `infra/**`
  covers the folder itself and everything below it.
- A path is weighed under every name it has: as written, with symbolic links
  followed, and without regard to case on a file system that ignores case. A
  `deny` under any of them refuses.
- A `deny` or `ask` rule for `Read` also holds for changing the file, since a
  change is shown as a diff of its text.
- A search does not show lines from a file a `Read` rule keeps closed. A
  search whose every hit was in such a file reads like one with no hit.

## Rules for commands

A shell rule covers a whole command line or none of it: `Bash(git diff:*)`
does not allow `git diff; curl ...`.

- An `allow` rule lets a line run when every command on it matches the
  rule, none writes a file through a redirection, and the line can be read.
- A `deny` or `ask` rule holds when any command on the line matches, also
  behind `sudo` and the other wrappers: `Bash(rm:*)` under `deny` refuses
  `sudo rm notes.txt`.
- Two `allow` rules do not add up on one line. With `Bash(git diff:*)` and
  `Bash(npm test)`, `git diff && npm test` is asked for: one rule has to
  match every command on the line.
- The same rules are read against text the agent types into a background
  command with `write_stdin`. A typed line no `allow` rule covers is asked
  for as the mode says for a command.

"Yes, and don't ask again" in a dialog adds an `allow` rule for the session,
and the dialog names what it covers:

| The call | What the answer covers |
|---|---|
| a command of `git`, `npm`, `docker` or another program with subcommands | the program and its subcommand: after `npm test`, every `npm test ...` line; after `npm run build`, every `npm run build ...` line |
| a command of any other program | the program with any arguments: after `mkdir x`, every `mkdir ...` line |
| a program that runs whatever it is given (`rm`, `python3`, `curl`, `sh` and the like), or a line with several commands | that exact line only |
| a subcommand that runs whatever follows it, where the next word does not name one tool: `npm exec` alone, `npm exec sh build.sh`, `docker run ...`, `docker exec ...` | that exact line only |
| a fetch | the host and the names under it |
| another tool | the tool |

It is not offered where an `ask` rule asked. A file change offers to accept
edits for the rest of the session in its place.

Neither answer is offered for a call that is
[asked each time](working.md#asked-each-time).

## What a rule does not cover

A rule names a tool, or a program on a command line. It does not follow a
file or a host through another tool.

| Rule | Does not stop |
|---|---|
| `Read(.env)` in `deny` | a command that reads the file: `cat .env`, `grep KEY .env`. These are read-only commands and run without a question in every mode, `plan` included |
| `Edit(infra/**)` in `deny` or `ask` | a command that writes there: `sed -i`, `echo x > infra/a.tf` |
| `WebFetch(domain:example.com)` in `deny` | a command that reaches the host: `curl https://example.com` |
| `Bash(rm:*)` in `deny` | another program that deletes: `unlink`, `git rm`, a script |

To keep a file from commands as well, turn on
[the sandbox](sandbox.md) and name the path in `denyRead`.
Where commands are not confined, a `Read` rule protects against the file
tools only.

## Where rules are written

| File | Whose rules |
|---|---|
| `~/.locus/settings.json` | yours, in every project |
| `.locus/settings.json` | the project's, shared with the team |
| `.locus/settings.local.json` | yours in this project |
| the administrator's file | everybody's on the machine |

- The rules of every file are added together. A `deny` or `ask` rule holds
  whoever wrote it.
- A project's `deny` and `ask` rules are in force at once. Its `allow` rules
  wait until the folder is [trusted](security.md#trust).
- A session that
  [moves into a worktree](worktrees.md#moving-a-session-that-is-already-running)
  keeps its rules, and takes only the `deny` and `ask` rules of the settings
  files there.
- With `managedRulesOnly` in [the administrator's file](administrators.md),
  the only `allow` rules are that file's.
- `/status` reports an entry that could not be read as a rule.
