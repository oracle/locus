---
description: "Glossary of Locus Code: the words its documentation uses, from agent and audit log to worktree, each in a sentence with the page that explains it."
---

# Glossary

The words these pages use, each with the page that explains it.

| Word | Meaning |
|---|---|
| Agent | the model together with its tools and instructions, working in a loop. See [How Locus Code works](how-it-works.md) |
| Agent Client Protocol | the protocol the client and the engine speak, which an editor can speak too. See [The protocol](protocol.md) |
| Answer check | a second look at an answer against what the tools returned. See [The check of an answer](answer-check.md) |
| Approval | the dialog that puts a call to you before it runs. See [Working with the agent](working.md#approvals) |
| Artifact | a file the agent made for you to take away. See [Sessions](sessions.md#what-a-session-produced) |
| Audit log | every permission decision of a session, each chained to the one before. See [Audit log](audit.md) |
| Background work | a subagent or a command that runs while the session goes on. See [Background work](background.md) |
| Bypass | the mode that asks nothing, off unless you turn it on. See [Permission modes](permission-modes.md#bypass-permissions) |
| Checkpoint | the conversation as the model sees it, saved as the session runs. See [Files and folders](files.md#a-sessions-folder) |
| Client | the TypeScript program that draws the interface. See [How Locus Code works](how-it-works.md#two-programs-one-product) |
| Context window | how much a model reads at once. See [Long conversations](context.md) |
| Dedicated AI Cluster | an endpoint of your own in OCI Generative AI. See [Signing in, models and cost](models.md#dedicated-ai-clusters) |
| Effort | how hard a model thinks, on a model that has the setting. See [Signing in, models and cost](models.md#reasoning) |
| Engine | the Python program that runs the agent, the tools and the permission gate. See [How Locus Code works](how-it-works.md#two-programs-one-product) |
| Finding | one problem a review found. See [Sessions](sessions.md#what-a-session-produced) |
| Goal | a condition the agent works toward until a check says it holds. See [Goals](goals.md) |
| Hook | a program of yours the engine runs at a point in a session. See [Hooks](hooks.md) |
| Instruction file | `AGENTS.md` or `LOCUS.md`, read at the start of every session. See [Instructions and memory](memory.md) |
| Loop | a prompt that runs again on an interval. See [Loops and schedules](schedules.md) |
| MCP server | a program or a service that gives the agent more tools, over the Model Context Protocol. See [MCP servers](mcp.md) |
| Mention | `@` and a path, which puts a file into the message. See [The interface](interface.md#mentions) |
| Mode | how much the agent does without asking. See [Permission modes](permission-modes.md) |
| Never-run list | the commands refused in every mode. See [Permissions](permissions.md#commands-that-never-run) |
| Note | something the agent keeps from one session to the next. See [Instructions and memory](memory.md#notes-between-sessions) |
| Plan mode | the mode in which the agent only reads, then presents a plan. See [Permission modes](permission-modes.md#plan-mode) |
| Provider | the service a model is reached through. See [Connect a model](connect.md) |
| Rule | an `allow`, `ask` or `deny` entry that decides a call ahead of time. See [Permission rules](permission-rules.md) |
| Sandbox | the system's confinement of what a command reads, writes and reaches. See [Sandbox](sandbox.md) |
| Session | one conversation, saved as it runs. See [Sessions](sessions.md) |
| Skill | a procedure in a folder that the agent loads when a task calls for it. See [Skills](skills.md) |
| Subagent | a helper with a conversation of its own that reports back. See [Subagents](subagents.md) |
| Team | subagents and the playbook their lead follows. See [Teams and workflows](teams.md) |
| Tool | something the agent can call: read a file, run a command, search the web. See [Tools reference](tools-reference.md) |
| Trust | your word that a folder's own settings may take effect. See [Security](security.md#trust) |
| Turn | everything from your message to the agent's answer. See [How Locus Code works](how-it-works.md#one-turn) |
| Workflow | a saved program that runs tools and subagents in a fixed order. See [Teams and workflows](teams.md) |
| Worktree | a second checkout of a repository, on a branch of its own. See [Worktrees](worktrees.md) |
