---
description: "Locus Code permissions: what runs unasked, what is asked first and what never runs, the rule grammar, the sandbox, trust, managed settings and the audit log."
---

# Permissions

What runs without asking, what is asked first and what is refused: modes, the
commands that never run, the check on automatic mode, the sandbox, rules,
trust, an administrator's settings and the audit log.

## Modes

| Mode | Reads | File changes | Commands | Fetches, web search, MCP tools, other tools |
|---|---|---|---|---|
| `default` (Ask before changes) | run | ask | ask, except read-only commands | ask |
| `accept-edits` | run | run | ask, except read-only commands | ask |
| `plan` | run | refused | read-only commands only | ask; a tool that makes a picture, speech or video is refused |
| `auto` | run | run | run, after [a second look](#the-check-on-automatic-mode) | run, after a second look; a web search runs without one |

Shift+Tab cycles the modes. [A short list of commands](#commands-that-never-run)
is refused in every mode.

`plan` mode stops file changes and commands. It does not stop an MCP tool:
the tool is asked for, and runs when you approve it or an `allow` rule names
it.

A read-only command is one that only reads or prints: `ls`, `cat`, `grep`,
`git status`, `git log`, `cd`, an `echo` of plain text, a version check, and
lines made of those with `;`, `&&` or a pipe. A line that writes a file,
reaches the network or starts a program the engine cannot read through is
asked for. So is a line that names
[where the sign-ins are stored](#where-the-file-tools-reach).

## Commands that never run

A short list of commands is refused in every mode, bypass included, and no
rule allows them. They have no safe unattended use. The agent is told why,
and you run the command yourself when you mean it.

| Refused | Examples |
|---|---|
| a delete that is recursive or forced | `rm -r build`, `rm -f notes.txt` |
| formatting or wiping a disk or a file with these programs | `mkfs`, `shred`, `wipefs`, `dd if=...` |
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
- The list names commands, not effects. `truncate`, a redirection over a
  file, `git clean -f`, `git checkout -- .` and `find -delete` are ordinary
  commands, asked for as the mode says.
- The list is for the agent. A command you run yourself with `!` is yours.

## Where the file tools reach

The file tools (`read`, `ls`, `glob`, `grep`, `edit`, `write` and the others
that change a file) work inside the project folder only: the folder the
session was started in, or its worktree. A path outside it is refused, and
the agent is told so.

- A command is not held to the folder. A read-only command such as
  `cat ~/notes.txt` runs without a question, in every mode, on any file your
  account can read but the stored sign-ins. With
  [the sandbox](#sandbox-for-shell-commands) on, what a command reads and
  writes is confined as well.
- A skill's own files are read with `skill_file`, wherever the skill is
  installed.
- The stored sign-ins and the administrator's settings are refused to the
  file tools in every mode. The sign-ins are refused under any name that
  leads to them, and a search of a folder that holds them leaves them out.
- A command that names where the sign-ins are stored is asked for every
  time, in every mode: `cat ~/.locus/credentials.json`, a pattern that
  covers the file, or a search, a copy or an archive of the folder it is
  in. No rule, no hook and no "don't ask again" answers for you. With the
  sandbox on nothing is asked, because a command cannot read the stored
  sign-ins there.
- That question comes from reading the command line. A command that puts
  the name together while it runs is not recognised: the mode decides it,
  as it does any other command.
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
- **A read-only command is not looked at, whatever it reads.**
  `cat ~/.aws/credentials` only reads, so it runs in `auto` mode as in every
  mode, and what it prints goes to the model. The check sees a call that
  copies or sends such a file, not one that prints it. Keep these files from
  commands with [the sandbox](#sandbox-for-shell-commands).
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
- On macOS and Linux it is refused for `root`, unless
  `LOCUS_CODE_IN_SANDBOX=1` says the whole run is confined. On Windows an
  administrator account is not told apart.
- Still in force: the never-run list, your `deny` and `ask` rules, your
  hooks, the refusal of the stored sign-ins to the file tools, the question
  before a command that names them, the question before acting in your own
  signed-in browser, and the question before a command leaves the sandbox.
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
`sh` on macOS and Linux. With the sandbox on and PowerShell as the shell, a
command is not run and says so.

## Sandbox for shell commands

With the sandbox on, the system confines every command the agent runs. The
sandbox is tried on the machine before it is relied on.

| System | What confines a command |
|---|---|
| macOS | the system sandbox (`sandbox-exec`) |
| Linux | bubblewrap (`bwrap`), which has to be installed |
| Windows | nothing: there is no sandbox for commands, in Git Bash or in PowerShell |

On Windows, and on a Linux machine without `bwrap`, turning the sandbox on
does not confine anything: no command runs until the setting is turned off.
An administrator's file with `"sandbox": true` has that effect on every such
machine.

```json
{"sandbox": true}
```

| A command can | A command cannot |
|---|---|
| read the project and the system | read where credentials are kept (the list below) |
| write in the project folder and the temp folders | write anywhere else, or change `.locus/settings.json`, `.git/hooks` and `.git/config` |
| reach the hosts you list | reach any other host, or a service on this machine |

Closed for reading, under your home folder: `.ssh`, `.aws`, `.oci`, `.azure`,
`.kube`, `.gnupg`, `.netrc`, `.git-credentials`, `.pypirc`,
`.docker/config.json`, `.config/gcloud`, `.config/gh`, `.config/anthropic`,
`.claude`, `.codex`, `.cargo/credentials.toml`, `.gem/credentials`,
`.terraform.d`, `Library/Keychains`, and the stored sign-ins of Locus Code.

- Anything else is open until you name it in `denyRead`: a `.env` file in
  the project, `~/.npmrc`. A path without `~/` or a leading `/` is taken from
  the project folder.
- A command gets the environment `locus` was started in, inside the sandbox
  as outside it, without `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN` and
  `OPENAI_API_KEY`. Start `locus` without secrets in its environment that a
  command should not see.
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
| `"network": {"allow": ["pypi.org", "files.pythonhosted.org", "github.com", "*.github.com"]}` | the hosts a command reaches, through a proxy the engine runs. `true` opens the network, `false` closes it; it is closed when nothing is set |
| `"local": [3000, 5432]` | the ports of this machine a command reaches. `true` for all |
| `"allowWrite": ["~/.cache/uv"]` | more folders a command may write |
| `"denyRead": ["~/notes"]`, `"allowRead": ["~/.ssh/known_hosts"]` | more that is not read, and exceptions |
| `"excluded": ["docker", "git push"]` | commands that run outside, under the ordinary rules |
| `"allowUnsandboxed": false` | no command may ask to run outside |
| `"autoAllow": false` | a command that runs inside is still asked for as the mode says |

- A name covers that host alone: `pypi.org` does not cover
  `files.pythonhosted.org`. `*.github.com` covers every name under
  `github.com` and not `github.com` itself, so list both.
- The proxy carries HTTP and HTTPS for programs that read `HTTPS_PROXY` and
  `HTTP_PROXY`. A program that connects another way, such as `ssh` for
  `git@github.com:...`, reaches nothing.

`{"sandbox": true}` turns the sandbox on with every option at its default,
which is no network. A block of options turns it on only when it holds
`"enabled": true`:

```json
{
  "sandbox": {
    "enabled": true,
    "network": {"allow": ["pypi.org", "files.pythonhosted.org"]},
    "allowWrite": ["~/.cache/uv"]
  }
}
```

A block without `"enabled": true` is read and reported as no problem, and the
sandbox stays off. `/status` has a `Sandbox` line when it is on, and
`/sandbox` says so either way. A folder's `sandbox` settings are held back
until the folder is trusted.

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
- Two `allow` rules do not add up on one line. With `Bash(git diff:*)` and
  `Bash(npm test)`, `git diff && npm test` is asked for: one rule has to
  match every command on the line.

"Yes, and don't ask again" in a dialog adds an `allow` rule for the session,
and the dialog names what it covers:

| The call | What the answer covers |
|---|---|
| a command of `git`, `npm`, `docker` or another program with subcommands | the program and its subcommand: after `npm test`, every `npm test ...` line; after `npm run build`, every `npm run build ...` line |
| a command of any other program | the program with any arguments: after `mkdir x`, every `mkdir ...` line |
| a program that runs whatever it is given (`rm`, `python3`, `curl`, `sh` and the like), or a line with several commands | that exact line only |
| a fetch | the host and the names under it |
| another tool | the tool |

It is not offered where an `ask` rule asked. A file change offers to accept
edits for the rest of the session in its place.

### What a rule does not cover

A rule names a tool, or a program on a command line. It does not follow a
file or a host through another tool.

| Rule | Does not stop |
|---|---|
| `Read(.env)` in `deny` | a command that reads the file: `cat .env`, `grep KEY .env`. These are read-only commands and run without a question in every mode, `plan` included |
| `Edit(infra/**)` in `deny` or `ask` | a command that writes there: `sed -i`, `echo x > infra/a.tf` |
| `WebFetch(domain:example.com)` in `deny` | a command that reaches the host: `curl https://example.com` |
| `Bash(rm:*)` in `deny` | another program that deletes: `unlink`, `git rm`, a script |

To keep a file from commands as well, turn on
[the sandbox](#sandbox-for-shell-commands) and name the path in `denyRead`.
Where commands are not confined, a `Read` rule protects against the file
tools only.

## Trust

A project's own settings are only partly in force until the folder is trusted.

- Always in force: the project's `deny` and `ask` rules, and
  `disableBypass`.
- Held back until `/trust`: everything else in the project's two settings
  files, and its saved workflows. That is its `allow` rules, default mode,
  model, shell, provider settings, hooks, MCP servers, environment variables,
  language servers, and its `sandbox`, `autoMode`, `answerCheck`, `browser`,
  `webSearch`, `docs` and other feature settings.
- `/trust` covers the repository the folder is in, from its top folder down.
  Outside a repository it covers the folder and every folder below it.
- `LOCUS_CODE_TRUST=1` trusts the folder for one run without recording it.

The interface, and an editor, say what is held back when a session starts. A
run with `-p` does not.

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

- A setting it names replaces what every other settings file says: with
  `"sandbox": true` there, a person's `"excluded"` list is not used, and
  `/sandbox off` is refused. This holds for `sandbox`, `autoMode`,
  `answerCheck`, `memory`, `browser`, `webSearch`, `media`, `reasoning` and
  the other single settings.
- `model` and `defaultMode` in it say where a session starts, not where it
  stays. `--model`, `LOCUS_CODE_MODEL` and `/model` still choose another
  model, and `--mode` and Shift+Tab another mode. To hold them, use
  `allowedModels` and `disableModes`.
- Its rules, hooks, MCP servers and environment variables are added to
  everybody's. A `deny` or `ask` rule holds whoever wrote it, and its value
  of an environment variable wins.
- The model list covers every model a session calls: the one it talks to, a
  subagent's, the advisor, the one that searches the web, and the ones that
  make pictures, speech and video.
- It also covers the models of the check on automatic mode and of the check
  of an answer. Where the list leaves out the model a check would use, that
  check is off and `/status` says so. Allow the model, or name an allowed
  one: in `autoMode.model` for the check on automatic mode, and in
  `answerCheck.model` for the check of an answer.
- A file that cannot be used stops every session until it is corrected, and
  the message names the file and the error. This covers a file that is not
  valid JSON, a `sandbox`, `permissions` or price entry of the wrong type, a
  rule entry that is not text, and a mode or a model list that cannot be
  read.
- Another setting of the wrong type, such as `"memory": "yes"`, is dropped
  without a message. Check what the file sets with `/status` after every
  change.
- A rule written as text that cannot be read, such as `Bash(git diff`, does
  not stop sessions. It is left out, like a rule in any other file, and
  `/status` reports it.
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

- A record that was changed, put in another place or removed from the middle
  breaks the chain from that record on.
- Records removed from the end leave a shorter chain that still verifies. The
  log is not signed: whoever can write the file can rebuild the chain around
  a change. `verified` says the records agree with each other, not that none
  is missing.
- Where the log has to hold as evidence, copy it off the machine as it is
  written, and turn on the sandbox so that the agent's commands cannot write
  under `~/.locus`.
- A log that cannot be read when a session opens is set aside under the name
  `audit.damaged-1.jsonl` and kept. The chain then reads as broken, since it
  no longer vouches for what was set aside.
- `/fork` leaves the log with the first session: the copy starts its own.
