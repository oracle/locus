# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The ``demo:`` model: no network, no key, the same answer every time.

It does not understand language. It reacts to a few keywords with real tool
calls, so the whole product can be driven end to end, by a person trying it
or by a test, on a machine with no model access::

    locus --model demo:coder

Everything below the model is real: the tools run, the permission gate asks,
files change.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from locus.core.events import ModelChunkEvent
from locus.core.media import estimate_tokens, strip_images
from locus.core.messages import Message
from locus.models.base import ModelResponse
from locus.testing import FunctionModel, text, tool_call

HELP = """\
This is the **offline demo model**. It does not understand language: it reacts to keywords \
so you can see Locus Code work without a model. The tools it calls are real.

Try:

- `read README.md` reads a file
- `search TODO` greps the workspace
- `edit README.md` changes a file (you are asked first)
- `write notes.txt` creates a file
- `run ls -la` runs a command (you are asked first)
- `todo` keeps a task list while it works
- `explore` hands a question to a subagent
- `ask` asks you a question
- `markdown` prints formatted text
- `think about it` shows reasoning before the answer
- `slow` runs a long command, to try Esc

For real work, pick a model: `/model`, or start with `--model oci:openai.gpt-oss-120b`.
"""

THOUGHT = (
    "The request starts with the word think, so the reasoning comes first.\n\n"
    "Then the answer follows it."
)

MARKDOWN = """\
# Formatting sample

Text can be **bold**, *italic*, `inline code`, or a [link](https://docs.oracle.com).

## A list

1. First, read the code.
2. Then change it:
   - one small edit
   - one test
3. Run the tests.

## Code

```python
def greet(name: str) -> str:
    return f"hello, {name}"
```

## A table

| Tool | Kind | Asks first |
|---|---|---|
| read | read | no |
| edit | edit | yes |
| bash | execute | yes |

> Nothing above was computed: it is fixed text from the demo model.
"""

_PATH = re.compile(r"(?<![\w/.-])([\w./-]+\.[A-Za-z0-9]{1,8}|[\w.-]+/[\w./-]+)(?![\w/-])")
_COMMENTS = {
    ".py": "# ", ".sh": "# ", ".rb": "# ", ".yaml": "# ", ".yml": "# ", ".toml": "# ",
    ".js": "// ", ".ts": "// ", ".tsx": "// ", ".jsx": "// ", ".go": "// ", ".java": "// ",
    ".c": "// ", ".h": "// ", ".cpp": "// ", ".rs": "// ", ".swift": "// ", ".kt": "// ",
    ".sql": "-- ", ".lua": "-- ",
}  # fmt: skip


def _role(message: Message) -> str:
    return str(getattr(message.role, "value", message.role))


def _request(prompt: str) -> str:
    """The person's own words: the prompt without the context the engine added."""
    cut = prompt.find("\n<")
    return (prompt if cut < 0 else prompt[:cut]).strip()


def _strip_numbers(read_result: str) -> list[str]:
    """The lines of a ``read`` result without their line-number gutter."""
    lines = []
    for line in read_result.splitlines():
        match = re.match(r"^\s*\d+\t(.*)$", line)
        if match:
            lines.append(match.group(1))
    return lines


def _call(name: str, call_no: int, /, **arguments: Any) -> ModelResponse:
    return tool_call(name, call_id=f"demo_{name}_{call_no}", arguments=arguments)


