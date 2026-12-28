---
title: The coding harness
description: "The coding harness: read, write, edit, search and shell tools for coding agents, run unchanged against local, OCI or OpenShell sandboxes."
---

# The coding harness (`locus.harness`)

`locus.harness` is the toolset a coding agent works with — read, write,
edit, search, a shell — written once against a workspace protocol and run
unchanged on the host, in memory, or inside a sandbox:
[OCI GenAI Sandboxes](harness/oci-sandbox.md) in your tenancy,
[OCI Container Instances](harness/backends.md#oci-container-instances),
[NVIDIA OpenShell](harness/openshell.md) behind a gateway, any host over
[SSH](harness/backends.md#ssh), or a hosted sandbox service. locus-code is
an UI over it; the gateway runs the same tools inside OpenShell sandboxes.

!!! example "Use case"
    [A sandbox for AI coding agents](use-cases/coding-agent-sandbox.md): file and shell tools in a sandbox, with destructive commands held for a person.

## Build a harness

```python
from locus import Agent
from locus.control import ControlPolicy, gate_tool
from locus.harness import LocalBackend, build_harness

policy = ControlPolicy(
    require_verification_score=0.0, require_human_for=frozenset({"workspace.exec"})
)
harness = build_harness(
    LocalBackend("."),
    wrap=lambda tool, spec: gate_tool(tool, policy=policy, action=spec),
)
agent = Agent(model=model, tools=harness.tools, system_prompt=harness.prompt_fragment)
```

`build_harness(backend, *, tools=None, wrap=None, config=None)` returns a
`Harness`:

- `tools` — the built tools, already wrapped.
- `specs` — each tool's `ActionSpec`, by name.
- `prompt_fragment` — what the model needs to know: where the workspace is,
  whether commands run on the host, the read-before-edit rule, the shell's
  timeouts.
- `context` — the session state the tools share: the backend, the read
  ledger, the todo list.
- `preview(name, arguments)` — the diff a file-changing call would make,
  without making it. A gate that shows a person the change before approving
  it calls this.

`tools` picks by name. The default is `DEFAULT_TOOLS` — everything but
`apply_patch` and `fetch_tool_result`, and without the shell tools on a
backend that has no shell. `fetch_tool_result` joins the set when the
config names a `result_store`.
`PATCH_TOOLS` swaps `edit`, `multi_edit` and `write` for `apply_patch`, the
format the GPT family is trained on;
`locus.models.profiles.profile_for(model).edit_format` says which a model
wants.

`HarnessConfig` holds the behaviour: whether a change needs a read first,
the shell's default and maximum timeouts, what happens at a timeout
(`"background"` keeps the command under a handle, `"kill"` stops it), how
much output the model sees, whether the model can see images, a
`ToolResultStore` for output too long to show, and the `on_exec` /
`on_change` hooks. With a store, the default tool set also includes
`fetch_tool_result`, which pages a stored output back by the key its
note names.

## The single-gate rule

Tool bodies never call a gate. `wrap` is the one place governance is
applied, and it is applied to every tool. Locally that is
`locus.control.gate_tool`; the gateway passes its own. Both see the same
`Action` for the same call, because the labels come from
`locus.harness.labels`:

| Kind | Tools |
| --- | --- |
| `workspace.read` | read, ls, glob, grep, bash_output, todo_write, todo_read, and a `bash` line shown to only read |
| `workspace.write` | write, edit, multi_edit, apply_patch, notebook_edit |
| `workspace.exec` | every other `bash` line, write_stdin, kill_shell, and a file change inside a `.git` folder |
| `network` | reserved for the web tools |

A `bash` line is read with `locus.control.shell.parse_command`: the programs
it runs, behind wrappers such as `sudo`, `env`, `timeout` and `flock`, behind
shell keywords, after `xargs`, `find -exec` and `sh -c`, and inside `$(...)`.

Each line is tagged with what it does: `exec:destructive`, `exec:vcs-push`,
`exec:force-push`, `exec:network`, `exec:remote-code`, `exec:shutdown`,
`exec:check` (tests and linters), `exec:never` (the never-allow floor),
`exec:background`. Every action also carries the tool's name as a tag, and
the path, the command or the files of a patch as its asset.

### What counts as a read

A `bash` line is `workspace.read` only when the reader is sure of it:

- Every program on the line is on the read-only list, named by its bare
  name in the letter case it is installed in. `./cat` and `CAT` are not
  `cat`.
- Nothing is run in the background, substituted, redirected into a file or
  started through a wrapper.
- A program whose options can write or run something, such as `find`,
  `sort`, `sed` or `git`, is given only options known to change what is
  printed.
- The shell passes that program's words on as written. A variable, a
  file-name pattern or a brace group among them makes the line
  `workspace.exec`. `ls *.py` stays a read, because no option of `ls`
  writes.

Anything the reader does not model is `workspace.exec` with `exec:unparsed`:
unknown, never harmless. That covers an unbalanced quote, `$'...'` quoting,
a quote inside `${...}` and a here-document delimiter the shell would
expand.

A file change that names a path inside a repository's `.git` folder is
`workspace.exec` with `exec:vcs-control`, not `workspace.write`. Hooks and
configuration there decide which programs a later `git` command starts.

### What the labels do not do

The labels decide which calls a policy holds for a person. They do not
confine a command that runs.

The reader works on the text of a line. It does not know what a variable
holds, what an alias, a shell function or a script does, or what a started
program goes on to do. A read-only program is trusted to only read, and
`git` still reads its repository's own configuration.

What an admitted command can reach is decided by the backend it runs in.
`LocalBackend` is the host: its file tools are confined to the root, its
shell is not. Use a sandbox backend when a command must not reach beyond
the workspace.

**Without `wrap`, the tools are ungated.** They read, write and run
commands with nothing between the model and the workspace. That is right
for a test, or for a throwaway sandbox that is itself the boundary. It is
not right for a host shell, and `build_harness` logs a warning when you ask
for that.

## Backends

Every backend implements `WorkspaceBackend`, which extends the deepagent
`BackendProtocol` (so a workspace also serves the deepagent filesystem
tools), and `SandboxBackend` over it: a lifecycle (`start`, `stop`,
`close`), declared `limits` and evidence hooks, described on the
[sandbox backends](harness/backends.md) page with the conformance kit that
checks a backend of your own. Paths are relative to the backend's root or
absolute inside it, and they name the same files the backend's shell sees.
Recursive walks skip `.git`, `node_modules` and the other `SKIP_DIRS`.

| Backend | Where | Isolated | Shell |
| --- | --- | --- | --- |
| `LocalBackend(root)` | the host, files confined to `root` | no — labelled `UNISOLATED: host shell` | yes, each command in its own process group |
| `MemoryBackend(files)` | a dict | yes | no |
| `SessionBackend(session, root=...)` | any sandbox, through `SessionLike` | yes, unless you say otherwise | yes, over `exec` |
| `OpenShellBackend(client, sandbox, workspace=...)` | an NVIDIA OpenShell sandbox, root `/sandbox` | yes | yes, over `exec_stream` |
| `OCISandboxBackend(client, sandbox_id, region=...)` | an OCI GenAI Sandbox, root `/workspace` | yes | yes, over `run_sandbox_command_and_stream` |
| `SSHSandboxBackend.connect(host, ...)` | any host with `sshd` | yes, unless it is this machine | yes, over SSH with a watchdog on the host |
| `OCIContainerInstanceBackend.create(compartment, subnet, ...)` | an OCI Container Instance, root `/workspace` | yes | yes, over SSH, through an OCI Bastion when asked |
| `E2BBackend`, `DaytonaBackend` | a hosted sandbox service | yes | yes, over the service's client |

A backend is also chosen by name: `open_sandbox(SandboxSpec(backend="ssh",
options={"host": ...}))`, with limits and a warm-pool hint on the spec.

### Bring your own sandbox

A sandbox needs three methods to be a workspace:

```python
class MySandbox:
    def exec(self, command: str, *, timeout: float) -> tuple[int | None, bytes]: ...
    def upload_file(self, path: str, data: bytes) -> None: ...
    def download_file(self, path: str) -> bytes: ...


backend = SessionBackend(MySandbox(), root="/workspace", label="mysandbox:dev")
```

Everything else is a short POSIX shell script run with `exec`: stat, windows
of a long file, listings, search (ripgrep when the sandbox has it, `grep -P`
otherwise). Background commands are process groups the sandbox owns, started
with `setsid`, with their output in a file and their input on a FIFO, so
nothing has to stay connected while they run. The sandbox needs `sh`,
coreutils or busybox, `find`, `grep` and `awk`.

A macOS or BSD host works where its tools differ from a Linux image's:
`stat` is asked in whichever form it takes, and `setsid` is used when
present and is not required.

The `glob` and `grep` tools start a ripgrep only from a folder of the
`PATH` that lies outside the workspace root, by its absolute path. One
inside the workspace is not used; the search falls back to the walk.

### Sandboxes that ship ready to use

- **[OCI GenAI Sandboxes](harness/oci-sandbox.md)**: `OCISandboxBackend`, an
  isolated, expiring Linux workspace in your OCI tenancy, created from a
  Generative AI project. `pip install "locus-sdk[oci-sandbox]"`.
- **[OCI Container Instances](harness/backends.md#oci-container-instances)**:
  `OCIContainerInstanceBackend`, a container on serverless compute in your
  subnet, provisioned by the backend and worked in over SSH, through an OCI
  Bastion for a private subnet. `pip install "locus-sdk[oci-container]"`.
- **[NVIDIA OpenShell](harness/openshell.md)**: `OpenShellBackend`, a sandbox
  behind an OpenShell gateway, with provider credentials the sandbox never
  holds. `pip install "locus-sdk[openshell]"`.
- **[SSH](harness/backends.md#ssh)**: `SSHSandboxBackend`, any host you can
  log into, with a jump host when there is one. `pip install "locus-sdk[ssh]"`.
- **[E2B and Daytona](harness/backends.md#e2b-and-daytona)**: thin adapters
  over the two services' clients. `pip install "locus-sdk[e2b]"` or
  `"locus-sdk[daytona]"`.

## Evidence

Every command the harness runs produces an `ExecRecord`: the command and its
output by SHA-256, the exit status, duration, whether it timed out or was
truncated, and the backend label. Digests, not text: a command line can hold
a token and its output can hold anything. Records are emitted as
`harness.exec` on the event bus (a no-op outside a run) and handed to
`HarnessConfig.on_exec`.
