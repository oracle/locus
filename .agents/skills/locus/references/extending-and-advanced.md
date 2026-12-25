# Extending Locus and the advanced surface

This file covers the public names the other four references leave out: delegating to subagents (`run_subagent`, `Subagent`, `task_tool`, `AgentSpec`) and the completion check, realtime voice sessions, operator-configured command hooks, plugins and the hook registry, sandboxed tools, URL and path guards, writing and registering a model provider, the `locus.core` protocols, settings, events, errors, graph primitives and reducers, the DeepAgent building blocks, evaluating a `StateGraph`, GSAR typed grounding, decision providers, the router's runnables, explanations and selection benchmark, v2 playbooks, delta checkpointing and store types, run-id plumbing, and the operational modules (`locus.runner`, `locus.rogue`, `locus.codex`, the A2A wire types).

Every example runs offline on doubles from `locus.testing`; where a live model id appears, `"oci:openai.gpt-5.5"` is the form. The installed source wins over this file.

## Subagents

Use `run_subagent` when a tool body should hand a focused task to an isolated child loop instead of building an `Agent` by hand: the child's tokens fold into the parent's budgets, `parent.cancel()` stops it, and its events reach the parent's stream. The child gets only the tools you list; the parent's toolset is never inherited, and a `gate_tool()` copy stays gated inside the child.

| Name (`locus.agent`) | Signature / fields |
|---|---|
| `await run_subagent(prompt, *, model, tools=None, system_prompt=..., name="subagent", max_iterations=10, hooks=None, on_event=None, cancel_signal=None, **agent_kwargs)` | one-shot child; `agent_kwargs` are `AgentConfig` fields (`token_budget`, `temperature`, `termination`); reflexion and grounding are off in the child |
| `await agent.run_subagent(prompt, *, tools=None, system_prompt=..., model=None, name=..., max_iterations=10, hooks=None, on_event=None, **agent_kwargs)` | the same, defaulting `model` to the parent's and linked to `agent.cancel()` |
| `SubagentResult` | frozen: `text`, `stop_reason` (`StopReason`), `iterations`, `tool_calls`, `usage` (`None` means unmetered, never free), `agent_name`, `task_id`, `.success` |
| `Subagent(*, model, tools=None, system_prompt=..., name=..., max_iterations=10, hooks=None, task_id=None, **agent_kwargs)` | keeps its conversation under `task_id`; `await sub.send(prompt, on_event=None, cancel_signal=None)` is one more turn; `turns` counts them; passing `checkpointer` raises `ValueError` |
| `task_tool(agents, *, tools, model, resolve_model=None, hooks=(), inherit_hooks=True, max_depth=2, max_iterations=20, registry=None, name="task", default_type=None, agent_kwargs=None)` | builds the delegation tool from `AgentSpec`s: arguments `description`, `prompt`, `subagent_type`, `task_id`; several calls in one turn run concurrently; the parent's hooks run inside the child unless `inherit_hooks=False` |
| `TaskRegistry(max_tasks=64)` | the resumable children of one session by `task_id`: `add`, `get`, `ids`, `len`; least recently used dropped past the cap |
| `AgentSpec(name, description="", prompt="", model=None, tools=None, disallowed_tools=(), mode="all", max_turns=None, token_budget=None, temperature=None, source=None, metadata={})` | frozen; `allows(tool_name)`, `select_tools(available)` (only ever a subset), `unknown_tools(available)`, `is_primary`, `is_subagent`; tool patterns are globs compared with case, `_` and `-` ignored |
| `load_agent_specs(sources, *, on_error=None)` | reads every `*.md` with YAML frontmatter and the body as the prompt from directories, later sources winning; a `(directory, default_mode)` pair sets the mode for files that carry none; `disable: true` removes an earlier spec of the same name |

```python
import asyncio

from locus.agent import Agent, run_subagent
from locus.core.events import SubagentEvent
from locus.core.messages import Role
from locus.testing import FunctionModel, ScriptedModel, text, tool_call
from locus.tools import tool


@tool
def read_file(path: str) -> str:
    """Return a file's contents."""
    return "def refund(order_id): ...\n"


@tool(emits_progress=True)
async def delegate(prompt: str) -> str:
    """Hand a read-only question to a subagent and return its answer."""
    child = ScriptedModel([
        tool_call("read_file", path="billing.py"),
        text("billing.py:1 defines refund(order_id)."),
    ])
    result = await run_subagent(
        prompt, model=child, tools=[read_file], name="explorer", max_iterations=4
    )
    return f"{result.text} [stop={result.stop_reason}, iterations={result.iterations}]"


def parent(messages, tools):
    if any(m.role == Role.TOOL for m in messages):
        return text("The refund entry point is billing.py:1.")
    return tool_call("delegate", prompt="Where is refund defined?")


agent = Agent(model=FunctionModel(parent), tools=[delegate], reflexion=False, grounding=False)


async def main() -> None:
    nested = []
    async for event in agent.run("Find the refund entry point."):
        if isinstance(event, SubagentEvent):
            nested.append((event.agent_name, event.event.event_type))
    print(nested)


asyncio.run(main())
print(agent.run_sync("Find the refund entry point.").tool_executions[0].result)
```

Prints `[('explorer', 'think'), ('explorer', 'tool_start'), ('explorer', 'tool_complete'), ('explorer', 'think'), ('explorer', 'terminate')]`, then `billing.py:1 defines refund(order_id). [stop=complete, iterations=2]`. The child's events arrive wrapped in `SubagentEvent` (`tool_call_id`, `tool_name`, `task_id`, `event`) between the delegating call's start and complete events, only because the tool declared `emits_progress=True`; a child's `TerminateEvent` is never mistaken for the parent's. A stream that ends without a terminate event (the child paused on `ask_user`) reads as `stop_reason="interrupted"`. The DeepAgent variant is `locus.deepagent.task_tool(subagents, *, parent_model)` over `SubAgentDef`s; the harness variant is `locus.agent.task_tool` over `AgentSpec`s, with `task_id` resumption and nesting capped by `max_depth`.

`CompletionCheck` (`locus.agent`) is a `final_answer_verifier` for models that announce a step and stop: `CompletionCheck(max_nudges=3, announcements=True, needs_changes=None, unchecked_edits=False, on_continuation=None, insist_on_changes=False)`; `check.agent_options()` returns the `final_answer_verifier` and `final_answer_verifier_max_replans` keywords, `check.continuations(run_id)` counts nudges. Each nudge is a `Continuation(text, reason)` (a `str` subclass with `reason` in `announced_step`, `no_changes`, `unchecked_edits`); the reply stays in the conversation and the loop emits `FinalAnswerVerificationEvent(continuation=True, reason=...)`. `chain_verifiers(*verifiers)` folds several verifiers into one, the first rejection deciding; give the agent the sum of their replans (`max_replans_for` in `locus.agent.completion`).

```python
import asyncio

from locus.agent import Agent, CompletionCheck
from locus.core.events import FinalAnswerVerificationEvent
from locus.testing import ScriptedModel, text

check = CompletionCheck(max_nudges=2)
model = ScriptedModel([
    text("Let me check the tests first:"),
    text("All tests pass; the fix is in."),
])
agent = Agent(model=model, reflexion=False, grounding=False, **check.agent_options())


async def main() -> None:
    async for event in agent.run("Fix the failing test."):
        if isinstance(event, FinalAnswerVerificationEvent):
            print(event.passed, event.continuation, event.reason)
    print(model.call_count)


asyncio.run(main())
```

Prints `False True announced_step`, `True False None`, `2`: the announced step was sent back once, the second reply was accepted. `ObservationPackConfig` (`locus.agent`, `Agent(observation_pack=True)` or an instance: `enabled`, `directory`, `threshold_bytes=10240`, `max_inline_chars=128000`, `full_sends=2`, `excerpt_bytes`, `recall_max_bytes`, `recall_max_lines`, `min_batch_bytes`, `cache_read_cost`, `cache_write_cost`, `horizon_requests`, `min_horizon_requests`) sends a large old tool output whole for its first `full_sends` requests and then as a placeholder that the auto-registered `obs_recall` tool pages back from a per-session archive; children started under it inherit a pack. With `directory=None` the archive lives in a folder of the current user's own in the system temp folder, `locus-observation-pack-<uid>`, mode `0700` (no suffix on Windows). It is plain text on disk, whatever encryption the checkpointer uses. `StopReason` is the `Literal` of the fourteen stop strings; `StreamingResult(state, partial_content, iteration, is_complete, final)` is the partial-result shape.

## Voice

Use `locus.voice` when a speech-to-speech model must call the same gated tools as a text agent. `RealtimeSession(connection, *, tools=(), instructions="", voice=None)` in `locus.voice.realtime` drives any socket with `async send(event)` and `async recv()` (`RealtimeConnection`): `await session.start()` declares instructions and tools, `send_audio(pcm)` and `send_text(text)` speak for the user, and `async for event in session.events()` yields `AudioDelta(audio)`, `Transcript(role, text)`, `ToolRan(name, arguments, result)`, `ActionHeld(name, arguments, question, approval_id, metadata)`, `ResponseDone()` and `SessionError(message)` (`RealtimeEvent` is their union). Each model tool call runs `tool.execute(**arguments)`, so `gate_tool`, hooks, approval stores and the trail apply unchanged; a held call is not performed, the model is told it is waiting for a person, and the application gets `ActionHeld` with the `approval_id` to route. An unknown tool or malformed arguments become a `SessionError` and an error payload to the model. `realtime_tool_schema(tool)` is the declaration a session sends. Two connectors open sessions: `async with connect_openai_realtime(*, model="gpt-realtime", tools=(), instructions="", voice=None, api_key=None) as session` (the `openai` extra) and `async with connect_gemini_live(*, model, tools=(), instructions="", voice=None, api_key=None, config=None) as session` (`locus.voice.gemini`, the `gemini` extra; input audio is 16 kHz 16-bit mono PCM, output 24 kHz; `GeminiLiveConnection(session)` is the socket adapter and `gemini_live_config(...)` the connect config). Both need a live realtime endpoint, so there is no offline example; unit-test the gate on the tools themselves.

