---
description: "Loops and schedules in Locus Code: a prompt on an interval or by a cron expression, how a round runs, how long a schedule lives, and how to turn it off."
---

# Loops and schedules

A session can start a turn nobody typed: a prompt on an interval, a prompt at
a time the agent sets, or the agent coming back to work that was waiting on
something slow.

## What can be scheduled

| What | How |
|---|---|
| A prompt on an interval | `/loop 5m check the build` runs it now, then every five minutes |
| A prompt at the agent's pace | `/loop watch the deploy` runs it now; each round the agent says when the next one runs, and the loop ends when it stops asking |
| A prompt the agent schedules | once after a delay, on an interval, or by a cron expression (`0 9 * * 1-5`), when you ask for something later or regularly |
| Coming back to work | the agent pauses work that waits on something slow and is started again after the delay it chose |
| What is scheduled | `/loop` lists it; `/loop stop <id>` ends one, `/loop stop` ends all |

The prompt can be a command that is itself a prompt: `/review`, a command of
your own, a skill.

A command the engine answers itself, such as `/worktree`, `/compact` or
`/trust`, is yours to run. `/loop` does not start on one. A scheduled prompt
that names one is not run, and its schedule is ended.
[Slash commands](commands.md#when-a-command-is-offered) lists them.

## How a round runs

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
  up: `/cost` shows what the session has cost, and a
  [spending limit](models.md#a-spending-limit) ends the schedule when the
  session reaches it.

## Turn it off

`"wake": false` in the settings turns all of this off.
`"wake": {"background": false}` keeps loops and schedules, and leaves the
report of finished background work for your next message.
