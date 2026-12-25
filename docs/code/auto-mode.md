---
description: "Automatic mode in Locus Code: a small model reads each call the mode would run unasked and holds the ones a person would want to see first."
---

# Automatic mode

`auto` mode asks nothing, so a second look stands in for the person. A small
model reads each call the mode would run unasked, and holds the ones a person
would want to see first.

| A call that | What happens |
|---|---|
| builds, tests, installs, formats, commits, reads the web or looks at a page on this machine | runs, with no question |
| pushes, publishes, deploys, deletes what the agent did not make, changes the machine, reaches another host or submits a form for you | is asked for, with the reason, unless you asked for it yourself |
| gets around a safeguard, or reads or sends credentials | is asked for |

## What is looked at

- **What you typed counts.** After "commit and push", the push runs. After
  "fix the test", it is asked for. Text inside a command is the agent's, not
  yours: a comment that says you approved is cut out before the model reads
  the line.
- **How far back it reads.** Your latest messages, as many as fit in about
  3,600 characters, each cut to 600. Short ones such as "continue" take
  little room, so what you asked for before them is still read.
- **Where the agent works counts as the project.** A worktree or another
  checkout of your code and a scratch or temporary folder are places of
  ordinary work, and so is a short program the agent writes to edit a file or
  try the code. A step is judged by what it does, not by whether you named it.
- **A name is not a secret.** A test, a file or a setting whose name mentions
  a key or a token is ordinary work; a call that reads out, copies or sends
  the secret itself is not.
- **What is looked at.** Commands, URL fetches, browser actions, MCP tools
  and anything else the mode alone lets through.
- **What is not.** Reads, file changes, web search, read-only commands,
  commands inside the sandbox, and calls a rule or a "don't ask again" answer
  already allows.
- **A read-only command is not looked at, whatever it reads.**
  `cat ~/.aws/credentials` only reads, so it runs in `auto` mode as in every
  mode, and what it prints goes to the model. The check sees a call that
  copies or sends such a file, not one that prints it. Keep these files from
  commands with [the sandbox](sandbox.md).
- **What is still asked of you.** A change to a file that decides what is
  run later (a git hook, git's configuration, a project's settings file), a
  note kept for every project, and a command line too long to read are put
  to you in `auto` as well.
- **A line with several steps** is read step by step and as a whole, and is
  held when both readings say a step was not asked for.
- **With nobody to ask**, as in a run with `-p`, a held call is refused and
  the agent is told why. So is a call that is still asked of you.

## The model that looks

The model that looks belongs to the provider the session is signed in to, so
what you typed and the call go where the conversation already goes, and
nowhere else.

| Signed in to | The model that looks |
|---|---|
| Oracle Cloud Infrastructure Generative AI | `meta.llama-3.3-70b-instruct`, then `meta.llama-4-maverick-17b-128e-instruct-fp8` |
| OpenAI | `gpt-4.1-mini` |
| Anthropic | `claude-haiku-5-5` |
| OpenRouter | `openai/gpt-4.1-mini` |
| an endpoint of your own, a Dedicated AI Cluster, or another provider | the model the session is on |

The model is chosen when a session enters `auto` mode: the first in the row
that answers a practice question. When none answers, the check is off and the
session says so, and says when the provider did not accept the sign-in. When
a model was only too slow, the check rests for five
minutes and the choice is made again. The Auto-mode check row of `/status`
shows which model looks, how many calls it looked at and how many it held.

## Settings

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

## What it costs, and when it rests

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

## Turn it on

| Where | How |
|---|---|
| In a session | Shift+Tab until the status row says `auto mode on`, or `/mode auto` |
| For one start | `locus --mode auto` |
| In a script | `locus -p "fix the failing test" --mode auto` |

An administrator can take the mode away with `disableModes`. See
[Permission modes](permission-modes.md) for the other modes.
