# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Saved workflows: the file, the helpers in front of it, and a run in a session."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from locus.testing import text, tool_call

from conftest import RecordingHost, say
from locus_code.engine import background, codemode, confine, workflows
from locus_code.engine.demo_model import DemoModel
from locus_code.engine.session import Session
from locus_code.engine.settings import trust

COUNT = '''\
"""Count the lines of the files named in the arguments.

Arguments: the files, separated by spaces.
"""
total = 0
for name in args.split():
    total += len(tools.call("read", path=name).splitlines())
print(sh("echo counted", "Say that it was counted").strip())
result = total
'''

ASK_ONE = '''\
"""Have one subagent count the files."""
result = agent("Count the files under src.", kind="explore", label="count the files")
'''

ASK_TWO = '''\
"""Have two subagents look at once."""
result = parallel(
    dict(prompt="Look at the first half.", kind="explore", label="first half"),
    "Look at the second half.",
)
'''


class StayingHost(RecordingHost):
    """A host whose person stays between turns, as in the terminal."""

    interactive = True


def write(folder: Path, name: str, code: str = COUNT) -> Path:
    directory = folder / "workflows"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{name}.py"
    path.write_text(code, encoding="utf-8")
    return path


def call(tool: str, **args: Any) -> list[dict[str, Any]]:
    return say("json " + json.dumps({"tool": tool, "args": args}))


def sent(session: Session) -> str:
    messages = session.agent.model.received_messages[-1]
    return "\n".join(
        m.content or "" for m in messages if getattr(m.role, "value", m.role) == "user"
    )


def returned(session: Session) -> dict[str, Any]:
    """What the model was handed back by the workflow it ran."""
    messages = session.agent.model.received_messages[-1]
    results = [m.content or "" for m in messages if getattr(m.role, "value", m.role) == "tool"]
    return codemode.parts(results[-1])


def is_main(model: Any) -> bool:
    system = next((m.content or "" for m in model.received_messages[-1] if m.role == "system"), "")
    return "You are Locus Code" in system


@pytest.fixture
def plain(home: Path, project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A trusted project on a machine with no sandbox, where programs run all the same."""
    monkeypatch.setenv("LOCUS_CODE_NO_SANDBOX", "1")
    (home / "settings.json").write_text(json.dumps({"programs": {"unconfined": True}}))
    trust(project)


# ---------------------------------------------------------------- the file --


def test_a_workflow_is_described_by_its_docstring(project: Path) -> None:
    path = write(project / ".locus", "count-lines")
    found, held = workflows.saved(project, trusted=True)
    assert held == 0
    (workflow,) = found.values()
    assert (workflow.name, workflow.source, workflow.path) == ("count-lines", "project", path)
    assert workflow.description == "Count the lines of the files named in the arguments."


def test_what_is_wrong_with_a_file_is_said_and_the_rest_load(project: Path) -> None:
    folder = project / ".locus"
    write(folder, "good")
    write(folder, "Bad_Name")
    write(folder, "broken", "def (:\n")
    write(folder, "silent", "result = 1\n")
    problems: list[str] = []
    found, _ = workflows.saved(project, trusted=True, problems=problems)
    assert sorted(found) == ["good", "silent"]
    assert found["silent"].description == "(its file has no docstring saying what it does)"
    said = "\n".join(problems)
    assert "Bad_Name.py: a workflow is named in lower-case words joined by hyphens" in said
    assert "broken.py: not a Python program" in said


def test_a_folder_that_is_not_trusted_brings_none(project: Path, home: Path) -> None:
    write(project / ".locus", "theirs")
    write(project / ".locus", "also-theirs")
    write(home, "mine")
    found, held = workflows.saved(project, trusted=False)
    assert sorted(found) == ["mine"] and held == 2
    listed = workflows.listing(found, held)
    assert "- mine: Count the lines" in listed
    assert "2 workflows of this folder are held back" in listed and "/trust" in listed

    found, held = workflows.saved(project, trusted=True)
    assert sorted(found) == ["also-theirs", "mine", "theirs"] and held == 0


def test_a_projects_workflow_wins_over_the_persons(project: Path, home: Path) -> None:
    write(home, "count-lines", '"""The person\'s."""\n')
    write(project / ".locus", "count-lines")
    found, _ = workflows.saved(project, trusted=True)
    assert found["count-lines"].source == "project"


