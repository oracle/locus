---
description: "How Locus Code works: the loop of model calls and tool calls behind every answer, what a session reads when it starts, and the two programs it is made of."
---

# How Locus Code works

Locus Code is an agent: a model that is given tools and calls them in a
loop until the task is done. This page follows one message through that loop,
says what a session knows when it starts, and shows the two programs the
product is made of.

## One turn

A turn starts with your message and ends with the agent's answer.

1. **Your message goes to the model**, with the conversation so far, the
   project's instructions and a description of its tools.
2. **The model answers, or asks for tool calls**: read this file, run this
   command, change these lines.
3. **Each call passes the permission gate.** The mode, your rules and your
   hooks decide whether it runs, is put to you first, or is refused. The
   decision is written to the [audit log](audit.md).
4. **The tool runs in the engine**, on your machine, and its result goes
   back to the model.
5. **Steps 2 to 4 repeat** until the model answers without asking for a
   call. That answer ends the turn.

A turn can take one model call or a hundred. You can type while it runs: the
agent reads the message at its next step. Esc stops it where it is.
[Working with the agent](working.md) covers a turn from your side.

When the turn has ended, [the check of an answer](answer-check.md) puts the
answer next to what the tools returned, and a [goal](goals.md) sends the
agent on while its condition does not hold. The session is saved as it runs.

## What a session knows when it starts

A new session does not carry earlier conversations over. What it knows
about you and the project comes from files:

| What | Read from | Page |
|---|---|---|
| Instructions | `AGENTS.md` and `LOCUS.md`, from `~/.locus` and from the repository root down to the working directory | [Instructions and memory](memory.md) |
| Notes | the list of notes the agent kept in earlier sessions; one is read in full when the task touches it | [Instructions and memory](memory.md#notes-between-sessions) |
| Settings | your settings, the project's, and an administrator's | [Settings](settings.md) |
| Skills | the name and description of each skill; a skill is loaded when the task matches | [Skills](skills.md) |
| Tools | the built-in tools, and the tools of the MCP servers that are set | [What the agent can reach](tools.md), [MCP servers](mcp.md) |

Everything else it learns by reading the project with its tools, in the
turn that needs it. That is why a first question about a codebase starts
with reads and searches.

## The context window

The model reads a limited amount at once. The conversation, the tool results
and the instructions all take room in it, and the status row shows how full
it is. When it nears the limit, the older turns are summarized and the work
goes on. [Long conversations](context.md) says what is kept.

A subagent has a conversation of its own: what it reads stays there, and
only its report comes back. See [Subagents](subagents.md).

## Two programs, one product

The engine is Python: it runs the SDK's agent loop, the tools, the permission gate and the saved sessions. The client is TypeScript: the interface in the terminal.

{{ locus_diagram locus-code }}

- **Tools run in the engine.** The client draws what the engine reports and
  returns the person's decisions.
- **One protocol.** The two talk over the
  [Agent Client Protocol](https://agentclientprotocol.com), so an editor that
  speaks it can drive the same engine.
- **The released SDK underneath.** The engine uses `locus-sdk` as published,
  so a fix in the SDK reaches Locus Code and your agents together.

## Built on the Locus SDK

Locus Code is not a separate engine. Each thing it does in a session is a part of the SDK, the same part an agent of yours uses.

| In Locus Code | The SDK part behind it |
| --- | --- |
| The agent that plans, calls tools and answers | [`Agent` and its loop](../concepts/agent-loop.md) |
| Reading, editing, searching, the shell | [The coding harness](../harness.md) |
| Asking before a change, rules, the audit log | [The control layer](../concepts/control-layer.md) |
| Subagents | [`Subagent` and the multi-agent shapes](../concepts/multi-agent.md) |
| Hooks | [Hooks](../concepts/hooks.md) |
| Skills | [Skills](../concepts/skills.md) |
| MCP servers | [The MCP client](../concepts/mcp.md) |
| Saved sessions | [Checkpointers](../concepts/checkpointers.md) |
| The check of an answer | [GSAR, typed grounding](../concepts/gsar.md) |
| Any model behind one string | [Model providers](../concepts/models.md) |

So what you learn here carries over: a hook, a skill or a permission rule works the same way in an agent you ship.