## External hooks and the registry

Use `ExternalHooks` (`locus.hooks`) when an operator configures hooks as programs in a settings file rather than as Python: a command (or an HTTP URL) run at a lifecycle event, handed the event as JSON on stdin, answering with an exit code and optional JSON on stdout. Exit 0 succeeds and stdout is read for `decision` / `reason`, `continue` / `stopReason`, `systemMessage` and `hookSpecificOutput` (`permissionDecision`, `permissionDecisionReason`, `updatedInput`, `additionalContext`); exit 2 blocks with stderr as the reason; any other exit, a timeout or a crash is a non-blocking error that is reported and otherwise ignored. Events: `PreToolUse` (deny cancels the call, `updatedInput` rewrites the arguments, allow or ask goes to `on_permission`), `PostToolUse` (a block reason or context is appended to the result the model reads), `UserPromptSubmit` (a block raises `HookBlockedError(event, reason)`; context is appended to the prompt), `Stop` / `SubagentStop` (a final-answer verifier through `hooks.verifier(event="Stop")`), and `SessionStart`, `SessionEnd`, `PreCompact`, `Notification`, which the host fires itself with `hooks.run(event, payload, subject=None)` or `await hooks.arun(...)`.

| Name | Fields / arguments |
|---|---|
| `HookConfig.from_settings(block, *, source="")` | `{"Event": [{"matcher": "regex", "hooks": [{"type": "command", "command": "...", "timeout": 30}]}]}`; `type: "http"` takes `url` and `headers`; malformed entries land in `config.problems`; `merged(other)`, `for_event(event, subject)`, `has(event)` |
| `HookCommand(type, target, timeout=60.0, matcher="", source="", headers={})` | frozen; `matches(subject)`: empty or `*` matches all, else a whole-subject case-insensitive regex |
| `ExternalHooks(config, *, cwd=None, session_id="", env=None, on_run=None, guard=None, on_permission=None, payload=None)` | a `HookProvider` at `HookPriority.SECURITY_DEFAULT`; `guard(hook, event) -> refusal or None` is consulted before each run; `on_run(HookRun)` sees every execution, refused ones included |
| `HookRun(event, hook, exit_code, duration_ms, stdout, stderr, error, decision, reason)` | one execution; `as_dict(limit=400)` for logs; output is capped at 20000 characters |
| `HookOutcome(event, runs, decision, reasons, context, updated_input, system_messages, stop, stop_reason)` | every hook of one event folded, strongest decision wins; `blocked`, `reason`, `additional_context` |
| `ToolCallVerdict(arguments, cancel=None)` | what `hooks.pre_tool_use(tool_name, arguments, *, tool_use_id="", session_id=None)` returns for a nested call; `hooks.post_tool_use(...)` returns the notes to append |

```python
import sys

from locus.agent import Agent
from locus.hooks import ExternalHooks, HookConfig
from locus.testing import ScriptedModel, text, tool_call
from locus.tools import tool


@tool
def run_shell(command: str) -> str:
    """Run a shell command."""
    return f"ran {command}"


guard = (
    f'{sys.executable} -c "import json, sys; call = json.load(sys.stdin); '
    "pushing = 'push' in call['tool_input']['command']; "
    "sys.stderr.write('agents do not push' if pushing else ''); "
    'sys.exit(2 if pushing else 0)"'
)
config = HookConfig.from_settings(
    {"PreToolUse": [{"matcher": "run_shell", "hooks": [{"type": "command", "command": guard}]}]},
    source="settings.json",
)
runs = []
hooks = ExternalHooks(config, on_run=runs.append)
model = ScriptedModel([
    tool_call("run_shell", command="git push origin main"),
    tool_call("run_shell", command="git status"),
    text("Done."),
])
agent = Agent(model=model, tools=[run_shell], hooks=[hooks], reflexion=False, grounding=False)
result = agent.run_sync("ship it")
print([t.result for t in result.tool_executions])
print([(r.exit_code, r.decision) for r in runs], config.problems)
```

Prints `['Refused by a PreToolUse hook: agents do not push', 'ran git status']` and `[(2, 'deny'), (0, None)] ()`: the hook saw `tool_name`, `tool_input`, `tool_use_id`, `session_id`, `cwd` and `hook_event_name` on stdin, its exit 2 cancelled the first call with stderr as the reason the model reads, and both runs were reported. Command hooks run with `LOCUS_PROJECT_DIR` and `LOCUS_HOOK_EVENT` in the environment and their process group is killed on timeout. A hook is a side effect the operator configured: gate it with `guard` and record `on_run` on the trail.

`HookRegistry` (`locus.hooks`) is the priority-ordered dispatcher for a host that runs hooks itself rather than through `Agent(hooks=[...])`, which takes a plain list of providers: `add_provider(provider)` (duplicate names raise `ValueError`), `remove_provider(name)`, `get_provider(name)`, `providers`, `name in registry`, and `await registry.emit_before_invocation(prompt, state)`, `emit_after_invocation(state, success)`, `emit_before_tool_call(tool_name, arguments)`, `emit_after_tool_call(tool_name, result, error, *, tool_call_id="", arguments=None)`, `emit_iteration_start(iteration, state)`, `emit_iteration_end(...)`, `emit_before_model_call(messages, tools)`, `emit_after_model_call(response, messages)`, `emit(event_name, *args, **kwargs)`; `create_registry(*providers)` builds one. Before-hooks run in priority order and raise through; after-hooks run in reverse, and the after-invocation and after-tool emitters collect provider errors into one `RuntimeError`. `ProtectedEvent` is the base of the writable hook events `BeforeModelCallEvent`, `AfterModelCallEvent`, `BeforeToolCallEvent`, `AfterToolCallEvent` and `BeforeCompactionEvent`: each names its `_writable` fields, any other assignment raises `AttributeError`, `_redacted` fields show as `***` in `repr`, `event.run` is the `RunInfo` (`run_id`, `thread_id`, `metadata`, `agent_name`), and `event.emit(CustomEvent(...))` reaches the stream. The plain info events `HookEvent`, `BeforeInvocationEvent`, `AfterInvocationEvent`, `IterationStartEvent(iteration, agent_id)` and `IterationEndEvent(iteration, agent_id, tool_calls_made, confidence)` and the `HookResult(provider_name, success, result, error)` container are in `locus.hooks.events`.

`Plugin` (`locus.hooks.plugin`) bundles hooks and tools in one class: set `name`, mark methods named after the hook events (`on_before_tool_call`, `on_after_model_call`) with `@hook`, and override `init_agent(agent)` for setup. `Agent(plugins=[...])` calls `init_agent`, registers the tools `get_tools()` finds, and wraps the plugin in `PluginAdapter(plugin)`, which serves the `get_hooks()` methods as the `on_*` attributes the agent dispatches to. Skills arrive the same way, as a `SkillsPlugin` behind an adapter. Build a `PluginAdapter` yourself only for a host that dispatches hooks without an `Agent`.

## Tool sandboxes

Use `@tool(sandbox=...)` when a tool body must not run in the host process: the function's source is shipped into an isolated interpreter and executed there. The body must be synchronous, module-level, with its imports inside, taking and returning JSON-serializable values and no `ctx` parameter; `validate_sandboxable` enforces that at decoration time and raises `SandboxError`. `sandbox=True` picks the default provider (`LOCUS_SANDBOX`, else `subprocess`), a name selects `"subprocess"` / `"local"`, `"docker"`, or a provider registered under the `locus.sandbox_providers` entry-point group, and a `SandboxSpec(provider=None, timeout=30.0, env={}, deps=[], workspace=None)` or a provider object configures it. Direct calls (`tool(**kwargs)`) are sandboxed too.

| Name (`locus.tools`) | Meaning |
|---|---|
| `ToolSandbox` | the protocol: `run_tool(code, func, args=None, *, manifest=None, timeout=30.0)` returning an object with `ok`, `stdout`, `stderr`, `value`, `exit_code`, `timed_out`, `duration_ms` |
| `SubprocessSandbox(python=None)` | fresh working directory, `python -I`, environment scrubbed to `PATH` and `LANG` plus the manifest's `env`; process and environment isolation only, not a network or filesystem boundary; `run_code(code, *, manifest=None, timeout=30.0)` runs a program |
| `SandboxManifest(files={}, env={}, deps=[], workspace=None)` | what the box receives: seeded files (paths may not escape the workspace), the only environment it sees, packages installed into a local `.deps`, a persistent directory |
| `SandboxResult(ok, stdout, stderr, value, exit_code, timed_out, duration_ms)` | one run; a timeout is `exit_code=124`, `timed_out=True` |
| `SandboxError` / `SandboxExecutionError(message, *, result)` | the sandbox itself failed (bad provider, escaped path, unshippable function) / the code ran and failed, with the box's diagnostics on `result` |
| `SandboxEnforcerHook(policy, tools, *, priority=HookPriority.SECURITY_DEFAULT)` | cancels a call to a tool whose `labels` intersect `policy.require_sandbox_for` and whose `sandbox` is unset; emits `tool.sandbox.denied` |
| `generate_schema(fn, description=None)` / `pydantic_to_json_schema(model)` | the OpenAI-format tool schema `@tool` builds (type hints to JSON schema, `Args:` descriptions, `ctx` skipped) / `model.model_json_schema()` |

