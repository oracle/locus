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

- When the conversation nears the limit, the older turns are summarized
  and the work goes on. A notice says so, with the size before and after in
  tokens.
- `/compact` does the same when you ask. The session's model writes the
  summary, the last two turns are kept word for word, and everything older
  becomes the summary.
- `/compact keep the decisions about the schema` tells the summary what to
  hold on to.
- The conversation as it was stays in the session's checkpoints.
- A conversation of a few messages is not summarized: there is nothing to
  save yet, and `/compact` says so.
- `/clear` starts a new session when the task has changed.

Before `/compact` writes its summary, [the look behind the conversation](memory.md#the-look-behind-the-conversation)
saves what a later session would want, and a
[`PreCompact` hook](hooks-reference.md#events) of yours runs. The summary
the agent makes by itself runs no hook.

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

## When it no longer fits

A conversation that no longer fits the model's context window ends the turn
with the notice `Out of context`, and a run without the interface reports
the stop reason `max_tokens` in its
[result object](output.md#the-result-object). Run `/compact`, or start a new
session with `/clear`.

[Troubleshooting](troubleshooting.md#slow-or-long-sessions) lists what to
check when a session is slow.
