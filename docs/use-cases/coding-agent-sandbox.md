---
title: A sandbox for AI coding agents
description: "Run AI coding agents in a sandbox: read, write, edit and shell tools in OCI GenAI Sandboxes, containers or SSH hosts, with risky commands held for a person."
---

# A sandbox for AI coding agents

A coding agent writes files and runs commands. On your own machine that means
a model with a shell. The SDK's coding harness gives an agent the usual coding
tools, read, write, edit, search and a shell, written once and run unchanged
on the host, in memory or inside a sandbox. A policy decides which commands
run, and which wait for a person.

{{ locus_diagram harness-sandbox }}

Every tool call passes one gate, `wrap`, before it reaches the backend. The
backend runs commands in the sandbox's shell under a timeout, moves files to
and from the workspace, and records each command as an `ExecRecord`.

## An agent in an OCI GenAI Sandbox

An OCI GenAI Sandbox is a managed, temporary Linux workspace in your OCI
tenancy, with its own file system, network namespace and process space.

```python
from locus.agent import Agent
from locus.control import ControlPolicy, gate_tool
from locus.harness import OCISandboxBackend, build_harness

backend = OCISandboxBackend.create("ocid1.generativeaiproject.oc1...", expiration="PT1H")
policy = ControlPolicy(
    require_verification_score=0.0, require_human_for=frozenset({"workspace.exec"})
)
harness = build_harness(
    backend,
    wrap=lambda tool, spec: gate_tool(tool, policy=policy, action=spec),
)
agent = Agent(
    model="oci:openai.gpt-oss-120b",
    tools=harness.tools,
    system_prompt=harness.prompt_fragment,
)
try:
    result = agent.run_sync("Add pytest tests for calc/ and run them.")
    print(result.message)
finally:
    backend.close()
```

The model writes files, runs the tests and reads the output, all inside the
sandbox. This policy holds for a person every shell command that is not
shown to only read, and every file change inside a `.git` folder. Reads and
other writes go through.

## Choose where the code runs

The tools are the same everywhere; only the backend changes.

| Backend | Where the agent works |
|---|---|
| `OCISandboxBackend` | an OCI GenAI Sandbox in your tenancy |
| `OCIContainerInstanceBackend` | an OCI Container Instance, over SSH |
| `OpenShellBackend` | an NVIDIA OpenShell sandbox behind a gateway |
| `SSHSandboxBackend` | any host with `sshd` |
| `E2BBackend`, `DaytonaBackend` | a hosted sandbox service |
| `LocalBackend` | your machine, files confined to one directory, not isolated |
| `MemoryBackend` | an in-memory file tree, for tests |

## Commands are classified before they run

Every shell line is parsed for the programs it actually runs, including behind
`sudo`, `sh -c` or `$(...)`, and tagged: destructive, a force-push, network
access, remote code and more. A line the parser cannot read counts as unknown,
never harmless. Your policy matches on those tags, so "hold anything
destructive" or "never force-push" is one rule, applied by the runtime rather
than requested in a prompt.

The classification reads the text of a line, so it decides what a person is
asked about. It does not confine a command once it runs. That is the
sandbox's part, and the reason the agent works in one:
[what the labels do not do](../harness.md#what-the-labels-do-not-do).

Without the `wrap` gate the tools are ungated. That is fine for a throwaway
sandbox that is itself the boundary, and wrong for a host shell, which the
harness warns about.

## Go further

- [The coding harness](../harness.md): every tool, the single-gate rule and the
  command tags
- [OCI GenAI Sandboxes](../harness/oci-sandbox.md): prerequisites and
  lifecycle
- [Sandbox backends](../harness/backends.md): limits, evidence and bringing your
  own backend
- [NVIDIA OpenShell](../harness/openshell.md)