@dataclass
class _Turn:
    """One answer of the demo model: what was asked, and how far its tool calls have come.

    Each method is a scene: what the model does for one keyword, or ``None``
    when the request is not for it.
    """

    request: str
    prompt: str
    results: list[str]
    offered: set[str]
    #: How many answers the model has given: it numbers the tool calls.
    n: int
    #: How many tool results have come back since the request.
    step: int = 0
    low: str = ""
    #: The file the request names, when it names one.
    path: str | None = None
    edit_tool: str = "edit"

    def __post_init__(self) -> None:
        self.step = len(self.results)
        self.low = self.request.lower()
        path_match = _PATH.search(self.request)
        self.path = path_match.group(1) if path_match else None
        self.edit_tool = "edit" if "edit" in self.offered else "apply_patch"

    def raw_call(self) -> ModelResponse | str | None:
        """Raw tool calls, for driving tools exactly: ``json {"tool": ..., "args": {...}}``.

        A list of them is made one call after the other, each once the one before
        has its result.
        """
        if not self.low.startswith("json "):
            return None
        try:
            spec = json.loads(self.request[5:])
            calls = spec if isinstance(spec, list) else [spec]
            if self.step < len(calls):
                call = calls[self.step]
                return _call(str(call["tool"]), self.n, **dict(call.get("args") or {}))
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            return f"Not a tool call: {exc}"
        if not self.results:
            return "Not a tool call: the list is empty"
        return f"Result:\n\n```\n{self.results[-1][:1500]}\n```"

    def planning(self) -> ModelResponse | str | None:
        """In plan mode: look, present a plan, and write once it is approved."""
        if not ("plan mode is on" in self.prompt.lower() and "exit_plan_mode" in self.offered):
            return None
        if self.step == 0:
            return _call("ls", self.n, path=".")
        if self.step == 1:
            return _call(
                "exit_plan_mode",
                self.n,
                plan=(
                    "## Plan\n\n1. Create `PLAN_DEMO.md` describing the change.\n"
                    "2. Run the tests.\n\nNothing has been changed yet."
                ),
            )
        if self.step == 2 and "approved" in self.results[-1].lower():
            return _call(
                "write",
                self.n,
                path="PLAN_DEMO.md",
                content="# Plan demo\n\nApproved and written.\n",
            )
        if self.step == 3:
            return "The plan was approved, and `PLAN_DEMO.md` is written."
        return "Staying in plan mode. Tell me what to change in the plan."

    def reading(self) -> ModelResponse | str | None:
        """``read FILE``: read it and say how it starts."""
        if not (self.low.startswith(("read ", "show ", "open ", "cat ")) and self.path):
            return None
        if self.step == 0:
            return _call("read", self.n, path=self.path)
        lines = _strip_numbers(self.results[-1])
        if not lines:
            return f"I could not read `{self.path}`:\n\n```\n{self.results[-1][:400]}\n```"
        head = "\n".join(lines[:5])
        return f"`{self.path}` has {len(lines)} lines. It starts:\n\n```\n{head}\n```"

    def editing(self) -> ModelResponse | str | None:
        """``edit FILE``: read it, then add one line to it."""
        if not self.low.startswith(("edit", "change", "fix", "update")):
            return None
        if not self.path:
            return "Name the file to edit, for example `edit README.md`."
        if self.step == 0:
            return _call("read", self.n, path=self.path)
        if self.step == 1:
            lines = _strip_numbers(self.results[-1])
            if not lines:
                return f"I could not read `{self.path}`, so I did not change it."
            first = next((line for line in lines if line.strip()), lines[0])
            suffix = os.path.splitext(self.path)[1].lower()
            if suffix in (".md", ".txt", ".rst", ""):
                new = f"{first}\n\nEdited by the Locus Code demo model."
            else:
                mark = _COMMENTS.get(suffix, "# ")
                new = f"{mark}Edited by the Locus Code demo model.\n{first}"
            if self.edit_tool == "edit":
                return _call("edit", self.n, path=self.path, old=first, new=new)
            added = "\n".join(f"+{line}" for line in new.splitlines())
            patch = (
                f"*** Begin Patch\n*** Update File: {self.path}\n@@\n-{first}\n{added}\n"
                "*** End Patch"
            )
            return _call("apply_patch", self.n, input=patch)
        if "declined" in self.results[-1].lower() or self.results[-1].lower().startswith("refused"):
            return f"Understood. `{self.path}` is unchanged."
        return f"Done. I added one line to `{self.path}`."

    def writing(self) -> ModelResponse | str | None:
        """``write FILE``: create it."""
        if not self.low.startswith(("write ", "create ")):
            return None
        target = self.path or "notes.txt"
        if self.step == 0:
            return _call(
                "write", self.n, path=target, content="Written by the Locus Code demo model.\n"
            )
        if "declined" in self.results[-1].lower() or self.results[-1].lower().startswith("refused"):
            return f"Understood. `{target}` was not written."
        return f"Created `{target}`."

    def running(self) -> ModelResponse | str | None:
        """``run COMMAND``: run it and report how it ended."""
        if not (self.low.startswith(("run ", "$ ")) or self.low in ("run", "test", "tests")):
            return None
        if self.low in ("test", "tests", "run the tests", "run tests"):
            command = "echo ok"
        elif self.low == "run":
            command = "ls -la"
        else:
            command = self.request.split(" ", 1)[1].strip()
        if self.step == 0:
            return _call("bash", self.n, command=command)
        status = self.results[-1].splitlines()[0] if self.results[-1] else "no result"
        if "declined" in self.results[-1].lower():
            return "Understood. I did not run it."
        return f"`{command}` finished: **{status}**."

    def searching(self) -> ModelResponse | str | None:
        """``search PATTERN``: grep for it."""
        if not self.low.startswith(("search ", "find ", "grep ")):
            return None
        pattern = self.request.split(" ", 1)[1].strip() or "TODO"
        if self.step == 0:
            return _call("grep", self.n, pattern=pattern)
        hits = [line for line in self.results[-1].splitlines() if ":" in line]
        if not hits:
            return f"No matches for `{pattern}`."
        shown = "\n".join(f"- `{h[:100]}`" for h in hits[:5])
        return f"{len(hits)} match(es) for `{pattern}`:\n\n{shown}"

    def listing(self) -> ModelResponse | str | None:
        """``todo``: a task list worked through in three steps."""
        if not self.low.startswith(("todo", "plan")):
            return None
        items = ["Look at the workspace", "List the Python files", "Report"]

        def todos(done: int) -> list[dict[str, str]]:
            return [
                {
                    "content": item,
                    "status": "completed"
                    if i < done
                    else "in_progress"
                    if i == done
                    else "pending",
                }
                for i, item in enumerate(items)
            ]

        if self.step == 0:
            return _call("todo_write", self.n, items=todos(0))
        if self.step == 1:
            return _call("ls", self.n, path=".")
        if self.step == 2:
            return _call("todo_write", self.n, items=todos(1))
        if self.step == 3:
            return _call("glob", self.n, pattern="**/*.py")
        if self.step == 4:
            return _call("todo_write", self.n, items=todos(3))
        files = [line for line in self.results[3].splitlines() if line.strip()]
        return f"All three steps are done. The workspace has {len(files)} Python file(s)."

    def delegating(self) -> ModelResponse | str | None:
        """``explore``: hand a small task to a subagent."""
        if not (
            self.low.startswith(("explore", "delegate", "subagent")) and "task" in self.offered
        ):
            return None
        if self.step == 0:
            return _call(
                "task",
                self.n,
                description="List the workspace",
                prompt="read README.md",
                subagent_type="explore",
            )
        # The last line of a task result is bookkeeping for the model.
        report = re.sub(r"\n*\[task_id=[^\]]*\]\s*\Z", "", self.results[-1])
        return f"The subagent reported:\n\n{report[:600]}"

    def asking(self) -> ModelResponse | str | None:
        """``ask``: put a question to the person."""
        if not (self.low.startswith("ask") and "ask_user" in self.offered):
            return None
        if self.step == 0:
            return _call(
                "ask_user",
                self.n,
                questions=[
                    {
                        "question": "Which test runner does this project use?",
                        "header": "Test runner",
                        "options": [
                            {"label": "pytest", "description": "Python's usual choice"},
                            {"label": "vitest", "description": "For a TypeScript project"},
                        ],
                    }
                ],
            )
        answers = [
            line.split(":", 1)[1].strip()
            for line in self.results[-1].splitlines()
            if line.strip().lower().startswith("answer:")
        ]
        if not answers:
            return "No answer came back, so I will not assume one."
        return f"You answered **{', '.join(answers)}**."

    def fetching(self) -> ModelResponse | str | None:
        """``fetch URL``: fetch a page."""
        if not (self.low.startswith("fetch ") and "web_fetch" in self.offered):
            return None
        url = self.request.split(" ", 1)[1].strip()
        if self.step == 0:
            return _call("web_fetch", self.n, url=url)
        return f"Fetched `{url}`: {len(self.results[-1]):,} characters."

    def waiting(self) -> ModelResponse | str | None:
        """``slow``: a command that takes a while, to be interrupted."""
        if not self.low.startswith(("slow", "sleep")):
            return None
        if self.step == 0:
            return _call("bash", self.n, command="sleep 30; echo finished")
        return f"The long command ended: {self.results[-1][:80]}"

    def formatting(self) -> ModelResponse | str | None:
        """``markdown``: a sample of everything the interface renders."""
        if not self.low.startswith(("markdown", "format")):
            return None
        return MARKDOWN

    def thinking(self) -> ModelResponse | str | None:
        """``think``: an answer that comes after a thought."""
        if not self.low.startswith("think"):
            return None
        return "After thinking it over: " + (self.request[5:].strip() or "nothing was asked.")

    def crashing(self) -> ModelResponse | str | None:
        """``crash``: fail, as a model can."""
        if not self.low.startswith("crash"):
            return None
        raise RuntimeError("the demo model was asked to fail")

    def echoing(self) -> ModelResponse | str | None:
        """``echo TEXT``: say it back."""
        if not self.low.startswith("echo "):
            return None
        return self.request[5:]


