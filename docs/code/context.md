---
description: "Long conversations in Locus Code: how full the context window is, what a summary of the older turns keeps, and how to keep a conversation small."
---

# Long conversations

A model reads a limited amount at once: its context window. Everything said
in a session is sent with each request, so a long session fills the window
and costs more per turn. This page covers what happens when it fills, and how
to keep it from filling.

## How full it is

The status row under the prompt shows how full the model's context window
is, as `42% context`, beside the model, the effort level and the cost.
`/status` shows the same with the token counts.

## When the window fills

- When the conversation nears the limit, the agent makes room by itself and
  the work goes on. A notice says so, with the size before and after in
  tokens.
- It clears old tool results first: that is usually enough, and costs no
  model call. Only when it is not are the older turns summarized.
- A result that was cleared is not lost. It is kept whole in the session's
  folder, and the agent is sent a note in its place that names the key
  `fetch_tool_result` reads it back by, a page at a time.
- The results of earlier turns go first. Those of the turn at work stay
  whole while clearing the earlier ones makes room enough.
- When results of the turn at work do have to go, the agent is told so
  after its newest result: which ones went, each with the call that reads it
  back, and to read back the ones its answer rests on before it answers.
- A page that is read back says which call it is a page of, so the lines of
  one file are not taken for those of another.
- The note for a cleared result of the turn at work ends with the lines of
  the result nearest to your request: the ones that hold words of the
  request few other lines of the result hold. Asked for the error in each
  of a dozen logs, the agent still has each log's error line after the
  logs themselves have gone.
- `/compact` summarizes when you ask. The session's model writes the
  summary, the last two turns are kept word for word, and everything older
  becomes the summary.
- `/compact keep the decisions about the schema` tells the summary what to
  hold on to.
- The conversation as it was stays in the session's checkpoints.
- A conversation of a few messages is not summarized: there is nothing to
  save yet, and `/compact` says so.
- `/clear` starts a new session when the task has changed.

Before `/compact` writes its summary, [the look behind the conversation](memory.md#the-look-behind-the-conversation)
saves what a later session would want. A
[`PreCompact` hook](hooks-reference.md#events) of yours runs before
`/compact` and before the agent makes room by itself.

### More in one step than the window holds

A model can ask for many tools at once: a dozen files, read in one step.
What comes back may be more than the window has room for. The results of a
step are therefore held to what fits:

- They are taken in the order the model asked for them. The first ones are
  sent whole.
- Once the step has brought back as much as fits, each further result is
  held back: kept whole in the session's folder, with a note in its place
  that says so and names the key `fetch_tool_result` reads it by.
- The note for a result that was held back ends with those lines too.
- The model reads what it was given and asks for the rest in later steps, a
  few at a time. Nothing is cleared before the model has read it.

What fits is half of the room left in the window, so that the model can take
further steps before room has to be made. Where little is left, it is as
much as stays whole when room is made. On a model with a large window a step
is rarely held back at all.

A long task on a small window still asks something of the model: results it
has read are cleared as the window fills, so it has to write down what it
found as it goes. The agent is told so. A model that does not will read the
same results again, or answer from what it no longer has.

The lines in the notes help where the request names what it is after: an
error, a function, a setting. A request that names nothing the results
hold, such as "what went wrong in each?", leaves the notes without lines.
For work on many large files, choose a model with a large window, or say in
your prompt what to look for, or to search rather than read whole files.

## What keeps a conversation small

| What | How it helps |
|---|---|
| A subagent for a wide search | what it reads stays in its own conversation, and only its report comes back. See [Subagents](subagents.md) |
| Long tool results | a result too long to keep is stored whole: the agent gets its beginning and reads the rest when it needs it |
| Results that are done with | the agent takes a long file or a log it has finished with out of the conversation; a short note stands in its place |
| Many MCP tools | above 12 of them the agent is given their names and loads one when it needs it. See [Many tools](mcp.md#many-tools) |
| Instruction files | what every session needs to know is read at the start, not explained again each time. See [Instructions and memory](memory.md) |
| A new session for a new task | `/clear`, since an old task's files and results only take up room |

[What the agent can reach](tools.md#tools-on-demand) says how long results
and tools on demand work.

### Old results as placeholders

Every model call sends the whole conversation again, tool results included.
In a long session a file that was read early is sent dozens of times. With
the observation pack on, a large result is kept whole in the session's
folder and, once it is a few calls old, a short placeholder is sent in its
place: the tool it came from, its first and last lines, and an id. The agent
reads the exact text back with `obs_recall` when it needs it again.

```json
{
  "observationPack": true
}
```

| Option | Meaning, with the value when left out |
|---|---|
| `thresholdBytes` | the size from which a result is archived, 2,048 to 1,048,576 (`10240`) |
| `fullSends` | how many model calls carry a result whole before a placeholder goes, 0 to 20 (`2`) |

Options alone do not turn it on: write
`{"enabled": true, "thresholdBytes": 20480}`.

- It is off unless the settings turn it on, and a project you have not
  trusted cannot turn it on.
- Nothing is lost: the archive holds every byte, and `/compact` archives
  the results it clears as well, so they stay readable.
- The archive is plain text in the session's folder, readable by you alone.
  It is kept with the session, taken up again by `-c` and `-r`, copied by
  `/fork` and removed with the session.
- `/status` shows how many results were archived and how much was not sent
  again.
- A subagent has an archive of its own.
- It helps where large results stay in the conversation for many calls.
  With it on, a result of up to 128,000 characters is sent whole while it is
  new, where it is otherwise cut on arrival, so a short session can send
  more with it than without.
- Placeholders go in batches, because swapping a result changes what the
  provider has cached of the conversation. A result is therefore not always
  replaced as soon as it is old enough.
- Fewer tokens is not always less cost. A provider that bills cached input at
  a discount bills what follows a swap at the full price again, so a session
  can send fewer tokens and cost more. `/cost` shows both: compare a task
  with the setting off and on before leaving it on.

## When it no longer fits

A conversation that no longer fits the model's context window ends the turn
with the notice `Out of context`, and a run without the interface reports
the stop reason `max_tokens` in its
[result object](output.md#the-result-object). Run `/compact`, or start a new
session with `/clear`.

[Troubleshooting](troubleshooting.md#slow-or-long-sessions) lists what to
check when a session is slow.
