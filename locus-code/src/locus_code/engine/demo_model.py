# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The ``demo:`` model: no network, no key, the same answer every time.

It does not understand language. It reacts to a few keywords with real tool
calls, so the whole product can be driven end to end, by a person trying it
or by a test, on a machine with no model access::

    locus-code --model demo:coder

Everything below the model is real: the tools run, the permission gate asks,
files change.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
from collections.abc import AsyncIterator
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

For real work, pick a model: `/model`, or start with `--model oci:openai.gpt-4.1`.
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
        step = len(results)
        low = request.lower()
        n = self._calls
        path_match = _PATH.search(request)
        path = path_match.group(1) if path_match else None
        edit_tool = "edit" if "edit" in offered else "apply_patch"

        if low.startswith("json ") and step == 0:
            # A raw tool call, for driving one tool exactly: json {"tool": ..., "args": {...}}
            try:
                spec = json.loads(request[5:])
                return _call(str(spec["tool"]), n, **dict(spec.get("args") or {}))
            except (ValueError, KeyError, TypeError) as exc:
                return f"Not a tool call: {exc}"
        if low.startswith("json "):
            return f"Result:\n\n```\n{results[-1][:1500]}\n```"

        if "plan mode is on" in prompt.lower() and "exit_plan_mode" in offered:
            if step == 0:
                return _call("ls", n, path=".")
            if step == 1:
                return _call(
                    "exit_plan_mode",
                    n,
                    plan=(
                        "## Plan\n\n1. Create `PLAN_DEMO.md` describing the change.\n"
                        "2. Run the tests.\n\nNothing has been changed yet."
                    ),
                )
            if step == 2 and "approved" in results[-1].lower():
                return _call(
                    "write",
                    n,
                    path="PLAN_DEMO.md",
                    content="# Plan demo\n\nApproved and written.\n",
                )
            if step == 3:
                return "The plan was approved, and `PLAN_DEMO.md` is written."
            return "Staying in plan mode. Tell me what to change in the plan."

        if low.startswith(("read ", "show ", "open ", "cat ")) and path:
            if step == 0:
                return _call("read", n, path=path)
            lines = _strip_numbers(results[-1])
            if not lines:
                return f"I could not read `{path}`:\n\n```\n{results[-1][:400]}\n```"
            head = "\n".join(lines[:5])
            return f"`{path}` has {len(lines)} lines. It starts:\n\n```\n{head}\n```"

        if low.startswith(("edit", "change", "fix", "update")):
            if not path:
                return "Name the file to edit, for example `edit README.md`."
            if step == 0:
                return _call("read", n, path=path)
            if step == 1:
                lines = _strip_numbers(results[-1])
                if not lines:
                    return f"I could not read `{path}`, so I did not change it."
                first = next((line for line in lines if line.strip()), lines[0])
                suffix = os.path.splitext(path)[1].lower()
                if suffix in (".md", ".txt", ".rst", ""):
                    new = f"{first}\n\nEdited by the Locus Code demo model."
                else:
                    mark = _COMMENTS.get(suffix, "# ")
                    new = f"{mark}Edited by the Locus Code demo model.\n{first}"
                if edit_tool == "edit":
                    return _call("edit", n, path=path, old=first, new=new)
                added = "\n".join(f"+{line}" for line in new.splitlines())
                patch = (
                    f"*** Begin Patch\n*** Update File: {path}\n@@\n-{first}\n{added}\n"
                    "*** End Patch"
                )
                return _call("apply_patch", n, input=patch)
            if "declined" in results[-1].lower() or results[-1].lower().startswith("refused"):
                return f"Understood. `{path}` is unchanged."
            return f"Done. I added one line to `{path}`."

        if low.startswith(("write ", "create ")):
            target = path or "notes.txt"
            if step == 0:
                return _call(
                    "write", n, path=target, content="Written by the Locus Code demo model.\n"
                )
            if "declined" in results[-1].lower() or results[-1].lower().startswith("refused"):
                return f"Understood. `{target}` was not written."
            return f"Created `{target}`."

        if low.startswith(("run ", "$ ")) or low in ("run", "test", "tests"):
            if low in ("test", "tests", "run the tests", "run tests"):
                command = "echo ok"
            elif low == "run":
                command = "ls -la"
            else:
                command = request.split(" ", 1)[1].strip()
            if step == 0:
                return _call("bash", n, command=command)
            status = results[-1].splitlines()[0] if results[-1] else "no result"
            if "declined" in results[-1].lower():
                return "Understood. I did not run it."
            return f"`{command}` finished: **{status}**."

        if low.startswith(("search ", "find ", "grep ")):
            pattern = request.split(" ", 1)[1].strip() or "TODO"
            if step == 0:
                return _call("grep", n, pattern=pattern)
            hits = [line for line in results[-1].splitlines() if ":" in line]
            if not hits:
                return f"No matches for `{pattern}`."
            shown = "\n".join(f"- `{h[:100]}`" for h in hits[:5])
            return f"{len(hits)} match(es) for `{pattern}`:\n\n{shown}"

        if low.startswith(("todo", "plan")):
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

            if step == 0:
                return _call("todo_write", n, items=todos(0))
            if step == 1:
                return _call("ls", n, path=".")
            if step == 2:
                return _call("todo_write", n, items=todos(1))
            if step == 3:
                return _call("glob", n, pattern="**/*.py")
            if step == 4:
                return _call("todo_write", n, items=todos(3))
            files = [line for line in results[3].splitlines() if line.strip()]
            return f"All three steps are done. The workspace has {len(files)} Python file(s)."

        if low.startswith(("explore", "delegate", "subagent")) and "task" in offered:
            if step == 0:
                return _call(
                    "task",
                    n,
                    description="List the workspace",
                    prompt="read README.md",
                    subagent_type="explore",
                )
            # The last line of a task result is bookkeeping for the model.
            report = re.sub(r"\n*\[task_id=[^\]]*\]\s*\Z", "", results[-1])
            return f"The subagent reported:\n\n{report[:600]}"

        if low.startswith("ask") and "ask_user" in offered:
            if step == 0:
                return _call(
                    "ask_user",
                    n,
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
                for line in results[-1].splitlines()
                if line.strip().lower().startswith("answer:")
            ]
            if not answers:
                return "No answer came back, so I will not assume one."
            return f"You answered **{', '.join(answers)}**."

        if low.startswith("fetch ") and "web_fetch" in offered:
            url = request.split(" ", 1)[1].strip()
            if step == 0:
                return _call("web_fetch", n, url=url)
            return f"Fetched `{url}`: {len(results[-1]):,} characters."

        if low.startswith(("slow", "sleep")):
            if step == 0:
                return _call("bash", n, command="sleep 30; echo finished")
            return f"The long command ended: {results[-1][:80]}"

        if low.startswith(("markdown", "format")):
            return MARKDOWN

        if low.startswith("think"):
            return "After thinking it over: " + (request[5:].strip() or "nothing was asked.")

        if low.startswith("crash"):
            raise RuntimeError("the demo model was asked to fail")

        if low.startswith("echo "):
            return request[5:]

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
