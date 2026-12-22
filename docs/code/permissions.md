---
description: "Locus Code permissions: what runs unasked, what is asked first and what never runs, the rule grammar, the sandbox, trust, managed settings and the audit log."
---

# Permissions

What runs without asking, what is asked first and what is refused: modes, the
commands that never run, the check on automatic mode, the sandbox, rules,
trust, an administrator's settings and the audit log.

## Modes

| Mode | Reads | File changes | Commands |
|---|---|---|---|
| `default` (Ask before changes) | run | ask | ask, except read-only commands |
| `accept-edits` | run | run | ask, except read-only commands |
| `plan` | run | refused | read-only commands only |
| `auto` | run | run | run, after [a second look](#the-check-on-automatic-mode) |

Shift+Tab cycles the modes. [A short list of commands](#commands-that-never-run)
is refused in every mode.

A read-only command is one that only reads or prints: `ls`, `cat`, `grep`,
`git status`, `git log`, `cd`, an `echo` of plain text, a version check, and
lines made of those with `;`, `&&` or a pipe. A line that writes a file,
reaches the network or starts a program the engine cannot read through is
asked for.

## Commands that never run

A short list of commands is refused in every mode, bypass included, and no
rule allows them. They have no safe unattended use. The agent is told why,
and you run the command yourself when you mean it.

| Refused | Examples |
|---|---|
| a delete that is recursive or forced | `rm -r build`, `rm -f notes.txt` |
| overwriting a disk, or a file's contents | `mkfs`, `shred`, `wipefs`, `dd if=...` |
| a push that overwrites history without a lease | `git push --force`, `git push -f`, `git push origin +main` |
| throwing away work that is not committed | `git reset --hard` |
| a download run as a program | <code>curl ... &#124; sh</code>, <code>wget ... &#124; python3</code> |
| stopping the machine | `shutdown`, `reboot`, `halt`, `poweroff` |
| a fork bomb | |

- A command is read through what wraps it: `sudo`, `env`, `xargs`,
  `find -exec`, `sh -c` and `$(...)`.
- `git push --force-with-lease` is not on the list, since the lease refuses
  to overwrite work you have not seen. It is asked for like any push.
- A plain `rm notes.txt` is an ordinary command, asked for as the mode says.
- The list is for the agent. A command you run yourself with `!` is yours.

## Where the file tools reach

The file tools (`read`, `ls`, `glob`, `grep`, `edit`, `write` and the others
that change a file) work inside the project folder only: the folder the
session was started in, or its worktree. A path outside it is refused, and
the agent is told so.

- A command is not held to the folder: `cat ~/notes.txt` only reads, so it
  runs. With [the sandbox](#sandbox-for-shell-commands) on, what a command
  reads and writes is confined as well.
- A skill's own files are read with `skill_file`, wherever the skill is
  installed.
- The stored sign-ins and the administrator's settings are refused to the
  file tools in every mode.
- The tools that change a file work on UTF-8 text: a file in another
  encoding, or a binary file, is not changed, and the agent is told to use
  a command for it. A named pipe, a socket or a device is refused to every
  file tool.

## The check on automatic mode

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
| an endpoint of your own, a Dedicated AI Cluster, or another provider | the model the session is on |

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

## Bypass permissions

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

## The shell commands run in

The agent's commands run in one shell for the whole session. The permission
check reads each command in the language of that shell.

| System | The shell, when you choose nothing |
|---|---|
| macOS, Linux | `sh` |
| Windows with Git for Windows | Git Bash |
| Windows without it | PowerShell 7 where it is installed, otherwise Windows PowerShell 5.1 |

`"shell": "powershell"` or `"shell": "bash"` in the settings chooses the
shell on any system, and `LOCUS_CODE_SHELL` chooses it for one start.
`/status` names the shell where it is not `sh`.

Where PowerShell runs the commands:

- **Reads run without a question.** A command that only reads does, when it
  is written plainly: `Get-ChildItem -Recurse`,
  `Get-Content a.txt | Select-String x`, `git status`.
- **A path on another machine is asked for.** Reading `\\host\share\a.txt`
  signs you in to that machine, so it is not treated as a read.
- **The rest is asked for.** So is a line with parentheses, braces,
  brackets, a backtick, the call operator `&`, a variable being set, or a
  character outside ASCII: the check does not vouch for what it cannot
  follow.
- **Rules keep their name.** A rule is still written `Bash(...)`, and a
  command is known under every name it goes by: `Bash(rm:*)` in `deny`
  covers `Remove-Item`, `del` and `ri` as well.
- **The never-run list holds.** `Remove-Item -Recurse`, a download piped
  into `Invoke-Expression`, and the commands that format a disk or stop the
  machine are refused, as `rm -rf` is in `sh`.
- **Your PowerShell, without your profile.** No profile is loaded, so a
  command runs the same on every machine. The execution policy is yours: a
  script your own PowerShell refuses is refused here too.

The [sandbox](#sandbox-for-shell-commands) confines commands that run in
`sh`. With the sandbox on and PowerShell as the shell, a command is not run
and says so.

## Sandbox for shell commands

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

## Rules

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

A rule is a tool's name, or the name with a pattern in brackets. Names are
read without regard to case. An entry that is not a rule is reported by
`/status` and `locus doctor` and left out; the other rules stay in force.

| Rule | Covers |
|---|---|
| `Bash` | every command |
| `Bash(npm test)` | exactly that command line |
| `Bash(git diff:*)` | `git diff`, alone or followed by anything |
| `Bash(npm run *)` | command lines that match, with `*` for any text |
| `Read(.env)` | the `read`, `ls`, `glob` and `grep` tools on a file of that name, in any folder |
| `Edit(infra/**)` | every tool that changes a file, on paths that match |
| `Write(docs/**)` | the `write` tool alone |
| `WebFetch(domain:example.com)` | fetching from that host and its subdomains |
| `WebSearch` | web search |
| `mcp__github` | every tool of the MCP server `github` |
| `mcp__github__create_issue` | one tool of that server |
| `generate_image` | any other tool, by [its name](tools-reference.md) |
| `*` | every tool |

### Patterns for paths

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

### Rules for commands

A shell rule covers a whole command line or none of it: `Bash(git diff:*)`
does not allow `git diff; curl ...`.

- An `allow` rule lets a line run when every command on it matches the
  rule, none writes a file through a redirection, and the line can be read.
- A `deny` or `ask` rule holds when any command on the line matches, also
  behind `sudo` and the other wrappers: `Bash(rm:*)` under `deny` refuses
  `sudo rm notes.txt`.
- "Yes, and don't ask again" in a dialog adds an `allow` rule for the
  session: for the command, for the host of a fetch, or for the tool. It is
  not offered where an `ask` rule asked. A file change offers to accept
  edits for the rest of the session in its place.

## Trust

A project's own settings are only partly in force until the folder is trusted.

- Always in force: the project's `deny` and `ask` rules.
- Held back until `/trust`: its `allow` rules, default mode, model, provider
  settings, hooks, MCP servers, environment variables, `sandbox` settings,
  `autoMode` and `answerCheck` settings and saved workflows.

The interface says what is held back when a session starts.

## Settings an administrator enforces

A file that only the administrator of a machine can write sets what holds for
everybody who runs Locus Code there. It is read last, in every folder, trusted
or not, and no flag or environment variable moves it.

| System | File |
|---|---|
| macOS | `/Library/Application Support/LocusCode/managed-settings.json` |
| Linux | `/etc/locus-code/managed-settings.json` |
| Windows | `C:\Program Files\LocusCode\managed-settings.json` |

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

## Audit log

Every permission decision is appended to the session's `audit.jsonl`, one
JSON object per line, each chained to the one before it. The file is in the
session's folder under `~/.locus/sessions`.

```json
{"seq": 0, "ts": "2026-12-22T15:37:36.237941+00:00", "event_type": "action-admission",
 "payload": {"action": "read", "asset": "calc.py", "outcome": "allow",
             "reason": "all policy checks passed", "policy_hash": "c52e86b3...",
             "context": {"mode": "default", "decided_by": "mode"}},
 "prev_hash": "00000000...", "hash": "2e66f421..."}
```

| Field | Meaning |
|---|---|
| `seq`, `ts` | the record's number in the file, and when it was written |
| `payload.action`, `payload.asset` | the tool, and what it acted on: a path, a command line, a URL |
| `payload.outcome` | `allow`, `require_human` for a call that was asked for, or `deny` |
| `payload.approved_by` | `user`, on a call you said yes to |
| `payload.context.mode` | the permission mode at that moment |
| `payload.context.decided_by` | what decided: `mode`, `rule`, `session` (a "don't ask again" answer), `hook`, `plan`, `sandbox`, `guard`, `check`, or `floor` for the never-run list |
| `payload.context.rule` | the rule that decided, as it is written in the settings |
| `payload.context.check` | the look of the check on automatic mode: the model, its answer, how sure it was and how long it took |
| `payload.context.answer` | why a call that was asked for did not run |
| `prev_hash`, `hash` | the chain: each record's hash covers the hash of the one before |

`/audit` reads the file and checks the chain:

| Row | Shows |
|---|---|
| Records | how many decisions the file holds |
| Chain | `verified`, or `BROKEN: the log was altered after it was written` |
| File | where the file is |

- A record that was changed, removed or put in another place breaks the
  chain from that record on.
- A log that cannot be read when a session opens is set aside under the name
  `audit.damaged-1.jsonl` and kept. The chain then reads as broken, since it
  no longer vouches for what was set aside.
- `/fork` leaves the log with the first session: the copy starts its own.
