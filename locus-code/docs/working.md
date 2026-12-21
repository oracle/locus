# Working with the agent

Work that goes on in the background, programs and saved workflows, questions,
loops, goals and going back. Part of the [Locus Code](../README.md)
documentation.

## Background work

The agent does not have to wait for what takes long.

| What | How |
|---|---|
| A subagent in the background | the agent starts it and goes on; its report arrives when it is done |
| A message to a subagent | `/tasks tell <id> <message>`, or the agent's own `task_send`. A subagent that is working reads it with its next step; one that has finished starts again with it |
| A subagent in a worktree of its own | the agent asks for it when a subagent changes files while other work goes on in the same project (see [Sessions](interface.md#sessions)) |
| A command in the background | started with `bash`, read with `bash_output`, awaited with `wait_shell` until it exits or prints a line that matters |
| What is running | `/tasks` lists it; `/tasks stop [id]` ends one, `/tasks stop all` ends all |

Esc stops the turn you are watching. Background subagents keep running until
they finish, `/tasks stop` ends them, or the session closes. A run without
the interface waits for every subagent before it ends.

When a background subagent or command ends while nothing else is running,
the agent is started with what it reported, and goes on with the task. What
you stopped yourself starts nothing.

## Programs that call tools

Some work is many small steps: read forty files and count something in each,
check every route against a table. Done one call at a time, every result
passes through the model. With `run_code` the agent writes a short Python
program that calls its tools and returns only what matters.

- Every call the program makes is a tool call like any other. It is shown
  under the program, checked against your permission rules and hooks, asked
  for when it would be asked for, and written to the audit log.
- The program itself runs in a sandbox: no network, no files, no other
  programs. It can compute and call the tools, nothing else. The sandbox is
  the system one on macOS and bubblewrap (`bwrap`) on Linux.
- The sandbox is tried before it is relied on. On a machine where there is
  none, or where it does not hold, `run_code` is not offered.
- A program calls what a subagent can call. It cannot start a subagent, ask
  you a question or run another program.

| Setting | Effect |
|---|---|
| `"programs": false` | `run_code` is not offered |
| `"programs": {"timeout": 900}` | the seconds a program may run: 600 unless set, 3600 at most |
| `"programs": {"unconfined": true}` | offer `run_code` on a machine with no sandbox. Each program is then asked for, every time, with its code shown |

## Saved teams and workflows

`/swarm` has the agent make up a team for one goal. A team or a way of
working that proved useful can be kept by name and used again.

| What | File | Run it |
|---|---|---|
| A team: the subagents and the playbook their lead follows | `.locus/teams/<name>.md` | `/team <name> <goal>` |
| A workflow: a program that runs tools and subagents in a fixed order | `.locus/workflows/<name>.py` | `/workflow <name> [arguments]` |

The same files under `~/.locus/` are yours for every project; a project's
file wins over yours of the same name. `/team` and `/workflow` list what is
saved. `/team save <name> <what it is for>` and `/workflow save <name> <what
it does>` have the agent write one from the conversation.

A team file names its members in a front matter block; the playbook follows.

```markdown
---
description: Review a change from two sides
members:
  - name: security
    agent: explore
    role: Look for ways the change can be misused. Report file:line and why.
  - name: tests
    agent: general
    role: Check that the tests cover the change, and add the missing ones.
---
Start both at once. Drop what both found, and order the rest by how much it matters.
```

`agent` is a subagent type: `explore`, `general`, or one defined in
`.locus/agents/`. The session's agent is the lead: it starts the members,
reads what they report and checks the result.

A workflow is a program like the ones `run_code` runs, with a docstring that
says what it does. It also has `args` (the text given at the run),
`agent(prompt, kind, label)` for one subagent, `parallel(job, ...)` for
several at once, and `sh(command)`.

```python
"""Review each changed file with a subagent of its own.

Arguments: the branch to compare with (default: main).
"""
paths = sh(f"git diff --name-only {args.strip() or 'main'}").split()
reports = parallel(*[dict(prompt=f"Review {path} for bugs.", kind="explore") for path in paths])
result = "\n\n".join(reports)
```

- A workflow runs in the same sandbox as a program, and every call it makes
  is checked and shown under it. Unlike a program written on the spot, it
  may start subagents.
- A workflow is code. The ones a folder brings are held back until the
  folder is trusted with `/trust`.
- It may run for an hour unless `"programs": {"workflowTimeout": 900}` says
  otherwise. Where `run_code` is not offered, workflows are not either.
- A scheduled prompt can name one: `/loop 1h /workflow nightly-check`.

## Questions

When a decision is yours, the agent asks in a dialog with suggested answers
and a field for your own.

- Most questions hold the work until you answer.
- When only a later part of the work depends on the answer, the agent asks
  without waiting. The dialog stays up while the work goes on, and your
  answer reaches the agent with its next step.
- An answer given after the agent has stopped starts it again with the
  answer.
- Esc sets a question aside. The agent is told you did not answer.

## Loops and scheduled prompts

A session can start a turn nobody typed.

| What | How |
|---|---|
| A prompt on an interval | `/loop 5m check the build` runs it now, then every five minutes |
| A prompt at the agent's pace | `/loop watch the deploy` runs it now; each round the agent says when the next one runs, and the loop ends when it stops asking |
| A prompt the agent schedules | once after a delay, on an interval, or by a cron expression (`0 9 * * 1-5`), when you ask for something later or regularly |
| Coming back to work | the agent pauses work that waits on something slow and is started again after the delay it chose |
| What is scheduled | `/loop` lists it; `/loop stop <id>` ends one, `/loop stop` ends all |

- The interval is written `30s`, `5m`, `2h`, `1d` or `1h30m`. The shortest is
  ten seconds; one minute for a schedule the agent sets.
- A round starts when nothing else is running, after any message you typed.
  A round that comes due while the one before is still running is left out.
- Each round is marked with the schedule that sent it. Esc during a round
  ends that schedule.
- A scheduled turn asks before a change or a command like any other turn. In
  the default mode it waits for your answer.
- A schedule fires only while its session is open. It is kept with the
  session: `--continue` or `--resume` takes it up again and says so. A prompt
  that came due once while the session was closed is sent shortly after; a
  repeating one waits for its next time.
- A repeating schedule ends after seven days, or after three rounds in a row
  fail.
- Every round is a model call. A short interval on a long conversation adds
  up: `/cost` shows what the session has cost.

`"wake": false` in the settings turns all of this off.
`"wake": {"background": false}` keeps loops and schedules, and leaves the
report of finished background work for your next message.

## Goals

A turn ends when the agent thinks it is done. A goal is a condition you name
once, and the agent goes on until a check says it holds:

```
/goal every test in tests/ passes and ruff reports nothing
```

- When the agent stops, a second model call reads what the conversation shows
  was done (the commands that ran and what they returned, the files that
  changed) and says whether the goal is met. What the agent says about its
  own work does not count as proof.
- Not met: the agent is sent on with what is still missing, in the same turn.
  Met: the goal is done with. If the agent needs you (a question, a decision,
  access), the goal waits for your next message.
- `/goal` shows the goal and the last verdict; `/goal clear` drops it. Esc
  stops the work and leaves the goal set.
- The goal stays with the session: a later message is checked against it too,
  and so is a session you resume.
- A turn is sent on ten times at most. Each check is a model call, counted in
  `/cost`.
- Without the interface, `locus-code -p "/goal ..." --mode auto` ends with
  status `1` when the goal is not met, and the result object has `goal` with
  the verdict.

| Setting | Meaning |
|---|---|
| `"goal": {"model": "anthropic:claude-haiku-5-5"}` | the model that checks (default: the session's model) |
| `"goal": {"checks": 5}` | how many times a turn is sent on (default 10, at most 50) |
| `"goal": false` | no `/goal` command |

## Going back

`/rewind` lists the turns of the session. `/rewind <turn>` returns the
conversation to before that turn and puts back the files the agent changed
since. `/rewind last` undoes the last turn.

- A file is put back only if it is still as the agent left it. One you
  changed in between is left alone, and named.
- What a command changed is not undone: only the file tools are recorded.
- The last 30 turns can be gone back to.