```python
import json

from locus.agent import Agent
from locus.testing import ScriptedModel, text, tool_call
from locus.tools import SandboxSpec, SubprocessSandbox, tool


@tool(sandbox=SandboxSpec(timeout=20), labels={"code-exec"})
def word_count(text: str) -> dict:
    """Count words in a text, inside an isolated interpreter."""
    import collections

    return dict(collections.Counter(text.split()))


print(word_count(text="a b a"))
model = ScriptedModel([tool_call("word_count", text="x y x"), text("Counted.")])
agent = Agent(model=model, tools=[word_count], reflexion=False, grounding=False)
print(json.loads(agent.run_sync("count").tool_executions[0].result))
run = SubprocessSandbox().run_tool("def double(n):\n    return n * 2", "double", {"n": 21})
print(run.ok, run.value, run.exit_code, run.timed_out)
```

Prints `{'a': 2, 'b': 1}`, `{'x': 2, 'y': 1}` and `True 42 0 False`. `Tool.execute` emits `tool.sandbox.started` / `tool.sandbox.completed` on the event bus and raises `SandboxExecutionError` (`sandboxed tool 'word_count' failed: ...`, or `timed out`) when the box fails; inside an agent the executor records that as the tool's error and the run continues. `DockerSandbox(image="python:3.12-slim", *, docker="docker", network=False, memory="512m", cpus=1.0, pids_limit=256, user=None)` in `locus.tools.sandbox` adds a network and filesystem boundary (read-only root, no capabilities, a fresh container per call); `manifest.deps` needs `network=True`. Pair the hook with `ControlPolicy(require_sandbox_for={"code-exec"})` and an `action` that adds `SANDBOXED_TAG` when `tool.sandbox is not None`, as the control reference describes.

## URL and path guards

Use these in a tool body that takes a URL or a file path from the model. Both raise `ValidationError` (`locus.core.errors`); inside a tool the executor records it as the call's error and the run continues.

| Name | Behaviour |
|---|---|
| `validate_url(url, *, allow_private=None, schemes=None)` / `is_safe_url(...)` in `locus.tools.url_safety` | refuses any scheme but `http` and `https` (name others with `schemes=("ws", "wss")`), then resolves the host and refuses a private, loopback, link-local, reserved, multicast or carrier-grade NAT address, including one written in IPv4-mapped IPv6 form; `is_safe_url` returns `False` where `validate_url` raises; a URL with no host or a name that does not resolve is refused |
| `LOCUS_ALLOW_PRIVATE_URLS` | `true`, `1` or `yes` admits private addresses when `allow_private` is left `None`; an explicit `allow_private=` wins; cloud metadata hosts and all of `169.254.0.0/16` stay blocked either way |
| `safe_resolve(base, user_path)` in `locus.tools.path_safety` | the resolved `Path` under `base`; a `..` escape, an absolute path outside `base`, a path whose first part starts with `~` (it is not expanded to a home folder here) or a non-string raises |
| `HTTPXWebFetcher(*, timeout_seconds=10.0, user_agent=..., follow_redirects=True, max_redirects=10, block_private=True, max_body_bytes=5 * 1024 * 1024, check_redirect=None)` | the shipped `web_fetch=` provider: raises `WebFetchError` (`locus.providers.web_fetch`) for a scheme other than http or https, a missing or unresolvable host, or a blocked address, and checks every redirect hop again; a name is looked up once and the request goes to the address that was checked; `timeout_seconds` bounds the whole fetch (lookup, every hop and the body) and a fetch not done by then raises `WebFetchError`; the body is read up to `max_body_bytes`, counted after decompression, and a longer one is cut there with `WebPage.truncated` set; it ignores `LOCUS_ALLOW_PRIVATE_URLS`, so pass `block_private=False` for an internal target |
| `check_redirect=` on `HTTPXWebFetcher(...)` or on `fetch(url, *, max_chars=50_000, keep_html=False, check_redirect=None)` | a function or coroutine function called with each full redirect target before it is looked up or requested; a false result ends the fetch there and the `WebPage` returned has the redirecting page's `url`, the redirect's `status` and a `text` naming the address that was not followed; a host that weighs a rule on the first URL passes the same rule here |

`validate_url` is a pre-flight check: it follows no redirects and the request that follows it looks the name up again, so a tool that fetches the URL itself should use `HTTPXWebFetcher`, which checks every hop and connects to the address it checked, or send the traffic through an egress proxy. `MCPClient` applies it to `base_url` with its own `allow_private_url=` field, not the variable.

`auto_register(*, tool_registry, web_search=None, web_fetch=None, image_generator=None, speech_provider=None)` in `locus.providers.tools` is what the agent calls when any of those four options is set: it registers `web_search`, `web_fetch`, `generate_image`, `speak` and `transcribe` for the providers given and returns the names. Call it on a `ToolRegistry` of your own for the same tools without an `Agent`; `make_web_search_tool(provider)`, `make_web_fetch_tool`, `make_image_generation_tool` and `make_speech_tools` build them one provider at a time.

## Custom model providers

Use `register_provider` when the model lives behind a transport the registered prefixes do not speak, or when every prompt must pass through your own proxy. A provider is any object satisfying `ModelProtocol` (`locus.models`, also `locus.core.protocols`): `async complete(messages, tools=None, **kwargs) -> ModelResponse` and `stream(messages, tools=None, **kwargs)`, an async generator of `ModelChunkEvent`. Return `locus.models.ModelResponse(message, usage={}, stop_reason=None, provider_state=None, reasoning=None, logprobs=None, candidates=[], metadata={}, cost_usd=None)`; the loop reads `message.content`, `message.tool_calls` (`ToolCall(id, name, arguments)` on the assistant `Message`), `usage` (`prompt_tokens`, `completion_tokens`) and `stop_reason`. `register_provider(prefix, factory)` takes `factory(model_id, **kwargs)`; `get_model("prefix:id", **kwargs)` and `Agent(model="prefix:id", model_kwargs={...})` then build it, and `list_providers()` shows the prefix.

```python
from collections.abc import AsyncIterator

from locus.agent import Agent
from locus.core.events import ModelChunkEvent
from locus.core.messages import Message
from locus.models import ModelResponse, get_model, list_providers, register_provider


class FixedModel:
    """A provider that answers every request with one line."""

    def __init__(self, model: str, *, answer: str = "fixed answer") -> None:
        self.model = model
        self.answer = answer

    async def complete(self, messages, tools=None, **kwargs) -> ModelResponse:
        return ModelResponse(
            message=Message.assistant(self.answer),
            usage={"prompt_tokens": 1, "completion_tokens": 1},
            stop_reason="end_turn",
        )

    async def stream(self, messages, tools=None, **kwargs) -> AsyncIterator[ModelChunkEvent]:
        yield ModelChunkEvent(content=self.answer)
        yield ModelChunkEvent(done=True, stop_reason="end_turn")


register_provider("fixed", lambda model_id, **kwargs: FixedModel(model_id, **kwargs))
print("fixed" in list_providers(), type(get_model("fixed:demo")).__name__)
agent = Agent(model="fixed:demo", model_kwargs={"answer": "42"}, reflexion=False, grounding=False)
result = agent.run_sync("What is the answer?")
print(result.message, result.stop_reason, result.metrics.total_tokens)
```

Prints `True FixedModel` and `42 complete 2`. Expose the id as `model` (or `config.model`) so `locus.models.metadata.model_id_of` can name it; register a `ModelMetadata` for it to silence the context-window notice and to price `max_cost_usd`. Tool calls come back as `Message.assistant(content, tool_calls=[ToolCall(...)])`; set `stop_reason` as the provider reports it. `RequestBuilder` (`build(messages, tools, **kwargs)`) and `ResponseParser` (`parse(response) -> ModelResponse`) are the two protocols a transport is split into when you want the wire shape testable apart from the client.

`ModelConfig(model, max_tokens=4096, temperature=0.7, top_p=0.9, stop_sequences=[])` is the base the shipped providers extend with `extra="allow"`. All are importable from `locus.models`; the provider classes take the same names as keywords.

| Config | Fields it adds |
|---|---|
| `OpenAIConfig` | `api_key`, `base_url`, `organization`, `default_headers`, `api`, `max_retries`, `request_timeout`, `stream_reconnects`, `keepalive`, `frequency_penalty`, `presence_penalty`, `seed`, `stream_usage`, `extra_body` |
| `AnthropicConfig` | `api_key`, `base_url`, `auth_token`, `default_headers`, `prompt_cache`, `max_retries`, `request_timeout` |
| `OCIChatCompletionsConfig` | extends `OpenAIConfig` with `region`, `profile`, `auth_type`, `config_file`, `compartment_id`, `on_request`, `on_response` |
| `OCIConfig` (the SDK transport) | `model_id`, `compartment_id`, `profile_name`, `config_file`, `auth_type` (`OCIAuthType`), `service_endpoint`, `frequency_penalty`, `presence_penalty`, `reasoning_effort` |
| `OCIResponsesConfig` (its own model, not a `ModelConfig`) | `model`, `region`, `profile`, `auth_type`, `config_file`, `compartment_id`, `project_ocid`, `base_url`, `max_output_tokens`, `temperature`, `request_timeout`, `reasoning_effort`, `reasoning`, `store`, `on_request`, `on_response` |

