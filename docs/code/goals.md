---
description: "Goals in Locus Code: name a condition once and the agent goes on until a second model call, reading what was done, says the condition holds."
---

# Goals

A turn ends when the agent thinks it is done. A goal is a condition you name
once, and the agent goes on until a check says it holds:

```text
/goal every test in tests/ passes and ruff reports nothing
```

## How a goal is checked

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
- Without the interface, `locus -p "/goal ..." --mode auto` ends with
  status `1` when the goal is not met, and the result object has `goal` with
  the verdict.

## Settings

| Setting | Meaning |
|---|---|
| `"goal": {"model": "oci:meta.llama-4-maverick-17b-128e-instruct-fp8"}` | the model that checks (default: the session's model) |
| `"goal": {"checks": 5}` | how many times a turn is sent on (default 10, at most 50) |
| `"goal": false` | no `/goal` command |

## Related

- [The check of an answer](answer-check.md) reads every answer against the
  tool results, with or without a goal.
- A [`Stop` hook](hooks.md) of yours can also send the agent back, with a
  program as the check.
- [Loops and schedules](schedules.md) run a prompt again on an interval.
