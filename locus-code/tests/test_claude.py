# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Claude with its reasoning shown and kept: what is asked for, and what comes back.

Nothing here reaches a network: the client is a stand-in that records each
request and answers from a script.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from locus.core.messages import Message, Role, ToolCall
from locus.models.native.anthropic import AnthropicModel
from locus.models.registry import get_model

from conftest import RecordingHost, say
from locus_code.engine import claude, models
from locus_code.engine.claude import BINDING_BETA, FULL, PLAIN, SHOWN, Claude
from locus_code.engine.session import Session
from locus_code.engine.store import SessionStore

KEY = "-".join(["made", "up", "key"])
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "read",
            "description": "Read a file",
            "parameters": {"type": "object", "properties": {"path": {"type": "string"}}},
        },
    }
]


def thinking(text: str, signature: str = "sig") -> SimpleNamespace:
    return SimpleNamespace(type="thinking", thinking=text, signature=signature)


def words(text: str) -> SimpleNamespace:
    return SimpleNamespace(type="text", text=text)


def use(call_id: str, name: str = "read", **given: Any) -> SimpleNamespace:
    return SimpleNamespace(type="tool_use", id=call_id, name=name, input=given)


def final(*blocks: Any, stop: str = "end_turn", **extra: Any) -> SimpleNamespace:
    usage = SimpleNamespace(input_tokens=10, output_tokens=4, cache_read_input_tokens=6)
    return SimpleNamespace(content=list(blocks), stop_reason=stop, usage=usage, **extra)


def deltas(reply: SimpleNamespace) -> list[SimpleNamespace]:
    """The stream events a reply arrives as."""
    events: list[SimpleNamespace] = []
    for block in reply.content:
        events.append(SimpleNamespace(type="content_block_start", content_block=block))
        if block.type == "thinking":
            delta = SimpleNamespace(type="thinking_delta", thinking=block.thinking)
            events.append(SimpleNamespace(type="content_block_delta", delta=delta))
        elif block.type == "text":
            delta = SimpleNamespace(type="text_delta", text=block.text)
            events.append(SimpleNamespace(type="content_block_delta", delta=delta))
    return events


