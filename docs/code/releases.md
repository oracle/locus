---
description: "Release notes of Locus Code: what each release added and changed, newest first, with the files of each release and how to move to it."
---

# Release notes

What each release of Locus Code added, newest first. Every release is on
[GitHub](https://github.com/oracle/locus/releases) with its files and their
checksums.

`locus upgrade` moves an install to the newest release, as does the install
line again.
[Update, pin, uninstall](install.md#update-pin-uninstall) says how to stay on
one version.

## 1.5.4

Released 29 December 2026.

**The check of an answer looks up what the answer gives each file.** An
answer that reports on many files has every one of them held against what
reading it returned. A line or a value the answer gives for a file is
looked up in that reading. Where no call of the turn returned it for that
file, the notice says so, with the file the text is from or the nearest
line the reading holds.

Before, files past the eighth went unchecked, and a wrong line could pass
once a page of the file had been read back.

**"No errors" is held against the file.** An answer that says a file holds
none of something is held against a reading that holds one. A plural finds
the line that holds its singular, so "no errors" finds the line that says
`ERROR`.

**A review is not taken for a claim.** An answer that gives a line of a
file and the line to write in its place no longer gets the notice that the
reading shows another value.

A small model can still answer wrongly for a turn much larger than its
window. The check is there to tell you when it does.
[The check of an answer](answer-check.md) has the details.

[The release on GitHub](https://github.com/oracle/locus/releases/tag/locus-code-v1.5.4)

## 1.5.3

Released 29 December 2026.

**The lines your request is about stay with the agent.** On a model with a
small window, a turn larger than the window has results cleared, or held
back, before the agent answers. The note that stands for such a result now
ends with the lines of it nearest to your request. Asked for the error in
each of a dozen logs, the agent still has each log's error line after the
logs themselves have gone.

A request that names nothing the results hold, such as "what went wrong in
each?", leaves the notes as they were.
[When the window fills](context.md#when-the-window-fills) has the details.

**Built on `locus-sdk` 6.13.4.** A tool's parameters are described to the
model as what they are: an optional number as a number, a list of objects
as a list of objects. Among Locus Code's own tools this corrects `since`
of `bash_output` and `index` of `notebook_edit`, which were described as
text, and the items of `todo_write` and `multi_edit`.

`locus upgrade` and the install line bring the SDK with them.

[The release on GitHub](https://github.com/oracle/locus/releases/tag/locus-code-v1.5.3)

## 1.5.2

Released 29 December 2026.

**After a compaction in the middle of a turn.** On a model with a small
window, a turn that reads many files can fill the window before the agent
answers. The compaction then cleared results the agent had not answered
from, and a small model gave the files it could no longer see the content
of the ones it could. Three changes:

- the results of the turn at work are cleared last, after those of
  finished turns, and stay whole where that makes room enough;
- where they are cleared, the agent is told after its newest result which
  ones went, each with the call that reads it back;
- the check of the answer reads, of a long result, the lines nearest to
  what the answer says, and puts what an answer says a file holds next to
  the reading of that file.

A small model can still answer wrongly for a turn much larger than its
window: it reads back only part of what was cleared. The check of the
answer is made to flag such an answer.
[When the window fills](context.md#when-the-window-fills) and
[The check of an answer](answer-check.md) have the details.

**Built on `locus-sdk` 6.13.3.** The first of the three changes is in the
SDK. `locus upgrade` and the install line bring the SDK with them.

[The release on GitHub](https://github.com/oracle/locus/releases/tag/locus-code-v1.5.2)

## 1.5.1

Released 28 December 2026.

**The protocol package Locus Code was built on.** From
`agent-client-protocol` 1.2 the answer to a prompt has no field for token
usage. An install made after that release took 1.2, and the answer to each
prompt went out without the tokens of the turn. The package is held under
1.2.

**Built on `locus-sdk` 6.13.2.** Three fixes of the SDK come with it:

- a session on a macOS or BSD machine lists and finds its files;
- ending a command on macOS does not let its shell start the next step,
  and does not fail;
- a compaction keeps the tool results the model has not read.

`locus upgrade` and the install line bring the SDK with them.

[The release on GitHub](https://github.com/oracle/locus/releases/tag/locus-code-v1.5.1)

## 1.5.0

Released 27 December 2026.

**A spending limit.** `/budget 5`, `--budget 5` or `"budget"` in the
settings holds a session to a cost in dollars, a number of tokens, or both.
No model call starts past it: the turn at work ends after its step, the
subagents are stopped, and a schedule that comes due is ended.
[A spending limit](models.md#a-spending-limit) says how it counts.

**Another model when yours does not answer.** `"fallback"` names models to
ask, in order, when the provider is overloaded, limits the rate, returns an
error or rejects the sign-in. Each call is priced by the model that
answered it. See
[When the model does not answer](models.md#when-the-model-does-not-answer).

**A workspace somewhere else.** `locus --workspace ssh://host/folder` puts
the file tools and `bash` on another machine, and
`--workspace openshell:///name` in an NVIDIA OpenShell sandbox. The
permission modes and rules hold there as they do here.
[A workspace somewhere else](remote.md) has the addresses and what is left
off.

**Traces of your sessions.** `"telemetry"` sends an OpenTelemetry trace of
each turn to a collector you name, or to OCI Application Performance
Monitoring. Nothing is sent until you name one, and prompts and tool
results only when you ask for them. See
[Traces of your sessions](telemetry.md).

**A signed audit log.** With `"audit": {"signingKey": ...}` every
permission decision is signed as it is written, and
`locus audit verify` checks the log on any machine.
[Sign the log](audit.md#sign-the-log) says what that proves.

**An engine that is already running.** `locus acp --port 8765` speaks the
protocol over a WebSocket of this machine, for a client that did not start
the engine. A turn that is at work when its client goes keeps going for two
minutes, and a client that comes back takes it up. See
[An engine that is already running](editors.md#an-engine-that-is-already-running).

**Three more hook events.** `SubagentStop` checks a subagent's answer,
`Notification` runs when the session waits for you, and `PreCompact` now
also runs before the agent makes room by itself.
[The events](hooks-reference.md#events) lists what each is given.

**Old tool results as placeholders.** With `"observationPack": true`, a
large result that is a few calls old is sent as a short placeholder the
agent reads back. It is off unless you turn it on: it sends fewer tokens,
which is not always less cost. See
[Old results as placeholders](context.md#old-results-as-placeholders).

**What a subagent spends is counted.** The model calls of a subagent were
left out of `/cost` and of the token totals. Each is now counted as it
returns.

**Nothing is lost when room is made.** When a conversation nears the
model's context window, old tool results are cleared. A cleared result is
now kept whole and can be read back, and a step that asks for more than
fits is given what fits, with the rest held for later steps.
[When the window fills](context.md#when-the-window-fills) says how.

**A stopped command line does not run its next step.** Of
`make test; git push`, a stop during the tests never lets the push run.
That held for Esc. It now holds for a `!` line that passes its time limit
and for a command the agent ends, and on a remote workspace.

[The release on GitHub](https://github.com/oracle/locus/releases/tag/locus-code-v1.5.0)

## 1.4.0

Released 26 December 2026.

**The code in an opened subagent.** Enter on a subagent's row showed its
calls by name. Under a call that wrote or changed a file is now the change
itself, as the transcript shows one, while the subagent works.

**Scrolling that keeps its place.** Up and Down move a line, PgUp and PgDn
a page, and one row counts the lines out of sight. The view stays where you
scrolled it while the subagent makes more calls, and stops at its first
line.

**More of it in a short window.** Calls that do not fit take the blank rows
over the prompt. A window of thirteen rows shows four lines of a change at
a time.

**A check of the answer that looks at what was run.** "I ran the test
suite: all 12 tests pass" after a turn that only changed a file was often
let through. Such a sentence is now held against the commands the turn
really ran. It gets "Check this answer" when there were none, or when none
of them was that run. [The check of an answer](answer-check.md) says how.

**No notice about work an answer says was not done.** "The tests were not
run" under an answer that was right could bring up "Check this answer". A
sentence that says only that something was not done, could not be done or
was refused is no longer held against the answer.

**An answer is shown once.** Some models write their answer, think that
they have answered, and write it again in the same reply. The second copy
is left out. Text that says something new is shown as before.

**An MCP address that closes early is reported as open.** A server that
answers and closes before it has read the request was now and then shown
as unreachable by `/mcp`.

[The release on GitHub](https://github.com/oracle/locus/releases/tag/locus-code-v1.4.0)

## 1.3.1

Released 25 December 2026.

**A prompt that does not flash.** While the agent worked, every row under
the transcript was erased and written again some thirty times a second. In
a terminal that shows a frame in pieces, as one inside tmux does, the prompt
flashed. Only the rows that changed are written now.

**A call in every opened subagent.** In a short window, an opened subagent
scrolled to the middle showed two counts and no call. One row now counts
the calls before and after, the other holds the call, and Up and Down walk
every call.

**Built on `locus-sdk` 6.13.1.** A run that stopped after an approved tool
call ran, and before its next checkpoint, is picked up without running the
call again. `locus upgrade` and the install line bring the SDK with them.

[The release on GitHub](https://github.com/oracle/locus/releases/tag/locus-code-v1.3.1)

## 1.3.0

Released 25 December 2026.

**Subagents at work, under the prompt.** While subagents work, each has one
row under the prompt: what it was asked for, its type, how long it has run,
how many tool calls it has made and the call it is making now. Down moves
onto the rows, Enter shows the calls of the one chosen, and Esc goes back.
Several at once no longer push the conversation off the screen.

**Suggestions without choosing a model first.** A small model of the provider
you are signed in to guesses your next message after each of your turns.
Before it is asked anything, Locus Code says which model it is, what a guess
costs and how to turn the guesses off.

**Automatic mode asks less about ordinary work.** Tests in a worktree, a
check in a temporary folder and a short program the agent writes to try the
code run without a question. Opening a pull request, commenting on the
hosting service, signing in and submitting a form for you are asked about.
What you asked for is still read after short messages such as "continue".

**Marks every font can draw.** On Linux and BSD, a mark that no installed
font draws is replaced by one common fonts have. `LOCUS_CODE_GLYPHS=common`
or `full` decides it by hand.

**What you may notice:**

- A suggestion is a short request to a small model after each of your turns,
  billed to your provider account at that model's price. A session spends at
  most 100,000 tokens on them.
- `/suggest off` turns the suggestions off, for later sessions too, and
  `/suggest` chooses another model. `"promptSuggestions": false` in a
  settings file turns them off for everyone it covers.

[The release on GitHub](https://github.com/oracle/locus/releases/tag/locus-code-v1.3.0)

## 1.2.0

Released 25 December 2026.

**A hardening pass.** Locus Code is more careful about what runs without a
question, and the approval dialog and the transcript show a command exactly
as it was written. Fewer shell lines count as a read, more tools go through
the permission gate, and a change to a file that decides what runs later is
asked about each time. The command sandbox closes more places on macOS and
Linux.

**What you may notice:**

- Some commands that ran unasked now ask, such as one handed an unquoted
  pattern. Quoting the pattern keeps it a read: `find . -name '*.py'`.
- With the sandbox on, `git init`, `git clone`, `git submodule add` and
  adding or removing a worktree inside the project ask to run outside it.
- A language server, ripgrep or OCI CLI installed only inside the project is
  reported and not started. The settings can spell out a language server's
  full path.

**It needs `locus-sdk` 6.13.0 or later.** `locus upgrade` and the install
line bring it.

[The release on GitHub](https://github.com/oracle/locus/releases/tag/locus-code-v1.2.0)

## 1.1.0

Released 23 December 2026.

**New: a suggestion of your next message.** After a turn you typed, a
model you choose guesses the message you will type next and shows it in
grey in the empty prompt; Tab or the right arrow puts it in the prompt, and
nothing is sent by itself. It is off until you choose the model with
`/suggest`, which also says what it costs.

**Fixed: auto mode asking about here-documents and `$(...)`.** With any
`Bash(...)` ask or deny rule in the settings, auto mode asked you about
every command with a here-document, a command substitution or a subshell,
and its own check never saw it. When every program on such a line is found,
the rules are weighed against each of them and the line then goes to auto
mode's check, which reads it whole. A program named by a variable, `eval`,
or text that cannot be read still asks you.

[The release on GitHub](https://github.com/oracle/locus/releases/tag/locus-code-v1.1.0)

## 1.0.0

Released 23 December 2026. The first general-availability release.

**Locus Code is generally available.** This release carries everything the
pre-releases 0.1.0 to 0.1.5 added, and one fix since 0.1.5.

**Fixed: a gpt-oss model's first change to a file.** These models change
files with `edit`, `multi_edit` and `write`, and the agent's instructions
still named `apply_patch` among the ways to change a file. A gpt-oss model
took the name as an offer: its first change to every file was a call to a
tool the session does not have, shown as a failed call, before it used
`edit`. A model that is not offered `apply_patch` is now told that the tool
is not there.

[The release on GitHub](https://github.com/oracle/locus/releases/tag/locus-code-v1.0.0)

## 0.1.5

Released 23 December 2026. A pre-release.

**New: Locus Code tells you when a newer release is out, and upgrades
itself.**

- A line as a session opens says a newer release is out, and which. With
  `-p` it goes to standard error, unless `--quiet`.
- `locus upgrade` installs it the way Locus Code was installed: the install
  line, npm, pipx or pip. `--check` only reports; `--version <number>`
  installs one release.
- The releases are read from GitHub at most once a day, in a process of its
  own: a session never waits for it. `LOCUS_NO_UPDATE_CHECK=1` turns it off.

[Update, pin, uninstall](install.md#update-pin-uninstall) has the details.

[The release on GitHub](https://github.com/oracle/locus/releases/tag/locus-code-v0.1.5)

## 0.1.4

Released 23 December 2026. A pre-release.

**Fixed: a gpt-oss model's first read of a file.** A gpt-oss model asks the
`read` tool for `line_start` to `line_end`, numbered from one. That call
failed, and the model tried again with the tool's own `offset` and `limit`:
once in every session.

- `read` now accepts `line_start` and `line_end` and reads that range.
- The tool's schema is unchanged: a model is still offered `path`, `offset`
  and `limit`, and those win when a call carries both.

Nothing in your settings or your sign-ins changes. The
[tools reference](tools-reference.md) lists every tool the agent has.

[The release on GitHub](https://github.com/oracle/locus/releases/tag/locus-code-v0.1.4)

## 0.1.3

Released 23 December 2026. A pre-release.

**Changed: the Oracle Cloud models named. Fixed: the time beside a command.**
This release names the models on Oracle's public list wherever Locus Code
names a model of OCI Generative AI, and shows how long a command ran without
the wait for your answer.

- A session signed in to OCI Generative AI starts on
  `oci:openai.gpt-oss-120b`. The sign-in and the `/model` menu offer
  `openai.gpt-oss-120b`, `google.gemini-2.5-pro`, `xai.grok-4.7` and
  `meta.llama-4-maverick-17b-128e-instruct-fp8`. Any other model id your
  account reaches can still be typed.
- A gpt-oss model edits with `edit`, `multi_edit` and `write`. It is no
  longer offered the patch tool, which it called wrongly.
- On OCI Generative AI the second look in automatic mode asks
  `meta.llama-3.3-70b-instruct`, then
  `meta.llama-4-maverick-17b-128e-instruct-fp8`, which also reads the answer
  check.
- Web search on OCI Generative AI runs with the model the settings name. No
  model is assumed to search there.
- The time beside a finished command is the time it ran. The wait for your
  answer, and for the second look in automatic mode, is no longer counted.

A sign-in you already have keeps the model it starts on: `locus login oci`
again, or `/model`, moves it. [Models and providers](models.md) has the
models, and [Web search](tools.md#web-search) says how to name the one that
searches.

[The release on GitHub](https://github.com/oracle/locus/releases/tag/locus-code-v0.1.3)

## 0.1.2

Released 23 December 2026. A pre-release.

**Fixed: the stored sign-ins and `locus -p`.** This release closes gaps in
how the stored sign-ins are kept from the agent, and makes `locus -p` print
what a command reports. Nothing else in the program changed since 0.1.1.

- A command that names where the sign-ins are stored is asked for every
  time, in every mode. That is the file of provider sign-ins or the
  `mcp-tokens` folder: written out, from `~` or a variable, through a
  pattern or a link, or after a `cd` into the folder.
- A search, a copy or an archive of a folder that holds them asks as well:
  `grep -r`, `cp -r`, `rsync`, `tar`, `zip`, and in PowerShell `Copy-Item`
  and `Compress-Archive`. A copy into such a folder does not.
- The file tools leave the sign-ins out of a search of a folder that holds
  them. What a tool returns has a sign-in to an MCP server replaced, as a
  provider key already was.
- `locus -p "/mcp list"`, `locus -p "/skills"` and the other commands that
  only report now print their answer, and the `result` of
  `--output-format json` carries it.

[Where the file tools reach](permissions.md#where-the-file-tools-reach) has
the rules for the stored sign-ins, and [In a script](commands.md#in-a-script)
says what a command does with `-p`.

[The release on GitHub](https://github.com/oracle/locus/releases/tag/locus-code-v0.1.2)

## 0.1.1

Released 22 December 2026. A pre-release.

**New: `/mcp`.** MCP servers are added, signed in to and removed from inside
a session.

- `/mcp` lists the servers of a session and where each one stands.
  `/mcp add` asks for a name and then for a command line or an address,
  tries the server and stores it, and its tools join the session at once.
- A server that asks for a sign-in is signed in to in the browser, with a
  token or with a header. `/mcp login`, `/mcp logout`, `/mcp tools`,
  `/mcp reconnect` and `/mcp remove` do the rest.
- What a sign-in returns, and what you type for a server, is kept under
  `mcp-tokens` in the Locus Code home folder: readable by you alone, refused
  to the agent's file tools and closed to its commands in the sandbox.
- No session opens a browser by itself: a server with no usable sign-in is
  reported with the command that signs in.

[MCP servers](mcp.md) has the steps.

Not in this release: MCP servers that speak only the older SSE transport,
and servers whose sign-in needs a client registered beforehand.

[The release on GitHub](https://github.com/oracle/locus/releases/tag/locus-code-v0.1.1)

## 0.1.0

Released 22 December 2026. The first release, a pre-release.

- The coding agent in the terminal: it reads a codebase, edits files, runs
  commands and reports what it did, and it asks before it changes anything.
- One install line for macOS on Apple silicon and Intel, Linux on x64 and
  ARM, and Windows 10 and 11 on x64. The download carries its own Python and
  Node.js, and nothing needs an administrator.
- On Windows the agent's commands run in Git Bash where Git for Windows is
  installed, and in PowerShell where it is not.
- Every install writes a `locus-code` command beside `locus`, which starts
  the same thing.

Not in this release: a sandbox for shell commands on Windows, and packages
on PyPI and npm. The wheel and the npm package are files of the release.

[The release on GitHub](https://github.com/oracle/locus/releases/tag/locus-code-v0.1.0)