#: The scenes in the order they are tried: the first that answers is the answer.
_SCENES = (
    _Turn.raw_call,
    _Turn.planning,
    _Turn.reading,
    _Turn.editing,
    _Turn.writing,
    _Turn.running,
    _Turn.searching,
    _Turn.listing,
    _Turn.delegating,
    _Turn.asking,
    _Turn.fetching,
    _Turn.waiting,
    _Turn.formatting,
    _Turn.thinking,
    _Turn.crashing,
    _Turn.echoing,
)


class DemoModel(FunctionModel):
    """A keyword-driven stand-in for a model. See the module docstring."""

    def __init__(self, model_id: str = "coder", **_: Any) -> None:
        super().__init__(self._respond, context_window=200_000)
        self.model_id = model_id
        self._calls = 0
        try:
            self._delay = float(os.environ.get("LOCUS_CODE_DEMO_DELAY", "0.012"))
        except ValueError:
            self._delay = 0.012

    # ------------------------------------------------------------ script --

    def _respond(self, messages: list[Message], tools: list[dict[str, Any]]) -> ModelResponse:
        offered = set()
        for schema in tools:
            inner = schema.get("function")
            offered.add(str((inner if isinstance(inner, dict) else schema).get("name", "")))
        last_user = max((i for i, m in enumerate(messages) if _role(m) == "user"), default=-1)
        # It reads words only: a picture is a placeholder to it, as to a person.
        prompt = strip_images(messages[last_user].content or "") if last_user >= 0 else ""
        results = [
            strip_images(m.content or "") for m in messages[last_user + 1 :] if _role(m) == "tool"
        ]
        self._calls += 1
        if not offered and prompt.lstrip().startswith(("<conversation>", "<previous_summary>")):
            # Asked to summarize a conversation (compaction): say what it can.
            asked = [line[6:] for line in prompt.splitlines() if line.startswith("USER: ")]
            response: ModelResponse | str = (
                "## Goal\nDemo conversation (the offline model cannot summarize).\n"
                f"## Progress\n{prompt.count(chr(10))} lines of conversation were folded here."
                + (
                    "\n## Requests\n" + "\n".join(f"- {a[:80]}" for a in asked[:10])
                    if asked
                    else ""
                )
            )
        else:
            response = self._script(_request(prompt), prompt, results, offered)
        if isinstance(response, str):
            response = text(response)
        sent = sum(estimate_tokens(m.content) for m in messages)
        said = len(response.message.content or "") // 4 + 12 * len(response.message.tool_calls)
        return response.model_copy(
            update={"usage": {"prompt_tokens": sent, "completion_tokens": max(said, 1)}}
        )

    def _script(
        self, request: str, prompt: str, results: list[str], offered: set[str]
    ) -> ModelResponse | str:
        turn = _Turn(request, prompt, results, offered, self._calls)
        for scene in _SCENES:
            said = scene(turn)
            if said is not None:
                return said
        return HELP

    # ---------------------------------------------------------- streaming --

    async def stream(
        self,
        messages: list[Message],
        tools: list[dict[str, Any]] | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[ModelChunkEvent]:
        """Stream the reply a few characters at a time, like a model would."""
        response = await self.complete(messages, tools, **kwargs)
        content = response.message.content or ""
        for piece in re.findall(r"\S+\s*|\s+", self._thought(messages)):
            yield ModelChunkEvent(reasoning=piece)
        for piece in re.findall(r"\S+\s*|\s+", content):
            if self._delay:
                await asyncio.sleep(self._delay)
            yield ModelChunkEvent(content=piece)
        if response.message.tool_calls:
            yield ModelChunkEvent(tool_calls=list(response.message.tool_calls))
        yield ModelChunkEvent(done=True, usage=response.usage, stop_reason=response.stop_reason)

    @staticmethod
    def _thought(messages: list[Message]) -> str:
        """The reasoning shown before an answer: only when the request asks to think."""
        last_user = max((i for i, m in enumerate(messages) if _role(m) == "user"), default=-1)
        if last_user < 0 or last_user != len(messages) - 1:
            return ""
        request = _request(strip_images(messages[last_user].content or ""))
        return THOUGHT if request.lower().startswith("think") else ""


def demo_factory(model_id: str, **kwargs: Any) -> DemoModel:
    """The provider factory registered under the ``demo`` prefix."""
    return DemoModel(model_id, **kwargs)