class Refused(Exception):
    """What the client raises for a request the endpoint did not take."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


class _Stream:
    def __init__(self, step: Any) -> None:
        self.step = step

    async def __aenter__(self) -> _Stream:
        if isinstance(self.step, Exception):
            raise self.step
        return self

    async def __aexit__(self, *_: Any) -> bool:
        return False

    async def __aiter__(self) -> Any:
        for event in deltas(self.step):
            yield event

    async def get_final_message(self) -> Any:
        return self.step


class _Client:
    """Records each request; answers with the next step of the script."""

    def __init__(self, *script: Any) -> None:
        self.script = list(script)
        self.requests: list[dict[str, Any]] = []
        self.messages = self

    def stream(self, **params: Any) -> _Stream:
        self.requests.append(params)
        return _Stream(self.script.pop(0))


def model(
    monkeypatch: pytest.MonkeyPatch, *script: Any, name: str = "claude-opus-5-5", **kwargs: Any
) -> tuple[Claude, _Client]:
    client = _Client(*script)
    monkeypatch.delenv("ANTHROPIC_BASE_URL", raising=False)
    monkeypatch.setattr(Claude, "client", property(lambda _self: client))
    return Claude(model=name, api_key=KEY, **kwargs), client


async def run(made: Claude, messages: list[Message], **kwargs: Any) -> list[Any]:
    return [chunk async for chunk in made.stream(messages, TOOLS, **kwargs)]


def user(text: str) -> Message:
    return Message(role=Role.USER, content=text)


def called(call_id: str, text: str = "") -> Message:
    call = ToolCall(id=call_id, name="read", arguments={"path": "a.py"})
    return Message(role=Role.ASSISTANT, content=text, tool_calls=[call])


def result(call_id: str, text: str = "contents") -> Message:
    return Message(role=Role.TOOL, content=text, tool_call_id=call_id)


def assistant_turns(request: dict[str, Any]) -> list[Any]:
    return [turn["content"] for turn in request["messages"] if turn["role"] == "assistant"]


def kinds(content: Any) -> list[str]:
    return [] if isinstance(content, str) else [block["type"] for block in content]


# ------------------------------------------------------------ which models --


@pytest.mark.parametrize(
    ("name", "takes"),
    [
        ("claude-opus-5-5", True),
        ("claude-opus-4-6", True),
        ("claude-sonnet-5-5", True),
        ("claude-sonnet-4-6", True),
        ("claude-haiku-5-5", True),
        ("claude-fable-5-2", True),
        ("anthropic/claude-opus-4.7", True),
        ("claude-haiku-4-5", False),
        ("claude-sonnet-4-5", False),
        ("claude-opus-4-5", False),
        ("claude-3-7-sonnet-latest", False),
        ("gpt-4.1", False),
    ],
)
def test_which_models_decide_how_much_to_think(name: str, takes: bool) -> None:
    assert claude.thinks(name) is takes


def test_the_effort_asked_for() -> None:
    # Without a choice: the level the model usually runs at.
    assert claude.effort_for("claude-opus-5-5", None) == "medium"
    assert claude.effort_for("claude-opus-5-5", "nonsense") == "medium"
    assert claude.effort_for("claude-opus-5-5", "default") == "medium"
    assert claude.effort_for("claude-opus-4-7", None) == "xhigh"
    assert claude.effort_for("claude-fable-5-2", None) == "high"
    assert claude.effort_for("claude-opus-5-5", "MAX") == "max"
    assert claude.effort_for("claude-opus-5-5", "xhigh") == "xhigh"
    assert claude.effort_for("claude-sonnet-4-6", "xhigh") == "high"
    assert claude.effort_for("claude-haiku-4-5", "high") is None


def test_the_provider_prefix_makes_this_model() -> None:
    assert models.claude is claude
    made = get_model("anthropic:claude-opus-5-5", api_key=KEY)
    assert isinstance(made, Claude)
    assert made.effort == "medium"


def test_the_sdk_methods_this_adapter_stands_on_are_still_there() -> None:
    for name in ("_request_params", "_split_messages", "client", "base_url", "stream"):
        assert hasattr(AnthropicModel, name), name


# ---------------------------------------------------------------- request --


async def test_reasoning_is_asked_for_as_a_summary_with_the_effort(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made, client = model(monkeypatch, final(words("hi")))
    await run(made, [user("hello")])
    sent = client.requests[0]
    assert sent["thinking"] == {
        "type": "adaptive",
        "display": "summarized",
        "block_binding": {"prefix_mismatch_behavior": "drop_block"},
    }
    assert sent["output_config"]["effort"] == "medium"
    assert BINDING_BETA in sent["extra_headers"]["anthropic-beta"].split(",")


async def test_the_settings_choose_the_effort_and_what_is_shown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made, client = model(
        monkeypatch,
        final(words("a")),
        final(words("b")),
        reasoning={"effort": "low", "show": False, "carry": False},
    )
    await run(made, [user("hello")])
    assert client.requests[0]["thinking"] == {"type": "adaptive"}
    assert client.requests[0]["output_config"]["effort"] == "low"
    assert "extra_headers" not in client.requests[0] or BINDING_BETA not in str(
        client.requests[0]["extra_headers"]
    )

    assert made.set_effort("max") == "max"
    await run(made, [user("hello")])
    assert client.requests[1]["output_config"]["effort"] == "max"


async def test_reasoning_turned_off_sends_the_request_as_the_sdk_builds_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for off in (False, {"enabled": False, "online": False}):
        made, client = model(monkeypatch, final(words("hi")), reasoning=off)
        await run(made, [user("hello")])
        assert "thinking" not in client.requests[0]
        assert "effort" not in (client.requests[0].get("output_config") or {})
        assert made.effort is None


async def test_a_model_that_does_not_take_the_setting_is_sent_nothing_new(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made, client = model(monkeypatch, final(words("hi")), name="claude-haiku-4-5")
    await run(made, [user("hello")])
    assert "thinking" not in client.requests[0]
    assert "output_config" not in client.requests[0]


async def test_a_gateway_is_asked_for_the_summary_but_not_to_keep_reasoning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made, client = model(
        monkeypatch,
        final(thinking("plan"), use("c1")),
        final(words("done")),
        base_url="https://gateway.example.test/v1",
    )
    assert made.carries_reasoning is False
    await run(made, [user("go")])
    await run(made, [user("go"), called("c1"), result("c1")])
    assert client.requests[0]["thinking"] == {"type": "adaptive", "display": "summarized"}
    assert BINDING_BETA not in str(client.requests[0].get("extra_headers") or {})
    assert kinds(assistant_turns(client.requests[1])[0]) == ["tool_use"]


async def test_an_answer_in_a_given_shape_is_left_to_the_sdk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made, client = model(monkeypatch)
    seen: list[Any] = []

    async def plain(self: Any, messages: Any, tools: Any = None, **kwargs: Any) -> Any:
        seen.append(kwargs)
        yield SimpleNamespace(done=True)

    monkeypatch.setattr(AnthropicModel, "stream", plain)
    shape = {
        "type": "json_schema",
        "json_schema": {"name": "answer", "schema": {"type": "object", "properties": {}}},
    }
    chunks = await run(made, [user("hello")], response_format=shape)
    assert [chunk.done for chunk in chunks] == [True]
    assert client.requests == []
    assert seen and seen[0]["response_format"] == shape


# ----------------------------------------------------------------- stream --


async def test_reasoning_streams_as_reasoning_and_text_as_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reply = final(thinking("first"), thinking("second"), words("the answer"), use("c1"))
    made, _ = model(monkeypatch, reply)
    chunks = await run(made, [user("go")])
    assert "".join(chunk.reasoning or "" for chunk in chunks) == "first\n\nsecond"
    assert "".join(chunk.content or "" for chunk in chunks) == "the answer"
    calls = [call for chunk in chunks for call in (chunk.tool_calls or [])]
    assert [(call.id, call.name) for call in calls] == [("c1", "read")]
    last = chunks[-1]
    assert last.done and last.stop_reason == "end_turn"
    assert last.usage == {
        "prompt_tokens": 10,
        "completion_tokens": 4,
        "cache_read_input_tokens": 6,
    }


async def test_a_reply_the_safety_system_stopped_says_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stopped = final(stop="refusal", stop_details=SimpleNamespace(category="cyber"))
    made, _ = model(monkeypatch, stopped)
    chunks = await run(made, [user("go")])
    said = "".join(chunk.content or "" for chunk in chunks)
    assert "declined this request" in said and "(cyber)" in said and "/model" in said
    assert chunks[-1].stop_reason == "refusal"

    partly = final(words("so far"), stop="refusal")
    made, _ = model(monkeypatch, partly)
    said = "".join(chunk.content or "" for chunk in await run(made, [user("go")]))
    assert said == "so far"


# ------------------------------------------------------- refused additions --


async def test_an_endpoint_that_refuses_an_addition_is_asked_again_with_less(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made, client = model(
        monkeypatch,
        Refused("thinking.block_binding: Extra inputs are not permitted"),
        Refused("thinking: adaptive is not supported by this deployment"),
        final(words("hi")),
        final(words("again")),
    )
    chunks = await run(made, [user("hello")])
    assert "".join(chunk.content or "" for chunk in chunks) == "hi"
    first, second, third = client.requests
    assert "block_binding" in first["thinking"]
    assert second["thinking"] == {"type": "adaptive", "display": "summarized"}
    assert BINDING_BETA not in str(second.get("extra_headers") or {})
    assert "thinking" not in third and "output_config" not in third
    assert made._level == PLAIN

    # It is not offered again.
    await run(made, [user("hello")])
    assert "thinking" not in client.requests[3]


@pytest.mark.parametrize(
    "problem",
    [
        Refused("prompt is too long: 1200000 tokens > 1000000 maximum"),
        Refused("Overloaded", status_code=529),
        Refused("thinking is unavailable", status_code=500),
        RuntimeError("connection reset"),
    ],
)
async def test_another_failure_is_the_callers_to_hear(
    monkeypatch: pytest.MonkeyPatch, problem: Exception
) -> None:
    made, client = model(monkeypatch, problem, final(words("never")))
    with pytest.raises(type(problem)):
        await run(made, [user("hello")])
    assert len(client.requests) == 1
    assert made._level == FULL


async def test_stepping_down_once_keeps_the_summary(monkeypatch: pytest.MonkeyPatch) -> None:
    made, client = model(
        monkeypatch,
        Refused("anthropic-beta: unknown beta thinking-binding-controls"),
        final(thinking("plan"), words("hi")),
    )
    chunks = await run(made, [user("hello")])
    assert "".join(chunk.reasoning or "" for chunk in chunks) == "plan"
    assert made._level == SHOWN
    assert client.requests[1]["output_config"]["effort"] == "medium"


# ------------------------------------------------- reasoning sent back --


async def test_a_reply_goes_back_with_its_reasoning_within_the_task(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made, client = model(
        monkeypatch,
        final(thinking("read it first", "s1"), words("Reading."), use("c1", path="a.py")),
        final(words("done")),
    )
    await run(made, [user("go")])
    await run(made, [user("go"), called("c1", "Reading."), result("c1")])
    back = assistant_turns(client.requests[1])[0]
    assert kinds(back) == ["thinking", "text", "tool_use"]
    assert back[0] == {"type": "thinking", "thinking": "read it first", "signature": "s1"}
    assert back[2]["id"] == "c1" and back[2]["input"] == {"path": "a.py"}


async def test_reasoning_of_an_earlier_task_is_left_out(monkeypatch: pytest.MonkeyPatch) -> None:
    made, client = model(
        monkeypatch,
        final(thinking("old"), use("c1", path="a.py")),
        final(words("done")),
        final(words("next")),
    )
    await run(made, [user("go")])
    history = [user("go"), called("c1"), result("c1")]
    await run(made, history)
    assert kinds(assistant_turns(client.requests[1])[0]) == ["thinking", "tool_use"]

    done = Message(role=Role.ASSISTANT, content="done")
    await run(made, [*history, done, user("and now?")])
    assert kinds(assistant_turns(client.requests[2])[0]) == ["tool_use"]


async def test_a_turn_the_engine_rewrote_goes_back_without_its_reasoning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made, client = model(
        monkeypatch,
        final(thinking("plan"), words("Reading."), use("c1", path="a.py")),
        final(words("done")),
    )
    await run(made, [user("go")])
    await run(made, [user("go"), called("c1", "Reading (shortened)."), result("c1")])
    assert "thinking" not in kinds(assistant_turns(client.requests[1])[0])


async def test_a_reply_without_reasoning_or_without_a_call_is_not_kept(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made, _ = model(
        monkeypatch,
        final(words("Reading."), use("c1")),
        final(thinking("think"), words("the end")),
        final(thinking("think"), SimpleNamespace(type="server_tool_use", id="s1"), use("c2")),
    )
    for _ in range(3):
        await run(made, [user("go")])
    assert made._kept == {}


async def test_only_so_many_replies_are_remembered(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(claude, "KEPT_REPLIES", 2)
    made, _ = model(monkeypatch, *(final(thinking("t"), use(f"c{i}")) for i in range(4)))
    for _ in range(4):
        await run(made, [user("go")])
    assert list(made._kept) == ["c2", "c3"]


async def test_blocks_the_service_left_out_are_counted(monkeypatch: pytest.MonkeyPatch) -> None:
    noted = [
        {"type": "thinking_dropped", "reason": "prefix_mismatch"},
        {"type": "something_else"},
        {"type": "thinking_dropped", "reason": "prefix_mismatch"},
    ]
    made, _ = model(
        monkeypatch,
        final(words("a"), model_extra={"input_transformations": noted}),
        final(words("b"), model_extra={"input_transformations": []}),
    )
    await run(made, [user("go")])
    await run(made, [user("go")])
    assert made.dropped == 2


# ---------------------------------------------------------- in a session --


async def test_a_thought_is_shown_stored_and_shown_again_on_resume(project: Path) -> None:
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    await session.prompt(say("think about the README"))
    thought = "".join(host.thoughts)
    assert thought.startswith("The request starts with the word think")
    assert "After thinking it over: about the README" in host.text
    kept = [entry for entry in session.store.transcript() if entry.get("kind") == "thought"]
    assert [entry["text"] for entry in kept] == [thought.strip()]
    session_id = session.id
    await session.close()

    again = RecordingHost()
    resumed = await Session.open(store=SessionStore(project.resolve(), session_id), host=again)
    await resumed.replay()
    assert again.thoughts == [thought.strip()]
    assert "After thinking it over" in again.text
    await resumed.close()


async def test_effort_is_shown_on_a_model_without_the_setting(
    project: Path, host: RecordingHost
) -> None:
    # The command itself is covered in test_effort.py.
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    await session.prompt(say("/effort"))
    assert host.notices[-1][1:] == ("Effort", "demo:coder has no effort setting.")
    await session.close()
