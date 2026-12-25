---
description: "Locus Code permissions: what runs unasked, what is asked first and what never runs, where the file tools reach, and the shell that commands run in."
---

# Permissions

What runs without asking, what is asked first and what is refused. This
page has the table of modes, the commands that never run, where the file
tools reach and the shell that commands run in. The rest of the group goes
deeper:

| Page | Covers |
|---|---|
| [Permission modes](permission-modes.md) | choosing a mode, plan mode, bypass |
| [Automatic mode](auto-mode.md) | the second look that stands in for you |
| [Sandbox](sandbox.md) | commands confined by the system |
| [Permission rules](permission-rules.md) | `allow`, `ask` and `deny`, and their patterns |
| [Security](security.md) | the layers together, your sign-ins, trust |
| [Audit log](audit.md) | every decision on record |
| [For administrators](administrators.md) | settings that hold for everybody on a machine |

## Modes

| Mode | Reads | File changes | Commands | Fetches, web search, MCP tools, other tools |
|---|---|---|---|---|
| `default` (Ask before changes) | run | ask | ask, except read-only commands | ask |
| `accept-edits` | run | run | ask, except read-only commands | ask |
| `plan` | run | refused | read-only commands only | ask; a tool that makes a picture, speech or video is refused |
| `auto` | run | run | run, after [a second look](auto-mode.md) | run, after a second look; a web search runs without one |

Shift+Tab cycles the modes. [A short list of commands](#commands-that-never-run)
is refused in every mode.

`plan` mode stops file changes and commands. It does not stop an MCP tool:
the tool is asked for, and runs when you approve it or an `allow` rule names
it.

A read-only command is one that only reads or prints: `ls`, `cat`, `grep`,
`git status`, `git log`, `cd`, an `echo` of plain text, and lines made of
those with `;`, `&&` or a pipe. A line that writes a file, reaches the
network or starts a program the engine cannot read through is asked for. So
is a line that names
[where the sign-ins are stored](#where-the-file-tools-reach).

The check reads a command as it is written, so some commands that only read
are asked for all the same:

- **A variable outside the everyday ones.** `HOME`, `PWD`, `USER`, `PATH`,
  `TMPDIR` and the like are read without a question: `ls $HOME`. A command
  handed any other variable is asked for, `ls` and `cat` included, since it
  may print the value.
- **A program whose arguments decide what it does**, such as `find`, `sort`,
  `sed` or `git`. It is asked for when one of its arguments is a variable,
  or an unquoted file-name pattern or group in braces: the shell rewrites
  that word before the program sees it. Quoting the pattern keeps the read:
  `find . -name '*.py'`. A program that only reads what it is handed takes
  a pattern as it is: `ls *.py`, `cat src/*.md`.
- **A version or help question.** It runs without a question for the
  common tools that answer before they load the project:
  `python3 --version`, `git --version`. A tool that loads the project
  first, as some test runners and package managers do, is asked for. So is
  a tool the check does not know.

Some calls are not left to the mode:

- A change to a file that decides what is run later is asked for every
  time, in `accept-edits` and `auto` too, unless a rule of yours allows it.
  That is a git hook, git's configuration or a project's settings file.
  `plan` refuses it.
- A command line that holds a character a terminal does not show as
  written, such as a carriage return or an escape character, is refused.
  The agent writes it again without.
- A command line of more than 10,000 characters is too long to be read, so
  it is asked for. `plan` refuses it.
- Text the agent types into a background command is read as a command line:
  the never-run list and your rules for commands hold for it.

What you are asked to approve is shown whole: a command, an address, the
lines of a file change, the arguments of a tool. A character a terminal
would hide is drawn as a visible mark, in the dialog and on the line of the
call in the transcript.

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

- A command is read through what wraps it: `sudo`, `env`, `nice`,
  `timeout`, `xargs`, `find -exec`, `sh -c`, `$(...)` and the like.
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
  [the sandbox](sandbox.md) on, what a command reads and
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
  signs you in to that machine, so it is not treated as a read. Git Bash
  asks the same of `//host/share/a.txt`.
- **A variable of the environment outside the everyday ones is asked for.**
  `$env:PATH`, `$env:USERPROFILE` and the like are read without a question
  where a command is handed them: `Get-ChildItem $env:APPDATA`. Any other
  is asked for wherever it stands on the line. So is the `Env:` drive,
  which lists them all.
- **A line that only writes out a value is asked for.** `"hello"`, `42` or
  `$env:PATH` by itself starts no command, so nothing on the line is known
  to only read.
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

The [sandbox](sandbox.md) confines commands that run in
`sh` on macOS and Linux. With the sandbox on and PowerShell as the shell, a
command is not run and says so.