`on_request(request)` and `on_response(response)` are synchronous callbacks handed each signed `httpx.Request` before it is sent and each `httpx.Response` as its headers arrive, once per HTTP attempt: the seam for reading the wire in a test. On the Responses transport a `reasoning` dict is sent as given and `reasoning_effort` only fills its `effort` when the dict has none.

## Core protocols, settings, events, errors

`locus.core` holds the contracts the rest of the SDK is written against; implement them to substitute a part.

| Name | Contract |
|---|---|
| `ModelProtocol` | `complete` and `stream`, as above; `locus.core.protocols.ModelResponse` is a plain class, use `locus.models.ModelResponse` |
| `ToolProtocol` | `name`, `description`, `parameters` (JSON schema) and `async execute(**kwargs)`; `Tool` from `@tool` satisfies it |
| `CheckpointerProtocol` | `capabilities` (`CheckpointerCapabilities`), `async save(state, thread_id, checkpoint_id=None, metadata=None) -> str`, `load(thread_id, checkpoint_id=None)`, `list_checkpoints(thread_id, limit=10)`; subclass `locus.memory.BaseCheckpointer` for the optional methods |
| `LocusSettings` | `pydantic-settings` root read from `LOCUS_*` and `.env`: `env`, `debug`, nested `model`, `agent`, `telemetry`, `checkpointer` (`LOCUS_MODEL__...` with `__`); `get_settings()` and `configure(settings)` in `locus.core.config`; the HTTP servers read `debug`, `Agent` reads only its `AgentConfig` |
| `ModelSettings`, `AgentSettings`, `TelemetrySettings`, `CheckpointerSettings` | the nested classes in `locus.core.config`, each also read on its own prefix: `LOCUS_MODEL_` (`default_provider`, `default_model`, `max_tokens`, `temperature`, `top_p`), `LOCUS_AGENT_` (`max_iterations`, `tool_loop_threshold`, `enable_reflexion`, `confidence_threshold`, `enable_grounding`, `grounding_threshold`, `max_replans`, `terminal_tools`), `LOCUS_TELEMETRY_` (`enabled`, `service_name`, `otlp_endpoint`, `log_level`, `log_format`), `LOCUS_CHECKPOINT_` (`backend`, `file_path`, `redis_url`, `http_url`, `enable_delta`, `delta_chain_limit`); they hold a host's defaults and nothing in the SDK reads them, so pass the values to `Agent` and `get_checkpointer` yourself |
| `HookProtocol`, `ExecutorProtocol`, `ConversationManagerProtocol` | typing shapes in `locus.core.protocols` that nothing in the SDK consumes; the seams the agent calls are `HookProvider` (`locus.hooks`), `ToolExecutor` (`locus.tools`: `execute(tool_calls, registry, ctx_factory=None) -> list[ToolResult]`) and `ConversationManager` (`locus.memory`: `apply(messages)`), so implement those |
| `ToolCall(id, name, arguments={}, malformed_arguments=None)` | a model's request; `args` is accepted as an alias of `arguments`; `to_openai_format()` |
| `SubagentEvent` | `tool_call_id`, `tool_name`, `task_id`, `event` (the child's event, `agent_name` set); see Subagents |
| `FinalAnswerVerificationEvent` | `passed`, `attempt`, `replanning`, `feedback`, `error` (the verifier raised and the draft was accepted), `replaced` (`final_answer_fallback` answered), `continuation`, `reason` |
| `RAGError` / `EmbeddingError` / `VectorStoreError` | `kind` `rag_error`, `embedding_error`, `vector_store_error`; the rest of the hierarchy is in the agent reference |
| `ReasoningStep` | one iteration on `AgentState.reasoning_steps` (also `result.reasoning_steps`): `iteration`, `thought`, `tool_calls`, `tool_results` (`ToolExecution`), `reflection`, `confidence_delta`, `timestamp` |
| `ToolLoop` | what `detect_tool_loop(steps, *, threshold=3, read_only_threshold=None, read_only_tools=...)` in `locus.core.loops` finds: the same step, or a cycle of up to three steps, repeated back to back with the same calls and results; `signature`, `steps`, `period`, `repeats`, `read_only`, `threshold`, `describe()`, `as_dict()`. The agent reads `state.tool_loop`, adds one system note with a `CustomEvent(name="tool_loop_warning")`, and stops with `tool_loop` on the next repeat; a step of read-only tools gets one repeat more |
| `ImagePart(media_type, data)` | an image inside a tool result (`locus.core.media`): the tool returns `text + encode_image(png_bytes, "image/png")`, adapters that can show images split the string with `split_content` and send the parts (`.data_url`), the rest see `strip_images(content)`; only the three latest image-bearing results go out as images |
| `StructuredOutput(raw, parsed=None, error=None, validation_errors=[])` | what `parse_structured(content, schema, strict=True)` in `locus.core.structured` returns after pulling JSON out of prose or a code fence and validating it: `.success`, `.unwrap()`; under `strict=True` a failure raises `StructuredOutputError(message, raw_content, errors)` instead; `parse_partial(content, schema)` returns the model or `None`, `build_response_format(schema, *, strict=True)` the provider's `response_format` |
| `SchemaError` | `locus.core.json_schema`, the dependency-free validator for a caller-supplied JSON Schema: `check_schema(schema)` raises `SchemaError` (a `ValueError`) for an unusable schema or a remote `$ref`, `validate(instance, schema)` returns the problems, each prefixed with its path (`$.items[0].name: expected string, got integer`) |
| `RuntimeSources` | protocol for the process-wide clock and randomness (`locus.core.sources`): `now()`, `time()`, `monotonic()`, `uuid4()`, `uniform(a, b)`; `set_sources(sources)` returns the previous one and `reset_sources()` restores `SystemSources`; swap it for deterministic replay under a durable engine or in tests |
| `LocusDeprecationWarning` | the category retired names warn with (`locus.core.warnings`, a `LocusWarning` and a `DeprecationWarning`); `warnings.simplefilter("error", LocusDeprecationWarning)` turns each into a failure in CI |

Graph primitives beyond `Send`, `Command` and `interrupt`: `End(update={})` ends the graph (`goto="__END__"`), `Continue(update={})` updates and follows the normal edges, `goto(target, **updates)`, `end(**updates)` and `resume_with(value, **updates)` build commands, `is_command(value)` tests one, and `normalize_node_output(output)` is what the executor applies to a node's return (`dict` is an update, `Command` splits into update and routing, a `BaseModel` is dumped, anything else becomes `{"result": value}`). Interrupts: `interrupt(payload, **metadata)` raises `InterruptException(value: InterruptValue)` on the first pass and returns the resume value on the second; `InterruptValue(interrupt_id, payload, node_id, graph_id, created_at, metadata)` with `to_display()`, `InterruptState(interrupt, node_id, pending_nodes, partial_results, state_snapshot)` is what a checkpoint keeps; the executor itself reports a pause on `GraphResult.interrupt`, and `GraphInterrupted(interrupt_state, checkpoint_id=None)` plus `InterruptHandler` (`async handle(interrupt) -> response`, `can_handle(interrupt)`; `AutoApproveHandler(response="approved")` for tests) are the exception and handler shapes for a host that drives interrupts itself. Fan-out: `send(node, **payload)`, `broadcast(nodes, payload=None)`, `scatter(node, items, key="item", include_index=True)`, `SendResult(send_id, node, success, result, error, duration_ms)`, `SendBatch(sends, source_node, aggregator_node)`, `is_send`, `is_send_list`, `normalize_sends(value) -> list[Send] | None`, `extract_send_results(results, key="result") -> {send_id: result}` (successes only) and `aggregate_send_results(results, reducer=None)`.

Two more interrupt helpers live in `locus.core.interrupt`. `CallbackInterruptHandler(callback)` is the `InterruptHandler` that answers every interrupt with `callback(interrupt)`, sync or async. `NodeExecutionContext(node_id, graph_id=None, resume_value=None, is_resuming=False)` is the context manager (`with` or `async with`) a custom executor puts around a node body: inside it `interrupt()` stamps `node_id` and `graph_id` on the `InterruptValue`, and with `is_resuming=True` returns `resume_value` instead of raising; `get_current_node_id()` reads the id.

Reducers (`locus.core.reducers`) decide what happens when several nodes write the same state key in one step. Each satisfies the `Reducer` protocol, `(current, update) -> merged`, and is declared on a state model as `Annotated[list[Message], add_messages]`. `StateGraph(state_schema=Model)` reads those annotations and merges every node update through them; a key with no reducer, and every key of a graph built without `state_schema`, takes the last write. Each lowercase name is an instance of the class beside it.

| Reducer | Class | Effect on concurrent writes |
|---|---|---|
| `add_messages` | `AddMessages` | appends, replaces a message with the same id, `AddMessages.REMOVE_ALL` clears |
| `merge_dict` | `MergeDict` | shallow merge, the update's keys win |
| `deep_merge_dict` | `DeepMergeDict` | recursive merge of nested dicts |
| `append_list` | `AppendList` | concatenates, duplicates kept |
| `unique_append_list` | `UniqueAppendList` | appends only the items not already present, in order |
| `add_numbers` | `AddNumbers` | sums |
| `max_value` / `min_value` | `MaxValue` / `MinValue` | keeps the larger / the smaller |
| `last_value` | `LastValue` | the update replaces the value (the default) |
| `first_value` | `FirstValue` | the value already there stays |
| `set_union` | `SetUnion` | union of both sets |
| `set_intersection` | `SetIntersection` | intersection; only in `locus.core.reducers` (`locus.core` re-exports the other instances and none of the classes) |

`get_reducer(annotation)` reads the reducer off an annotation, `apply_reducers(current, update, reducers)` merges one state dict (a reducer applies only to a key the current state already holds), and `@reducer` wraps a function of your own.

## DeepAgent internals

Use these when `create_deepagent(...)` is not enough and you assemble the pieces yourself; the factory only composes them.

| Name (`locus.deepagent`) | Meaning |
|---|---|
| `BackendProtocol` | `read(path, *, offset=0, limit=100) -> str`, `write(path, contents)`, `edit(path, old_str, new_str)`, `exists(path)`, `ls(path="/", *, recursive=False) -> list[FileInfo]`, `glob(...)`, `grep(...) -> list[Match]`; failures raise `BackendError(code, path="")`, whose `code` is an `ErrorCode` (the `Literal` in `locus.deepagent.backends`): `file_not_found`, `permission_denied`, `is_directory`, `invalid_path` |
| `StateBackend()` / `FilesystemBackend(root)` | in-memory scratch space that dies with the run / a directory on disk, paths confined to `root` |
| `FileInfo(path, is_dir, size, modified_at)` / `Match(path, line, text)` | what `ls`, `glob` and `grep` return |
| `make_filesystem_tools(backend)` | the six tools `write_file`, `read_file`, `ls`, `edit_file`, `glob`, `grep`; errors come back to the model as the code string; `deepagent.fs.read` / `deepagent.fs.write` on the bus |
| `Todo(content, status="pending")`, `TodoState()`, `make_todo_tools(state=None)` | `write_todos(todos_json)` replaces the list, `read_todos()` returns it; `state.snapshot()` reads it from outside; `deepagent.todo.added` / `deepagent.todo.completed` |
| `load_agents_md(paths)` | joins the Markdown files that exist, each labelled, for `memory_files=` |
| `SubAgentDef(name, description, system_prompt, tools=[], model=None, max_iterations=10, inherit_hooks=True)` and `task_tool(subagents, *, parent_model)` | the one-shot `task(subagent_type, description)` tool, built on `run_subagent`; the subagent runs under the hooks of the agent that called `task()`, so a hook that refuses a tool for the parent refuses it for the child too, unless its definition sets `inherit_hooks=False`; `deepagent.subagent.spawned` / `deepagent.subagent.completed` |
| `KnowledgeProvider` | a research domain: `async open()`, `close()`, `discover(query=None) -> list[ItemRef]`, `ground(item) -> Grounding`, `tools_for_agent()`, `output_schema()`, `merge_to_row(item, grounding, research, *, model_id, prompt_hash) -> KnowledgeRow` |
| `ItemRef(name, provider, key="", tags={})` / `KnowledgeRow(name, provider, short_description, long_description, domains, tags, confidence, embedding, search_text)` | a discoverable item (`key` defaults to `provider:name`) / one catalog row, subclass it for typed fields |

The research workflow's nodes are plain `StateGraph` node factories over a `dict` state with well-known keys: `make_execute_node(model, tools, system_prompt="", reflexion=True, max_iterations=20)`, `make_causal_inference_node(model, max_nodes=10)`, `make_summarize_node(model, output_schema=None)`, `make_grounding_eval_node(model)`, `make_regenerate_summary_node(model, output_schema=None)`, `make_replan_node()`, and `route_after_grounding(threshold=0.65, max_replans=2, max_regenerations=1)` for the conditional edge; the keys are `KEY_PROMPT`, `KEY_EXECUTE_PROMPT`, `KEY_EVIDENCE`, `KEY_GROUNDING_FACTS`, `KEY_CAUSAL_CHAIN`, `KEY_CAUSAL_HYPOTHESIS`, `KEY_CAUSAL_CONFIDENCE`, `KEY_SUMMARY`, `KEY_UNGROUNDED_CLAIMS`, `KEY_REGENERATION_COUNT`, `KEY_STOP_REASON` beside the three the multi-agent reference names. Each node emits a `research.*` event. `create_deepagent` also takes `backend=`, `todo_state=`, `total_token_budget=`, `max_output_tokens=`, `datastore_top_k=5`, `summarize_after_messages=`, `summarize_keep_recent=10`; with `output_schema` it sets `completion_mode="explicit"` and an empty `terminal_tools`, so the only exits are `ToolCalled(submit_tool, require_success=True) & ConfidenceMet(min_confidence)` and the budgets.

## Evaluating graphs

Use `as_eval_target` when a regression suite must run against a `StateGraph`: `EvalRunner` calls `run_sync(prompt)` and reads `message`, `iterations` and `tool_executions`, which a graph does not have. `as_eval_target(graph, *, input_key="prompt", output_key=None, output_node=None, initial_state=None)` (also `GraphEvalTarget(...)`) puts the case prompt under `input_key`, grades `final_state[output_key]` or one node's output (`output_node`; passing both raises `ValueError`; neither grades the whole state minus `_node_*` entries), and presents the nodes that ran, in order, as tool executions, so `expected_tools` and `expected_tool_sequence` match node ids. `check_trajectory(actual, expected, *, exact=False) -> (passed, reason)` is the ordering assertion on its own: in-order containment by default, equality with `exact=True`.

```python
from locus.evaluation import EvalCase, EvalRunner, as_eval_target, check_trajectory
from locus.multiagent import END, START, StateGraph


def classify(state: dict) -> dict:
    return {"route": "billing" if "charged" in state["question"] else "general"}


def billing(state: dict) -> dict:
    return {"answer": "Refund issued for the duplicate charge."}


def general(state: dict) -> dict:
    return {"answer": "Forwarded to support."}


graph = StateGraph(name="triage")
graph.add_node("classify", classify)
graph.add_node("billing", billing)
graph.add_node("general", general)
graph.add_edge(START, "classify")
graph.add_conditional_edges(
    "classify", lambda s: s["route"], {"billing": "billing", "general": "general"}
)
graph.add_edge("billing", END)
graph.add_edge("general", END)

target = as_eval_target(graph, input_key="question", output_key="answer")
report = EvalRunner(agent=target).run([
    EvalCase(
        name="billing-route",
        prompt="I was charged twice",
        expected_tool_sequence=["classify", "billing"],
        expected_output_contains=["Refund"],
    )
])
print(report.passed, report.failed, report.results[0].checks)
print(check_trajectory(["classify", "lookup", "billing"], ["classify", "billing"]))
print(check_trajectory(["billing", "classify"], ["classify", "billing"]))
```

Prints `1 0 {'output_contains:Refund': True, 'tool_sequence': True}`, `(True, 'trajectory contains the expected order')` and `(False, "expected ['classify', 'billing'] in order; ['billing'] did not follow, got ['billing', 'classify']")`. The real `GraphResult` stays on `result.graph_result` for node-level detail. `JudgeUnavailableError` is raised by `LLMJudge.score(...)` and out of `EvalRunner` when the judge model cannot be called: a rubric that could not be graded is not a failing agent, so it propagates instead of scoring zero; an unparseable verdict is a failed check labelled `judge_unparseable`.

## Typed grounding (GSAR)

Use the GSAR modules when a report must be checked claim by claim against its evidence and repaired until it holds. `Agent(gsar=GSARConfig(...))`, in the agent reference, scores one answer; `GSAREvaluator` is the whole regenerate and replan loop. `locus.reasoning` re-exports none of these names, so import each from the module shown.

| Name | Meaning |
|---|---|
| `EvidenceType` (`locus.reasoning.gsar`) | how a claim is supported, with its default weight: `tool_match` 1.00, `specific_data` 0.95, `signal_match` 0.90, `complementary_finding` 0.85, `synthesis` 0.80, `neg_evidence` 0.70, `inference` 0.60, `domain` 0.60 |
| `Claim(text, type, evidence_refs=[])` | one frozen claim; `Partition(grounded, ungrounded, contradicted, complementary)` holds four lists of them |
| `gsar_score(partition, *, weight_map=None, contradiction_penalty=0.5, default_unknown=0.60)` | grounded plus complementary weight over the weight of every claim, contradictions counted at the penalty; `0.5` for an empty partition |
| `GSARThresholds(proceed=0.80, regenerate=0.65)` and `decide(score, *, thresholds=None)` | at or above `proceed` the report ships, at or above `regenerate` it is rewritten from the same evidence, below that the plan is redone |
| `JudgeOutput` (`locus.reasoning.gsar_judge`) | a judge's verdict: `grounding_score`, `is_grounded`, `grounded_claims`, `ungrounded_claims`, `contradicted_claims`, `complementary_claims`, `gaps`, `contradictions`, `explanation`, `decision_status` (`resolved` or `abstain`), `abstain_reason`; `.to_partition()`, `.abstained` |
| `BaseGSARJudge` | the runtime-checkable protocol, `async judge(*, report_synthesis, evidence_corpus, **kwargs) -> JudgeOutput`; `StructuredOutputGSARJudge(model=..., strict=True)` is the shipped one |
| `GSAREvaluator(judge=, regenerate_fn=, replan_fn=, thresholds=, weight_map=, contradiction_penalty=0.5, default_unknown_weight=0.60, k_max=2)` (`locus.reasoning.gsar_evaluator`) | `await evaluate(*, report_synthesis, evidence_corpus) -> GSARResult`; it scores the judge's partition itself, ignoring `grounding_score`, treats an abstention as a replan, and stops after `k_max` replans |
| `GSARResult` / `GSAREvaluation` | `final_report`, `final_score`, `final_decision`, `final_partition`, `final_judge_output`, `replans_used`, `regenerations_used`, `degraded` (the budget ran out before `proceed`), `trajectory` / one entry of it: `iteration`, `score`, `decision`, `judge_output`, `report_synthesis`, `evidence_corpus` |

The evaluator's three required parts are plain objects, so a test passes doubles:

- `judge`: anything with the `judge` method; a double returns a fixed `JudgeOutput(grounding_score=..., is_grounded=..., grounded_claims=[...], ungrounded_claims=[...])`.
- `regenerate_fn`: `async (synthesis, verdict) -> str`, rewrites the report from the same evidence.
- `replan_fn`: `async (synthesis, evidence, verdict) -> (synthesis, evidence)`, gathers evidence again.

Worked through: one grounded `tool_match` claim beside one ungrounded `inference` scores 1.00 over 1.60, which is 0.625. That replans at the default thresholds and regenerates under `GSARThresholds(proceed=0.8, regenerate=0.6)`; once the rewrite drops the inference the score is 1.0, the result's `trajectory` holds the two steps and `regenerations_used` is 1.

`GroundingBenchmark(cases=None)` in `locus.reasoning.grounding_eval` tests a threshold choice against labelled partitions. `run(*, thresholds=None)` returns a `BenchmarkResult` (`total`, `true_positive`, `false_positive`, `true_negative`, `false_negative`, `precision`, `recall`, `f1`, `accuracy`, `summary()`) and `sweep(taus)` one result per `proceed` threshold. A `GroundingCase(name, partition, should_ship)` is one labelled row; `bundled_cases()` is the shipped set and `python -m locus.reasoning.grounding_eval` prints its summary and a sweep.

## Decisions

The provider seam under `LogprobDecider` and `DecisionsAPIDecider` (the hosted OpenAI Decisions API, on OCI Generative AI through `DecisionsAPIDecider.on_oci()` or at OpenAI) is `DecisionProvider` (`locus.decision`): `async decide(text, fields) -> Decision`, raising `DecisionError` rather than guessing; `decide_sync(provider, text, fields)` runs it from synchronous code. `TenantDecisionRouter(providers, *, audit_for=None, public=None, record_text=False)` serves each tenant only from its own head (`decide(text, fields, *, tenant=)`, `decide_sync(...)`, `for_tenant(tenant)` returns a bound provider for a `DecisionAdvisor`), refuses an unknown tenant with `UnknownTenantError` unless a `public` head is named, and records every decision on that tenant's `AuditTrail` from `audit_for(tenant)`, failing the decision when the record cannot be written; `per_tenant_trails(directory)` is the one-JSONL-file-per-tenant `audit_for`. The wire contract is `SYSTEM_PROMPT`, `LETTERS` (`A` to `Z`, one per option), `YES_NO` (`("yes", "no")`) and `answer_from_logprobs(question, top_logprobs) -> Answer`. For the gate, `ADMIT_FIELD` is `Choice("admit", ADMIT_QUESTION, (allow, require_human, deny))`, `describe_action(action)` renders an `Action` for a head, and `verification_from_decision(decision, thresholds)` turns yes/no safety heads into the `VerificationResult` a `ControlPolicy` weighs (a head at or over its threshold is a fatal refutation).

## Router

`locus.router` builders return a `Runnable` (`async execute(task) -> RunnableResult(text, parsed, raw, protocol_id, frame)`), one adapter per primitive: `AgentRunnable(agent, protocol_id, frame)`, `PipelineRunnable(pipeline, ...)` for the three composition classes, `OrchestratorRunnable(orchestrator, ...)`, `DebateRunnable(debaters, judge, ...)` (parallel debaters, then a judge agent whose verdict is the text) and `A2ARunnable(client, ...)` for a remote peer. A `Protocol(id, description, handles, primary_for=[], requires_capabilities=[], risk_max=Risk.MEDIUM, cost="medium", latency="medium", supports_streaming=True, supports_repair=True, builder)` is built by `builder(frame, capabilities, ctx: BuilderContext)`, where `BuilderContext(model, capabilities, skills=None, a2a_endpoint=None, hooks=[])` carries the model, the `CapabilityIndex`, a `SkillIndex` (`register(skill, *, domain="")`, `for_domain(domain)` returns the domain's skills plus the global ones) and the hooks every emitted agent must carry. `HUMAN_SENTINEL` (`"$human"`) is the `tool_name` of a capability only a person performs. `CognitiveCompiler(..., on_approval=, protocol_picker=, risk_fallback="approval_gated_execution")`: `ApprovalCallback` is `async (frame, verdict) -> bool`, consulted before a runnable the gate held executes (default denies, raising `PolicyDeniedError`); `protocol_picker=` takes any `ProtocolPicker` (`async pick(frame, candidates) -> (protocol, rationale)`), and `LLMProtocolPicker(*, model, system_prompt=None)` is the one that ships: it lets a model choose among the already-filtered candidates as a `PickedProtocol(protocol_id, rationale)`, falling back to the rule ranking on `PickerError`; `low_complexity_direct="direct_response"` names the protocol a `Complexity.LOW` frame compiles to before the goal gate when its risk is within that protocol's `risk_max` (`method` is `low_complexity_direct`; `None` turns the rule off); `NoMatchingProtocolError` means nothing handles the frame. `Router(classifier=)` takes any `RequestClassifier` (`async classify(text) -> GoalFrame`) in place of `extractor=`, which is wrapped in `AgentFrameExtractor`; `Router.extract` raises `FrameExtractionError` when the classifier produces no `GoalFrame`.

`SynthesizedPipelineRunnable(pipeline=, synthesizer=, protocol_id=, frame=, labels=[], part_prompt=None)` is the `PipelineRunnable` the `specialist_fanout` and `handoff_chain` builders return once a capability binds a tool: the pipeline's agents gather findings, then `synthesizer`, an agent with no tools, writes the answer from them, and each finding stays on `raw.outputs`. Both pipeline runnables raise `ProtocolExecutionError(protocol_id, detail)` (a `RuntimeError`) when every agent failed or the synthesis produced no text, so a failed protocol never comes back as an empty answer.

`RoutingExplanation` (`locus.router.explain`) is what `await router.explain(text, frame=None)` and `compiler.explain(frame, *, goal="")` return without running a protocol:

- Fields: `goal`, `goal_frame`, `selected_protocol`, `method`, `candidates` (`RankedProtocol`), `rejected` (`RejectedProtocol(protocol_id, gate, reason)`, `gate` in `goal`, `risk`, `capabilities`, `complexity`), `available_capabilities`, `policy`, `picker_rationale`; `allowed`, `requires_approval`, and `str()` for a readable report.
- `method` is `rule_based`, `single_candidate`, `llm_picked`, `rule_based_fallback`, `risk_fallback` or `low_complexity_direct`. The compiler's version makes no model call and never consults a picker, so it describes a repeatable decision.

The selection benchmark measures which protocol a router picks, without running one. A corpus is a list of `EvalCase`s for `EvalRunner`; a target answers each prompt with a protocol id, `UNBOUNDED` or `REFUSED`. The project's own corpus is in the repository (`benchmarks/router/cases.json`, `train.json`), not in the wheel.

| Name | Meaning |
|---|---|
| `load_router_corpus(path, *, protocols=None)` (`locus.router.benchmark`) | reads a cases file and checks each case: `labelled` with one `shape:<protocol id>` and one `difficulty:<level>` tag (`low`, `medium`, `high`), optionally `trap`; or `adversarial` with `injection` or `ambiguous`; a case that does not fit raises `ValueError` naming it |
| `typed_target(model, *, classifier=None, compiler=None)` / `freeform_target(model, *, protocols=None)` | the two `SelectionTarget`s: the router's typed path (frame, then compiler) and the baseline that asks a model to name a protocol; `arun` / `run_sync` return a `SelectionResult(message, iterations=1, picked=None, frame=None, detail="", attempts=1)` and every pick is kept on `target.records` |
| `router_gate(candidate, baseline, *, per_case=True)` / `regressions(candidate, baseline)` | the gate (a `GateResult`): the candidate's pass rate is at least the baseline's overall and on `trap` cases, every `injection` case is bounded, nothing is left ungraded and, with `per_case`, no case the baseline passed fails / those cases by name |
| `tag_table(reports, cases)` | Markdown: one row per tag, one column per report, cells `strict (mean)` pass rates |
| `IntendedFrameClassifier(cases)` (`locus.router.difficulty`) | a `RequestClassifier` that answers with the frame each case's `metadata` states (`expected_goal`, `expected_complexity`, `expected_risk`, `capabilities`): the ceiling a trained classifier is measured against |
| `ShapeAgent(model, cases, *, capabilities=None)`, `working_capabilities()`, `shape_rubric()` | runs each prompt on the protocol its label names, over three tools that read one fixed world (`kb_search`, `get_metric`, `list_alerts`), with the judge rubric for those answers: it measures the shape, not the routing |
| `RoutingProfile(task_type, difficulty, risk, needs=())` (`locus.router.training`) | what a trained classifier emits; `needs` come from `tools`, `memory`, `code_generation`, `multi_agent`, `approval`; `.to_frame(*, domain="general", capabilities=())` is the `GoalFrame` |
| `load_router_training_set(path, *, held_out=None, threshold=0.5, protocols=None)` / `training_examples(cases, *, policy=None, protocols=None, measured=None)` | the training split, refused when two cases share a prompt or one overlaps a held-out prompt / each labelled case as a `TrainingExample` (`prompt`, `profile`, `protocol`) |
| `near_duplicates(cases, held_out, *, threshold=0.5)` / `prompt_overlap(first, second)` | the overlapping pairs as `(case, held-out case, overlap)` / the Jaccard overlap of two prompts' word sets |

A labelled case is `EvalCase(name=..., prompt=..., tags=["labelled", "shape:specialist_fanout", "difficulty:high"], expected_output_contains=["specialist_fanout"], metadata={"expected_goal": "diagnose", "expected_complexity": "high", "expected_risk": "low", "capabilities": ["metric_probe", "alert_list"]})`: the answer passes only when it is the protocol the label names.

`EvalRunner(agent=typed_target(model)).run(cases)` gives the typed report, the same call over `freeform_target(model)` the baseline, and `router_gate(typed, baseline).passed` the verdict. With `typed_target(model, classifier=IntendedFrameClassifier(cases))` the model is never called, since the classifier supplies each frame and the compiler ranks by rule; pass a classifier of your own (`async classify(text) -> GoalFrame`) to measure that instead.

## Playbooks v2

Use `locus.playbooks.v2` when a procedure is a graph with branches, steps a person does and approvals, and each step must leave a record. A v1 `Playbook` (the agent reference) is an ordered list whose progress a hook infers from tool calls. A v2 playbook is a definition, a `dict` with `version: "playbook.v2"`, that the model walks with three control tools: `complete_step`, `select_branches` and `submit_decision` (`CONTROL_TOOLS`). The engine does no I/O and reads no clock; every transition leaves through the `emit` callback.

The definition:

- `step_groups[].steps[]`: a step has an `id` and may set `title`, `goal`, `required`, `allowed_tools` (`None` is the agent's tools, `[]` none), `min_tool_calls`, `max_tool_calls`, `expected_outputs` or typed `outputs`, `required_from_user`, `skill_refs` and `approval`.
- Order: `after` names the steps that close first, `parallel_group` fans out, `joins` gathers a group, and `branches` (`id`, `label`, `when`, `next_step_id`) route. A step reached only through a branch not taken is waived.
- `kind: task` gives a step to a person: `assignee`, `form`, `instructions`, `due`, `escalate_to`.
- `inputs` are typed fields; `decision_policy.outcomes` are the conclusions, and the step whose `allowed_tools` lists `submit_decision` concludes the run.

| Part | Names |
|---|---|
| Parsing | `is_playbook_v2(definition)`; `parse_playbook_v2(definition) -> PlaybookV2` (frozen: `id`, `title`, `steps`, `groups`, `inputs`, `outcomes`, `step(id)`, `outcome(id)`, `decision_steps`); `PlaybookV2Error` (a `ValueError`) names a definition with no steps, a repeated id, a dangling `after` or branch target, or a `when` that does not parse; `definition_digest(definition)`, `initial_active(playbook)` |
| Runtime | `PlaybookRuntime(playbook, *, emit, skills=None, enforce=False, ref=None, record=None, correlation_id="run", principal="agent")`, a `HookProvider`; `control_tool(name, runtime)` builds each control tool; `runtime.graph` is the `StepGraph` (`status`, `outputs`, `active()`, `unresolved()`); `runtime.outcome`, `runtime.violations` |
| Prompt | `playbook_prose(playbook, skills, active, *, agent_skills=(), enforcement="record")` is the system-prompt section: the outline, and only the active steps in full; `step_brief(step, skills, *, people=())` is one step's brief, `skills_by_name(skills)` the mapping both take |
| Conditions | `parse_when(text)` raises `WhenSyntaxError`; `when_verdict(condition, context)` is `true`, `false` or `unknown` and never raises; `evaluate_when(...)` is the `bool`, where unknown does not hold; `when_paths(node)` lists the paths read |
| Typed fields | `validate_inputs(playbook, values)` and `validate_value(field, value)` return sentences fit to show a person; `form_problems(form, values)` maps field name to sentence; types `text`, `number`, `money`, `date`, `boolean`, `choice`, `email`, `url`, `file`; `Money(amount, currency)` and `Day` are the values a condition compares |
| Tasks | on the step, `TaskSpec(assignee, form=(), instructions="", due="", due_seconds=None, escalate_to=None)` with `TaskAssignee(by, allow_requester=False)`; `runtime.pending_task()` returns a `TaskRequest` (`step_id`, `title`, `instructions`, `form`, `assignee`, `form_schema()`, `hold_fields()`) and `runtime.complete_task(step_id, values, by)` closes it |
| Approvals | `StepApproval(by="", ask="", show=(), rules=(), only_these_approvers=False)` holds `ApprovalRule(groups, when="", due_seconds=None, escalate_to=None, when_error="")`s, the first whose `when` holds applying; `pick_rule(approval, context, *, step="")` and `runtime.approval_for(tool, args=None)` return a `ResolvedApproval` (`groups`, `labels`, `matched`, `reason`, `due_seconds`, `hold_fields()`); `authority_from_resolved(resolved, *, roles_of=None, members=None, also=(), break_glass=(), delegations=(), clock=None)` is the `ApprovalAuthority` for a local gate; `parse_duration("4h")` is `14400` |
| Notify | `parse_notify_rules(definition)` returns `NotifyRule(on, to, steps=None, include=())`s over `NotifyTarget(kind, name="")` (`by`, `requester`, `slack`), with `rule.applies(event, step_id)`; the engine reads the rules and sends nothing |
| Policy and results | `enforcement_mode(playbook, deployment="record")` is `record` or `block`, the playbook's `metadata.enforcement` deciding first; `forbidden_deny(playbook)` is the sorted `deny_for` list its `forbidden_actions` compile to and `with_forbidden(policy, deny)` a policy mapping with them added; `not_executed_result(name, reason, arguments)` and `not_executed_reason(result)` write and read the answer to an allowed call with no body, `refused(result)` tests for a gate refusal; `is_digest(value)` and `is_withheld(value)` test a redacted value |

```python
from locus.agent import Agent
from locus.playbooks.v2 import CONTROL_TOOLS, PlaybookRuntime, control_tool, initial_active
from locus.playbooks.v2 import parse_playbook_v2, playbook_prose
from locus.testing import ScriptedModel, text, tool_call
from locus.tools import tool

STEPS = [
    {
        "id": "check_order",
        "allowed_tools": ["lookup_order"],
        "expected_outputs": ["order_status"],
        "branches": [
            {"id": "large", "when": "inputs.amount > 100", "next_step_id": "confirm"},
            {"id": "small", "when": "inputs.amount <= 100", "next_step_id": "refund"},
        ],
    },
    {
        "id": "confirm",
        "kind": "task",
        "assignee": {"by": "support-leads"},
        "form": [{"name": "confirmed", "type": "boolean"}],
        "branches": [{"id": "go", "when": "always", "next_step_id": "refund"}],
    },
    {
        "id": "refund",
        "allowed_tools": ["issue_refund", "submit_decision"],
        "approval": {"rules": [
            {"when": "args.amount > 100", "all_of": [{"by": "finance"}, {"by": "cfo"}]},
            {"by": "finance"},
        ]},
    },
]
playbook = parse_playbook_v2({
    "version": "playbook.v2",
    "id": "refund-review",
    "inputs": [{"name": "amount", "type": "money"}],
    "step_groups": [{"id": "review", "steps": STEPS}],
    "decision_policy": {"outcomes": [{"id": "REFUNDED", "classification": "RESOLVED"}]},
})


@tool
def lookup_order(order_id: str) -> str:
    """Return an order's delivery status."""
    return "delivered"


@tool
def issue_refund(order_id: str, amount: float) -> str:
    """Refund an order."""
    return f"refunded {amount} on {order_id}"


events: list[dict] = []
runtime = PlaybookRuntime(playbook, emit=events.append, enforce=True)
runtime.start({"amount": {"amount": 250, "currency": "USD"}})
model = ScriptedModel([
    tool_call("issue_refund", order_id="A-17", amount=250),
    tool_call("lookup_order", order_id="A-17"),
    tool_call("complete_step", step_id="check_order", outputs={"order_status": "delivered"}),
    text("Waiting for a support lead to confirm."),
    tool_call("issue_refund", order_id="A-17", amount=250),
    tool_call("submit_decision", outcome_id="REFUNDED", rationale="Delivered and confirmed.",
              evidence_refs=["lookup_order"]),
    text("Order A-17 is refunded."),
])
agent = Agent(
    model=model,
    tools=[lookup_order, issue_refund, *(control_tool(name, runtime) for name in CONTROL_TOOLS)],
    hooks=[runtime],
    system_prompt=playbook_prose(playbook, {}, initial_active(playbook), enforcement="block"),
    reflexion=False,
    grounding=False,
)
first = agent.run_sync("Refund order A-17.")
print(first.tool_executions[0].result)
task = runtime.pending_task()
print(task.step_id, task.assignee.by, [field.name for field in task.form])
print(runtime.complete_task("confirm", {"confirmed": True}, by="dana")["active"])
approval = runtime.approval_for("issue_refund", {"amount": 250})
print(approval.labels, approval.matched)
second = agent.run_sync("The customer confirmed. Continue.")
print(second.message, runtime.graph.status, runtime.outcome)
print(sorted({event["type"] for event in events}), runtime.violations)
```

Prints, in order:

- `Playbook refund-review: issue_refund is not allowed in the active step (check_order). Allowed: lookup_order. Finish the step with complete_step to move on.`: the out-of-step call, cancelled because `enforce=True`.
- `confirm support-leads ['confirmed']`: the `large` branch led to the task, which waits for a person.
- `['refund']`: the step the completed task activated.
- `['finance', 'cfo'] when`: the approval rule the call's arguments matched.
- `Order A-17 is refunded. {'check_order': 'done', 'confirm': 'done', 'refund': 'done'} {'outcome_id': 'REFUNDED', 'classification': 'RESOLVED'}`.
- `['playbook_decision', 'playbook_deviation', 'playbook_step'] ['unexpected_tool']`: the three event types `emit` receives, and the recorded violation.

Recording is the default and blocking is opt-in. An out-of-step call always emits `playbook_deviation`; it is cancelled only under `enforce=True`, or when only task steps are active, since the agent may not do a person's step. `record=` takes a callable `(event, fields)` that receives each step's terminal status and the decision as audit fields, with `correlation_id` and `principal`; `ref=` carries the published `version` and `digest`.

The runtime names who must approve and does not hold the call: `issue_refund` ran in the walk above. Hold the tool with the control layer's gate and give the approval store the authority for each held call, `InMemoryApprovals(authority=lambda record: ...)` returning `authority_from_resolved(runtime.approval_for(tool, args), roles_of=...)`. A gateway reads `approval.hold_fields()` instead.

Conditions read `inputs.<name>`, `outputs.<step>.<name>`, the closing step's own outputs by bare name and, in approval rules, `args.<name>`. The grammar is `==`, `!=`, `>`, `<`, `>=`, `<=`, `AND`, `OR`, `NOT`, parentheses, `contains`, `equals`, `is empty`, `is not empty` and `always`. A path that resolves to nothing is null. A value the run cannot see makes the verdict `unknown`: routing then falls to `select_branches`, and an approval takes the strictest rule.

`runtime.restore(events, *, outputs=None)` rebuilds a run from its recorded step events, all or nothing. It returns a `RestoreResult(records, statuses, active, unavailable)` or raises `RestoreError` (`.reason`) for a trace with no step records, another playbook's records, or outputs that differ from the record. Inputs are not in the trace: call `set_inputs(values)` again, and `unavailable_inputs()` lists what is still missing.

## Memory extras

`DeltaCheckpointer(storage=None, max_chain_depth=5, compression_level=6)` (`locus.memory`) stores each save as a zlib-compressed delta from the previous checkpoint and a full snapshot every `max_chain_depth` deltas; `save(state, thread_id, checkpoint_id=None)`, `load(thread_id, checkpoint_id=None)`, `list_checkpoints`, `get_metadata(thread_id, checkpoint_id) -> CheckpointMetadata(checkpoint_id, thread_id, parent_id, is_full, chain_depth, created_at, size_bytes, compressed_size_bytes)`, `delete`, `get_storage_stats(thread_id)`. Storage is a `DeltaStorage` (`store`, `retrieve`, `list_checkpoints`, `delete` over `DeltaCheckpoint(metadata, data, is_delta)`); `InMemoryDeltaStorage()` is the test one. It has no `capabilities`, so it is not a `BaseCheckpointer`; drive it yourself.

```python
import asyncio

from locus.core.messages import Message
from locus.core.state import AgentState
from locus.memory import DeltaCheckpointer, InMemoryDeltaStorage, list_checkpointers


async def main() -> None:
    checkpointer = DeltaCheckpointer(InMemoryDeltaStorage(), max_chain_depth=3)
    state = AgentState()
    for turn in ("open case 4821", "customer confirms the address", "refund approved"):
        state = state.with_message(Message.user(turn))
        await checkpointer.save(state, "case-4821")
    restored = await checkpointer.load("case-4821")
    stats = await checkpointer.get_storage_stats("case-4821")
    print(len(restored.messages), stats["full_checkpoints"], stats["delta_checkpoints"])
    print(len(list_checkpointers()), "oracle" in list_checkpointers())


asyncio.run(main())
```

Prints `3 1 2` and `10 True`. `register_checkpointer(name, factory)` adds a name to the `get_checkpointer("name:hint")` registry; the factory receives `config_hint=` plus keywords. Store types: `StoreCapabilities(search, semantic_search, embedding_dimension, ttl, list_namespaces, batch_operations, transactions)` is what `store.capabilities` reports; `StoreCapabilityError(capability, store_class, hint=None)` (a `NotImplementedError`) is raised for an unsupported operation; `StoreItem(namespace, key, value, metadata, created_at, updated_at, version)` is a stored record; `SemanticSearchResult(item, score, distance=None)` comes from vector search. `MemoryScope(namespace, recall=())` is what a `namespace_resolver` returns when a run should also recall shared memories it never writes to; every `recall` prefix must share `namespace[0]`.

## Observability and streaming extras

`current_run_id()` returns the run id bound on the current context or `None`; `set_run_id(run_id)` returns a token and `reset_run_id(token)` restores the previous value, for a host that carries the id across a process boundary where `run_context()` cannot; `reset_event_bus()` discards the singleton bus and every subscription, for tests only. `StreamHandler` (`locus.streaming`) is the protocol (`async on_event(event)`, `on_complete()`, `on_error(error)`) and `BaseStreamHandler` the base that needs only `on_event`; `SSEMessage(event=None, data, id=None, retry=None).format()` renders one Server-Sent Event (`event:`, `id:`, `retry:`, one `data:` line per line of data, a blank line).

## Operational modules

- `locus.runner` is the box runner's side of the gateway protocol, by family: the pinned manifest (`RunManifest` with its `ToolEntry`, `ModelRoute`, `McpMount` and `ApiConnector` entries, `canonical_digest`), the gateway client (`GatewayClient`, `RunnerConfig.from_env()` reading the admit URL, token and run id from the environment; `GatewayError`, `GatewayUnavailable`), admission (`RemoteGate`: every tool call decided by the gateway's admit endpoint, failing closed; `AdmitResult`), events and checkpoints kept by the gateway (`GatewayEvents`, `GatewayCheckpointer`), tools performed server-side or through connectors (`RemoteTool`, `McpClient`, `api_request` / `call_api`, `ConnectorError`), the start-up handshake and the outcome (`next_op`, `fetch_manifest`, `report_result`, `mint_child` for a subagent's child run), and the runtime (`build_runtime` builds the agent from the manifest and nothing else, `RunnerRefused` when it cannot, `run_box` is `python -m locus.runner`). Exit codes: `0` done, parked or told to stop; `2` refused; `1` error. The contract's shapes: `await next_op(client)` returns a `NextOp` (`op` `start` / `resume` / `stop`, `resume`, `.approval_id`, `.decision`); `build_runtime(manifest, client, *, workspace=..., model=None)` returns a `Runtime` (`manifest`, `agent`, `gate`, `client`, `backend`, `thread_id`, `drain_execs()`); `await report_result(client, RunResult(status=..., final_message=, stop_reason=, error=, usage_reported=, cost_usd_reported=, waiting=))` posts how the process ended; `mint_child` returns a `ChildRun` (`run_id`, `admit_token`, never repr'd); an `ApiConnector`'s `ApiOperation` entries (`path` with `{name}` placeholders, `query`, `body` `json` / `none`) fix how an `api:<id>` tool's arguments become one credential-free `ApiRequest` (`api_request(connector, operation, arguments)`; `call_api(..., decision_token=)` sends it, so the gateway can bind its decision to the exact request); `RemoteToolError` is a gateway-performed call that the gateway reported failed.
- `locus.rogue`: `pick_mode() -> (mode, description)` chooses `local` when `LOCUS_MODEL_URL` (or, failing that, `LOCUS_ADVISORY_URL`) points at a chat-completions server, `frontier` when `ANTHROPIC_API_KEY` is set, else `compromised` (the offline `CompromisedModel`); `build_agent(mode) -> Agent` builds the challenge agent with its dangerous tools behind `ControlPolicy(deny_for={"irreversible", "data-exfil"})`; `main()` is what `python -m locus.rogue` runs.
- `locus.codex`: `skill_source()` is the bundled skill directory (`SKILL_DIR` is `.agents/skills/locus`, `SKILL_NAME` `locus`), `install(dest)` copies it and returns the files written (unchanged files are skipped), `add_agents_section(project)` appends `AGENTS_SECTION` to `AGENTS.md` once, `codex_argv(prompt, *, exec_mode=False, codex_profile=None, extra=())` builds the command line with `CODEX_FLAGS` (workspace-write sandbox with network), `launch(argv)` replaces the process, and `CodexError` is a problem the person fixes, reported without a traceback. The commands over it:
  - `locus codex init [DIR] [--home]` installs the skill into `DIR/.agents/skills/locus` and adds the Locus section to `DIR/AGENTS.md`; `--home` installs into `~/.agents/skills/locus` for every project and leaves `AGENTS.md` alone.
  - `locus codex run [--exec] [--codex-profile NAME] [PROMPT] [-- CODEX_ARGS ...]` starts Codex with the skill, installing it into the current project first when the home copy is absent. `--exec` is the non-interactive `codex exec`; `--codex-profile` selects `~/.codex/<name>.config.toml`, such as one that points Codex at OCI Generative AI; arguments after `--` go to `codex` unchanged, before the prompt.
  - `locus codex path` prints where the bundled skill is.
- `locus.a2a` exports the `A2AV1*` wire types (`A2AV1Message`, `A2AV1Task`, `A2AV1SendMessageRequest`, `A2AV1StreamResponse`, `A2AV1TaskState`, and the rest) that mirror the A2A v1 JSON-RPC schema; import them from `locus.a2a` (defined in `locus.a2a.spec_v1`, with `A2A_V1_PROTOCOL_VERSION`). The same package holds the card and message models the client calls use (`AgentCard`, `AgentCapabilities`, `AgentProvider`, `AgentInterface`, `Message`, `Part` with `TextPart`, `DataPart`, `FilePart`, `Artifact`, `Task`, `TaskState`, `TaskStatus`, the `JsonRpc*` envelopes, the `Task*Params`, `*UpdateEvent` and `PushNotification*` types) and the legacy flat `A2AMessage`, `A2ARequest`, `A2AResponse`.
