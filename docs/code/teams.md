---
description: "Teams and workflows in Locus Code: a team made up for one goal, a team or a workflow saved by name, the two file formats, and what a workflow may call."
---

# Teams and workflows

Some work is too wide for one conversation: a review from several sides, a
change across many files. The agent can split it among subagents, and a
split that proved useful can be kept by name and used again.

## A team for one goal

`/swarm <goal>` has the agent split a goal into parts and work on them with
several subagents at once. The agent makes the team up for that goal.
`/team save` keeps one that proved useful.

## Saved teams and workflows

| What | File | Run it |
|---|---|---|
| A team: the subagents and the playbook their lead follows | `.locus/teams/<name>.md` | `/team <name> <goal>` |
| A workflow: a program that runs tools and subagents in a fixed order | `.locus/workflows/<name>.py` | `/workflow <name> [arguments]` |

The same files under `~/.locus/` are yours for every project; a project's
file wins over yours of the same name. `/team` and `/workflow` list what is
saved. `/team save <name> <what it is for>` and `/workflow save <name> <what
it does>` have the agent write one from the conversation.

A team or a workflow is named in lower-case letters, digits and hyphens,
starting with a letter or a digit, 64 characters at most: `review-files`,
not `review_files`. A file named
otherwise is not offered, and `/team` or `/workflow` lists it with the
reason.

## A team file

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

## A workflow file

A workflow is a program like [the ones `run_code` runs](tools.md#programs-that-call-tools),
with a docstring that says what it does. On top of that it has:

| Name | What it is |
|---|---|
| `args` | the text given when the workflow is run; empty when none was |
| `tools.call("read", path="README.md")` | run any tool the workflow reaches, and get its result as text |
| `sh(command)` | run a command and get what it printed, an empty text when it printed nothing; an error when the command fails |
| `agent(prompt, kind="general", label="", isolation="")` | run one subagent and get its report |
| `parallel(job, job, ...)` | run several subagents at the same time and get their reports in the order of the jobs; a job is a prompt, or a `dict` with `prompt` and optionally `kind`, `label` and `isolation` |
| `result` | set it to what the workflow hands back |

`isolation="worktree"` gives a subagent
[a worktree of its own](worktrees.md#a-subagent-in-a-worktree-of-its-own).

Six subagents at most work in the background at once. A job of `parallel`
beyond that starts when an earlier one of its jobs has finished. When other
background subagents of the session hold every place, the job is refused, and
the refusal comes back as its report.

```python
"""Review each changed file with a subagent of its own.

Arguments: the branch to compare with (default: main).
"""
paths = sh(f"git diff --name-only {args.strip() or 'main'}").split()
reports = parallel(*[dict(prompt=f"Review {path} for bugs.", kind="explore") for path in paths])
result = "\n\n".join(reports) or "No file differs from the branch."
```

## What holds for a workflow

- A workflow runs in the same sandbox as a program, and every call it makes
  is checked and shown under it. Unlike a program written on the spot, it
  may start subagents.
- A workflow is code. The ones a folder brings are held back until the
  folder is trusted with `/trust`.
- It may run for an hour unless `"programs": {"workflowTimeout": 900}` says
  otherwise. Where `run_code` is not offered, workflows are not either.
- Where a workflow is asked for, the dialog shows the file that would run.
  A file that changed after you saw it is not run.
- `/workflow` and `/team` are yours to run: a loop or a schedule does not
  start on one. A scheduled prompt asks for a workflow in words, as in
  `/loop 1h run the nightly-check workflow`.