def test_the_program_is_the_helpers_the_arguments_and_the_file(project: Path) -> None:
    write(project / ".locus", "count-lines")
    workflow = workflows.saved(project, trusted=True)[0]["count-lines"]
    program = workflow.program("a.txt it's")
    assert program.startswith(workflows.PRELUDE)
    assert 'args = "a.txt it\'s"\n"""Count the lines' in program
    compile(program, "count-lines", "exec")
    compile(workflows.FORMAT, "the form shown to the model", "exec")

    write(project / ".locus", "huge", "x = 1\n" * (workflows.MAX_SOURCE // 6 + 1))
    huge = workflows.saved(project, trusted=True)[0]["huge"]
    with pytest.raises(ValueError, match="longer than"):
        huge.program()


class FakeTools:
    """Stands in for the ``tools`` a program has: answers from a script."""

    def __init__(self, waits: int = 2, places: int | None = None, printed: str = "") -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.waits = waits
        self.asked: dict[str, int] = {}
        #: How many may work in the background at once, and who does now.
        self.places = places
        self.working: set[str] = set()
        self.most = 0
        #: What ``git diff --name-only`` prints.
        self.printed = printed

    def call(self, name: str, **arguments: Any) -> str:
        self.calls.append((name, arguments))
        if name == "bash" and arguments["command"].startswith(("true", "git diff")):
            return f"exit 0\n{self.printed or workflows.NO_OUTPUT}"
        if name == "bash":
            return "exit 0\nhello\n" if "fail" not in arguments["command"] else "exit 2\nno"
        if name == "task" and arguments.get("background"):
            number = sum(1 for called, _ in self.calls if called == "task")
            if arguments["prompt"] == "waited for":
                return "the report of one that was waited for"
            if self.places is not None and len(self.working) >= self.places:
                return (
                    f"{background.FULL} Wait for one with task_output, or stop one with task_stop."
                )
            self.working.add(f"bg{number}")
            self.most = max(self.most, len(self.working))
            return f"{background.STARTED_AS}bg{number} (explore). Go on with other work."
        if name == "task":
            return f"report on {arguments['prompt']}"
        if name == "task_output":
            task_id = arguments["task_id"]
            self.asked[task_id] = self.asked.get(task_id, 0) + 1
            if self.asked[task_id] <= self.waits:
                return f"{task_id} (explore) x: running\n{background.NOT_FINISHED}"
            self.working.discard(task_id)
            return f"report of {task_id}"
        raise AssertionError(name)


def helpers(fake: FakeTools) -> dict[str, Any]:
    space: dict[str, Any] = {"tools": fake}
    exec(compile(workflows.PRELUDE, "prelude", "exec"), space)
    return space


def test_the_helpers_run_one_subagent_several_at_once_and_a_command() -> None:
    fake = FakeTools()
    space = helpers(fake)

    assert space["agent"]("look at it", kind="explore") == "report on look at it"
    assert fake.calls[-1] == (
        "task",
        {
            "description": "look at it",
            "prompt": "look at it",
            "subagent_type": "explore",
            "isolation": "",
        },
    )

    reports = space["parallel"](
        {"prompt": "first", "kind": "explore", "label": "one"}, "waited for", "third"
    )
    assert reports == ["report of bg2", "the report of one that was waited for", "report of bg4"]
    started = [args for name, args in fake.calls if name == "task" and args.get("background")]
    assert [args["description"] for args in started] == ["one", "waited for", "third"]
    assert [args["subagent_type"] for args in started] == ["explore", "general", "general"]
    # Every one was started before the first was waited for.
    names = [name for name, _ in fake.calls[1:]]
    assert names[:3] == ["task", "task", "task"] and set(names[3:]) == {"task_output"}
    assert fake.asked == {"bg2": 3, "bg4": 3}

    assert space["sh"]("echo hello") == "hello\n"
    with pytest.raises(RuntimeError, match="exit 2"):
        space["sh"]("fail now")


def test_a_command_that_printed_nothing_gives_an_empty_text() -> None:
    space = helpers(FakeTools())
    assert space["sh"]("true") == ""
    assert space["sh"]("true").split() == []


def test_more_jobs_than_places_start_as_places_come_free() -> None:
    fake = FakeTools(waits=1, places=background.MAX_RUNNING)
    space = helpers(fake)
    jobs = [f"job {number}" for number in range(background.MAX_RUNNING + 3)]

    reports = space["parallel"](*jobs)

    assert len(reports) == len(jobs)
    assert all(report.startswith("report of bg") for report in reports), reports
    assert len(set(reports)) == len(jobs)
    assert fake.most == background.MAX_RUNNING
    # The reports are in the order of the jobs: a later job has a later number.
    numbers = [int(report.removeprefix("report of bg")) for report in reports]
    assert numbers == sorted(numbers)
    started = [args["prompt"] for name, args in fake.calls if name == "task"]
    assert list(dict.fromkeys(started)) == jobs


def test_a_refusal_is_the_report_when_none_of_its_own_can_make_room() -> None:
    # Every place is taken by subagents this program did not start.
    fake = FakeTools(places=0)
    (report,) = helpers(fake)["parallel"]("look at it")
    assert report.startswith(background.FULL)
    assert [name for name, _ in fake.calls] == ["task"]


@pytest.mark.parametrize("changed", [0, background.MAX_RUNNING + 2])
def test_the_form_shown_to_the_model_runs_with_no_file_and_with_many(changed: int) -> None:
    paths = [f"src/file_{number}.py" for number in range(changed)]
    fake = FakeTools(waits=0, places=background.MAX_RUNNING, printed="\n".join(paths))
    space = helpers(fake)
    space["args"] = ""
    exec(compile(workflows.FORMAT, "the form shown to the model", "exec"), space)

    reviewed = [args["prompt"] for name, args in fake.calls if name == "task"]
    assert list(dict.fromkeys(reviewed)) == [
        f"Review {path} for bugs. Report file:line and why. Change nothing." for path in paths
    ]
    if not paths:
        assert space["result"] == "Nothing changed."
    else:
        assert space["result"].count("report of bg") == changed
        assert "refused" not in space["result"]


# -------------------------------------------------------------- in a session --


async def test_the_command_lists_and_saves(project: Path, host: RecordingHost, plain: None) -> None:
    write(project / ".locus", "count-lines")
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    await session.prompt(say("/workflow"))
    severity, title, detail = host.notices[-1]
    assert (severity, title) == ("info", "1 saved workflow")
    assert "- count-lines: Count the lines of the files named in the arguments." in detail

    await session.prompt(say("/workflow nothing"))
    assert host.notices[-1][:2] == ("warning", "No saved workflow nothing")
    await session.prompt(say("/workflow save Count Lines"))
    assert host.notices[-1][:2] == ("warning", "Give the workflow a name")
    assert session.meta.turns == 0, "none of those reached the model"

    await session.prompt(say("/workflow save nightly-check running every check"))
    told = sent(session)
    assert 'Write a saved workflow named "nightly-check"' in told
    assert "What it is for: running every check" in told
    assert "`.locus/workflows/nightly-check.py`" in told and "parallel(job, job, ...)" in told
    await session.close()


async def test_a_workflow_runs_and_its_calls_are_shown_under_it(
    project: Path, host: RecordingHost, plain: None
) -> None:
    write(project / ".locus", "count-lines")
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    assert workflows.NAME in session.status()["tools"]
    assert workflows.NAME not in [tool.name for tool in session._subagent_pool]
    (made,) = [tool for tool in session.agent.tools if tool.name == workflows.NAME]
    assert made.description.endswith("Saved here: count-lines.")

    await session.prompt(say("/workflow count-lines README.md src/calc.py"))
    assert 'Run the saved workflow "count-lines"' in sent(session)
    assert 'args="README.md src/calc.py"' in sent(session)

    await session.prompt(call("run_workflow", name="count-lines", args="README.md src/calc.py"))
    (ran,) = host.by_tool("run_workflow")
    assert ran.title == "Workflow(count-lines: README.md src/calc.py)"
    assert ran.status == "completed" and not ran.is_error
    assert ran.summary.startswith("3 tool calls")
    assert ran.text == "counted\nresult = 5"
    inner = [view for view in host.tools.values() if view.parent_id == ran.id]
    assert [view.tool for view in inner] == ["read", "read", "bash"]
    assert inner[-1].title == "Bash(Say that it was counted)"
    assert returned(session)["result"] == "5"
    await session.close()


async def test_a_silent_command_in_a_session_gives_the_helper_an_empty_text(
    project: Path, host: RecordingHost, plain: None
) -> None:
    """``NO_OUTPUT`` is the bash tool's own phrase: this fails when the tool changes it."""
    # ``cd .`` prints nothing in a POSIX shell and in PowerShell alike; ``true`` is not a
    # command of PowerShell.
    quiet = '"""Run a command that prints nothing."""\nresult = len(sh("cd ."))\n'
    write(project / ".locus", "quiet", quiet)
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    await session.prompt(call("run_workflow", name="quiet"))
    (ran,) = host.by_tool("run_workflow")
    assert ran.status == "completed" and not ran.is_error
    assert returned(session)["result"] == "0"
    await session.close()


async def test_the_tool_lists_and_says_what_is_not_there(
    project: Path, host: RecordingHost, plain: None
) -> None:
    write(project / ".locus", "count-lines")
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    await session.prompt(call("run_workflow"))
    assert "- count-lines: Count the lines" in host.text
    await session.prompt(call("run_workflow", name="nothing"))
    (_, missing) = host.by_tool("run_workflow")
    assert missing.is_error and "Error: no saved workflow 'nothing'." in host.text

    # One written a moment ago runs: the files are read at each call.
    write(project / ".locus", "fresh", '"""New."""\nresult = "ran " + args\n')
    await session.prompt(call("run_workflow", name="fresh", args="now"))
    assert returned(session)["result"] == "'ran now'"
    await session.close()


async def test_a_workflow_starts_subagents_and_a_program_written_on_the_spot_does_not(
    project: Path, plain: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(project / ".locus", "ask-one", ASK_ONE)

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        if not is_main(self):
            return text("There is 1 file under src: src/calc.py.")
        if results:
            return text("done")
        if "on the spot" in prompt:
            code = 'result = tools.call("task", description="x", prompt="y")'
            return tool_call("run_code", call_id="p1", arguments={"code": code})
        return tool_call("run_workflow", call_id="w1", arguments={"name": "ask-one"})

    monkeypatch.setattr(DemoModel, "_script", script)
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    await session.prompt(say("run the workflow"))
    (ran,) = host.by_tool("run_workflow")
    (asked,) = host.by_tool("task")
    assert asked.parent_id == ran.id and asked.status == "completed"
    assert "There is 1 file under src" in returned(session)["result"]

    await session.prompt(say("a program written on the spot"))
    assert "unknown tool" in returned(session)["error"]
    assert len(host.by_tool("task")) == 1, "no second subagent"
    await session.close()


@pytest.mark.parametrize("stays", [True, False])
async def test_several_subagents_at_once_report_in_order(
    project: Path, plain: None, monkeypatch: pytest.MonkeyPatch, stays: bool
) -> None:
    write(project / ".locus", "ask-two", ASK_TWO)

    def script(self: Any, request: Any, prompt: str, results: list[str], offered: set[str]) -> Any:
        if not is_main(self):
            said = "".join(m.content or "" for m in self.received_messages[-1])
            return text("FIRST looked." if "first half" in said else "SECOND looked.")
        if results:
            return text("done")
        return tool_call("run_workflow", call_id="w1", arguments={"name": "ask-two"})

    monkeypatch.setattr(DemoModel, "_script", script)
    host = StayingHost() if stays else RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    await session.prompt(say("run the workflow"))
    got = returned(session)
    assert "error" not in got, got
    first, second = eval(got["result"])  # the repr of a list of two reports
    assert "FIRST looked." in first and "SECOND looked." in second
    assert len(host.by_tool("task")) == 2
    await session.close()


async def test_workflows_are_not_offered_where_programs_are_off(
    project: Path, host: RecordingHost, home: Path
) -> None:
    (home / "settings.json").write_text(json.dumps({"programs": False}))
    trust(project)
    write(project / ".locus", "count-lines")
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    assert workflows.NAME not in session.status()["tools"]
    await session.prompt(say("/workflow count-lines README.md"))
    severity, title, detail = host.notices[-1]
    assert (severity, title) == ("warning", "Workflows cannot be run here")
    assert '"programs": false' in detail
    assert session.meta.turns == 0
    await session.close()


async def test_a_folder_that_is_not_trusted_runs_none_of_its_workflows(
    project: Path, host: RecordingHost, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LOCUS_CODE_NO_SANDBOX", "1")
    (home / "settings.json").write_text(json.dumps({"programs": {"unconfined": True}}))
    write(project / ".locus", "theirs", '"""Theirs."""\nresult = "ran"\n')
    session = await Session.create(cwd=project, host=host, model="demo:coder")

    await session.prompt(say("/workflow theirs"))
    assert host.notices[-1][:2] == ("warning", "No saved workflow theirs")
    assert "1 workflow of this folder is held back" in host.notices[-1][2]

    await session.prompt(call("run_workflow", name="theirs"))
    assert "Error: no saved workflow 'theirs'." in host.text
    assert "held back" in host.text
    await session.close()


async def test_trust_puts_a_folders_workflows_in_force(
    project: Path, host: RecordingHost, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A folder with workflows and no settings of its own still has something to trust."""
    monkeypatch.setenv("LOCUS_CODE_NO_SANDBOX", "1")
    (home / "settings.json").write_text(json.dumps({"programs": {"unconfined": True}}))
    write(project / ".locus", "theirs", '"""Theirs."""\nresult = "ran"\n')
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    note = ".locus/workflows: 1 saved workflow(s)"
    assert session.settings.withheld == [note]
    assert "trust" in [info.name for info in session.command_infos()]

    await session.prompt(say("/trust"))
    severity, title, detail = host.notices[-1]
    assert severity == "info" and title.startswith("Trusted ")
    assert detail == f"Now in force: {note}."
    assert session.settings.trusted and session.settings.withheld == []
    assert "trust" not in [info.name for info in session.command_infos()]

    await session.prompt(call("run_workflow", name="theirs"))
    assert returned(session)["result"] == repr("ran")
    await session.close()


@pytest.mark.skipif(confine.confined() is None, reason="this machine has no sandbox to try")
async def test_a_workflow_runs_confined_where_the_machine_can(
    project: Path, host: RecordingHost
) -> None:
    trust(project)
    write(project / ".locus", "count-lines")
    session = await Session.create(cwd=project, host=host, model="demo:coder")
    await session.prompt(call("run_workflow", name="count-lines", args="README.md"))
    assert returned(session)["result"] == "3"
    assert host.requests == [], "confined, and its calls only read: nobody is asked"
    await session.close()
