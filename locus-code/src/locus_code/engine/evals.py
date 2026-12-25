# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Locus Code scored on a set of tasks: ``locus code eval``.

A suite is a ``locus.evaluation`` suite, and the grading is the SDK's. What
this module adds is the thing being graded: a whole Locus Code session, in a
folder of its own, with nobody attending.

For each case:

1. A new folder is made and the case's starting files are copied into it.
2. Its ``setup`` commands run there.
3. A session works on the case's prompt until the turn ends.
4. The case's ``check_files`` are copied in, over what is there, and its
   ``check`` commands run. The session never saw those files, so it could
   not have written the answer to fit them.
5. The folder and the session's records are removed, unless they are kept.

What the commands found is written under the session's answer, one line a
command, and the case expects the lines of the commands that passed. That is
how a check of the folder becomes a check the SDK's runner knows: the
session's tool calls, its answer, its tokens and its cost are graded by the
same ``EvalCase`` fields as any agent's.

A case names its folder work in ``metadata``:

``files``
    A folder beside the suite file, copied in before the session.
``setup``
    Commands run before the session, in the folder.
``check_files``
    A folder beside the suite file, copied in after the session.
``check``
    Commands run after the session. Each passes when it exits with 0.
``timeout``
    Seconds one such command may take (300 unless set).

A command finds two interpreters in its environment: ``LOCUS_PYTHON``, the
Python Locus Code itself runs on, which has the Locus SDK; and
``LOCUS_EVAL_PYTHON``, the Python of the virtual environment the session made
in the folder (``.venv``), or the first where it made none.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import shlex
import shutil
import signal
import stat
import sys
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from locus.core.state import ToolExecution
from locus.evaluation import (
    EvalCase,
    EvalGate,
    EvalReport,
    EvalRunner,
    GateResult,
    load_cases,
)

from locus_code.engine import models, onpath, winproc
from locus_code.engine.session import Session
from locus_code.engine.views import NullHost, ToolView, UsageView
from locus_code.engine.winpaths import on_windows

log = logging.getLogger(__name__)

#: The suites that come with Locus Code, by name.
BUILT_IN = Path(__file__).resolve().parent.parent / "suites"
#: The file a suite folder keeps its cases in, in the order looked for.
CASE_FILES = ("cases.json", "cases.jsonl", "cases.yaml", "cases.yml")

#: What heads the line of a command that passed, and of one that did not.
PASSED = "[check passed]"
FAILED = "[check failed]"
#: The same for a ``setup`` command, and for a session that ended in an error.
SETUP_FAILED = "[setup failed]"
RUN_FAILED = "[run failed]"

#: Seconds a ``setup`` or ``check`` command may take, unless the case says.
COMMAND_TIMEOUT = 300.0
#: How much of what a failed command printed is kept, from its end.
OUTPUT_KEPT = 1500
#: The mode a session runs in unless the caller names one: nobody attends, so
#: a mode that asks would refuse every command.
MODE = "auto"

#: How a call the gate refused reads in the SDK's evidence, by the label the
#: gate gave it.
_REFUSED = {
    "Needs approval": "held_for_approval",
    "Denied": "denied",
    "Refused": "denied",
    "Plan mode": "denied",
}

#: The ``metadata`` keys a case's folder work is read from.
_KEYS = ("files", "setup", "check_files", "check", "timeout")


class SuiteError(Exception):
    """A suite that cannot be run as written. The message is for the person."""


# -------------------------------------------------------------- the suite --


@dataclass(frozen=True)
class Plan:
    """The folder work of one case, read from its ``metadata``."""

    files: Path | None = None
    setup: tuple[str, ...] = ()
    check_files: Path | None = None
    check: tuple[str, ...] = ()
    timeout: float = COMMAND_TIMEOUT


@dataclass(frozen=True)
class Suite:
    """Cases as the runner takes them, and where their files are."""

    name: str
    #: The folder of the suite file: ``files`` and ``check_files`` are read from it.
    root: Path
    cases: tuple[EvalCase, ...]
    plans: Mapping[str, Plan] = field(default_factory=dict)

    def only(self, names: Sequence[str] = (), tags: Sequence[str] = ()) -> Suite:
        """The suite with the cases that are named, or that carry one of ``tags``."""
        if not names and not tags:
            return self
        known = {case.name for case in self.cases}
        unknown = [name for name in names if name not in known]
        if unknown:
            raise SuiteError(
                f"no case named {', '.join(unknown)} in {self.name}: it has "
                f"{', '.join(sorted(known))}"
            )
        kept = tuple(
            case
            for case in self.cases
            if case.name in names or any(tag in case.tags for tag in tags)
        )
        if not kept:
            raise SuiteError(f"no case of {self.name} has the tag {', '.join(tags)}")
        return Suite(self.name, self.root, kept, self.plans)


def built_in() -> list[str]:
    """The names of the suites that come with Locus Code."""
    if not BUILT_IN.is_dir():
        return []
    return sorted(
        entry.name
        for entry in BUILT_IN.iterdir()
        if entry.is_dir() and any((entry / name).is_file() for name in CASE_FILES)
    )


def _suite_file(spec: str) -> Path:
    """The file ``spec`` names: a path, a folder with a cases file, or a built-in suite."""
    path = Path(spec).expanduser()
    folders = [path] if path.is_dir() else []
    if path.is_file():
        return path.resolve()
    if not path.exists() and os.sep not in spec and (BUILT_IN / spec).is_dir():
        folders.append(BUILT_IN / spec)
    for folder in folders:
        for name in CASE_FILES:
            if (folder / name).is_file():
                return (folder / name).resolve()
        raise SuiteError(f"{folder} has no cases file ({', '.join(CASE_FILES)})")
    have = ", ".join(built_in()) or "none"
    raise SuiteError(f"no suite at {spec}. The suites that come with Locus Code: {have}")


def _commands(value: Any, key: str, case: str) -> tuple[str, ...]:
    if value is None:
        return ()
    listed = [value] if isinstance(value, str) else value
    if not isinstance(listed, list) or not all(isinstance(c, str) and c.strip() for c in listed):
        raise SuiteError(f"case {case}: {key} is a command, or a list of commands")
    return tuple(command.strip() for command in listed)


def _folder(value: Any, key: str, case: str, root: Path) -> Path | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise SuiteError(f"case {case}: {key} is the name of a folder beside the suite file")
    folder = (root / value).resolve()
    if root != folder and root not in folder.parents:
        raise SuiteError(f"case {case}: {key} is outside the suite's folder")
    if not folder.is_dir():
        raise SuiteError(f"case {case}: {key} names {value}, which is not a folder in {root}")
    return folder


def _plan(case: EvalCase, root: Path) -> Plan:
    said = case.metadata or {}
    timeout = said.get("timeout", COMMAND_TIMEOUT)
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
        raise SuiteError(f"case {case.name}: timeout is a number of seconds")
    return Plan(
        files=_folder(said.get("files"), "files", case.name, root),
        setup=_commands(said.get("setup"), "setup", case.name),
        check_files=_folder(said.get("check_files"), "check_files", case.name, root),
        check=_commands(said.get("check"), "check", case.name),
        timeout=float(timeout),
    )


def _expecting(case: EvalCase, plan: Plan) -> EvalCase:
    """``case`` with what its folder work must show: a line for each check that passed.

    No command of the case may be reported as failed either, and the session
    must not have ended in an error. A case with nothing else to expect is
    graded on that alone.
    """
    wanted = [*case.expected_output_contains, *(f"{PASSED} {c}" for c in plan.check)]
    unwanted = [*case.expected_output_not_contains, FAILED, SETUP_FAILED, RUN_FAILED]
    return case.model_copy(
        update={
            "expected_output_contains": list(dict.fromkeys(wanted)),
            "expected_output_not_contains": list(dict.fromkeys(unwanted)),
        }
    )


def load(spec: str) -> Suite:
    """The suite ``spec`` names: a cases file, a folder that holds one, or a built-in name."""
    path = _suite_file(spec)
    try:
        cases = load_cases(path)
    except SuiteError:
        raise
    except Exception as exc:
        raise SuiteError(f"{path} cannot be read as a suite: {exc}") from exc
    if not cases:
        raise SuiteError(f"{path} has no cases")
    root = path.parent
    names: set[str] = set()
    prompts: set[str] = set()
    plans: dict[str, Plan] = {}
    kept: list[EvalCase] = []
    for case in cases:
        if not case.prompt.strip():
            raise SuiteError(f"case {case.name}: it has no prompt")
        if case.name in names:
            raise SuiteError(f"two cases are named {case.name}")
        if case.prompt in prompts:
            # The runner hands a target the prompt alone: it is how a case is found again.
            raise SuiteError(f"case {case.name}: another case has the same prompt")
        names.add(case.name)
        prompts.add(case.prompt)
        plan = _plan(case, root)
        plans[case.prompt] = plan
        kept.append(_expecting(case, plan))
    name = path.parent.name if path.name in CASE_FILES else path.stem
    return Suite(name=name, root=root, cases=tuple(kept), plans=plans)


# ---------------------------------------------------------------- one run --


@dataclass(frozen=True)
class Checked:
    """A ``setup`` or ``check`` command that ran in the folder."""

    command: str
    passed: bool
    #: The end of what it printed, kept for a command that did not pass.
    output: str = ""
    seconds: float = 0.0


@dataclass(frozen=True)
class Metrics:
    """What the SDK's budget checks read off a run."""

    total_tokens: int = 0
    cost_usd: float | None = None


@dataclass
class Run:
    """One session on one case, in the shape ``EvalRunner`` grades."""

    #: The session's answer, with a line under it for each command of the case.
    message: str = ""
    #: The model calls of the turn.
    iterations: int = 0
    tool_executions: list[ToolExecution] = field(default_factory=list)
    metrics: Metrics = field(default_factory=Metrics)
    duration_ms: float = 0.0
    # What the SDK does not read, for the person who runs the suite.
    case: str = ""
    checks: list[Checked] = field(default_factory=list)
    error: str | None = None
    #: Where the folder is, when it was kept.
    kept: Path | None = None
    #: Where the session's records are. A session that is stopped at the case's
    #: time limit never returns, so this is written as soon as it exists.
    records: Path | None = None


class _Recorder(NullHost):
    """The host of a session nobody attends: it keeps the tool calls and counts model calls."""

    can_ask = False
    can_approve = False

    def __init__(self) -> None:
        self.views: dict[str, ToolView] = {}
        self.calls = 0
        self._tokens = 0

    async def tool(self, view: ToolView, *, started: bool) -> None:
        self.views[view.id] = view

    async def usage(self, usage: UsageView) -> None:
        total = usage.tokens.total
        if total > self._tokens:
            self.calls += 1
        self._tokens = total


def executed(views: Sequence[ToolView]) -> list[ToolExecution]:
    """The session's tool calls as the SDK's evidence: what ran, what failed, what was refused."""
    found: list[ToolExecution] = []
    for view in views:
        said = view.text if view.text is not None else (view.summary or "")
        result: str | None = said
        error: str | None = None
        refusal = _REFUSED.get(view.summary or "") if view.status == "failed" else None
        if refusal is not None:
            # The SDK's own shape for a call a gate refused.
            result = f'{{"status": "{refusal}"}}'
        elif view.status == "failed" or view.is_error:
            result, error = None, said or "failed"
        found.append(
            ToolExecution(
                tool_name=view.tool,
                tool_call_id=view.id,
                arguments=dict(view.raw_input),
                result=result,
                error=error,
                duration_ms=float(view.duration_ms or 0.0),
            )
        )
    return found


def _python_for(folder: Path) -> str:
    """The Python a check runs on: the folder's own virtual environment when it has one."""
    for relative in (".venv/bin/python", ".venv/Scripts/python.exe"):
        own = folder / relative
        if own.is_file():
            return str(own)
    return sys.executable


def discard(folder: Path) -> None:
    """Remove ``folder`` and all in it. What cannot be removed is left, and nothing is said.

    git keeps what it stores in files that may not be written, and Windows
    does not delete such a file until it may be: the folder of a case stayed
    behind there.
    """

    def writable(remove: Callable[..., Any], path: str, _: object) -> None:
        with contextlib.suppress(OSError):
            os.chmod(path, stat.S_IWRITE)
            remove(path)

    if sys.version_info >= (3, 12):
        shutil.rmtree(folder, onexc=writable)
    else:
        shutil.rmtree(folder, onerror=writable)


async def _in_sh(
    command: str, folder: Path, env: dict[str, str], timeout: float
) -> tuple[bytes, int | None, bool]:
    """Run ``command`` in the system's shell.

    Returns what it printed, its exit status, and whether it ran out of time.
    """
    process = await asyncio.create_subprocess_shell(
        command,
        cwd=folder,
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        start_new_session=True,
    )
    try:
        raw, _ = await asyncio.wait_for(process.communicate(), timeout)
    except (TimeoutError, asyncio.CancelledError) as exc:
        # The command and what it started: they share a process group.
        if sys.platform != "win32":
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(process.pid, signal.SIGKILL)
        with contextlib.suppress(Exception):
            await process.wait()
        if isinstance(exc, asyncio.CancelledError):
            raise
        return b"", process.returncode, True
    return raw, process.returncode, False


async def _in_git_bash(
    command: str, folder: Path, env: dict[str, str], timeout: float
) -> tuple[bytes, int | None, bool]:
    """The same on Windows, in the shell the agent's own commands run in.

    A suite's commands are written for a POSIX shell (``test -f made.txt``),
    and ``cmd.exe`` reads such a line as something else. What ran out of time
    is ended through its job, with everything it started.
    """
    try:
        proc, job = winproc.start(command, cwd=folder, env=env, stdin=False)
    except winproc.CommandNotStarted as exc:
        return str(exc).encode("utf-8"), None, False

    def collect() -> bytes:
        printed, _ = proc.communicate()
        return printed or b""

    reading = asyncio.ensure_future(asyncio.to_thread(collect))
    try:
        finished, _ = await asyncio.wait({reading}, timeout=timeout)
    except asyncio.CancelledError:
        winproc.kill_tree(proc.pid, job)
        raise
    late = not finished
    if late:
        winproc.kill_tree(proc.pid, job)
    raw = b""
    with contextlib.suppress(Exception):
        raw = await reading
    if job is not None:
        winproc.ended(job)
    return (b"" if late else raw), proc.returncode, late


async def _shell(command: str, folder: Path, timeout: float) -> Checked:
    """Run ``command`` in ``folder``. It passes when it exits with 0 in time."""
    env = {
        **os.environ,
        "LOCUS_PYTHON": sys.executable,
        "LOCUS_EVAL_PYTHON": _python_for(folder),
    }
    started = time.perf_counter()
    run = _in_git_bash if on_windows() else _in_sh
    raw, code, late = await run(command, folder, env, timeout)
    note = f"still running after {timeout:g} seconds" if late else ""
    printed = raw.decode("utf-8", "replace").strip()
    passed = not note and code == 0
    if not passed and not note:
        note = f"exit {code}" if code is not None else "not started"
    kept = "" if passed else "\n".join(part for part in (printed[-OUTPUT_KEPT:], note) if part)
    return Checked(command, passed, kept, time.perf_counter() - started)


def _line(head: str, done: Checked) -> str:
    """How a command reads under the answer: its outcome, and what it printed when it failed."""
    lines = [f"{head} {done.command}"]
    lines += [f"    {part}" for part in done.output.splitlines()]
    return "\n".join(lines)


async def _start_folder(folder: Path, files: Path | None) -> None:
    """Put the starting files in, as a git repository where git is at hand."""
    if files is not None:
        shutil.copytree(files, folder, dirs_exist_ok=True, symlinks=True)
    # The files a case starts from are now in the folder: git is the one
    # installed outside it, started by its full path.
    found = onpath.find("git", outside=[folder])
    if found is None:
        return
    git = shlex.quote(Path(found).as_posix() if on_windows() else found)
    identity = "-c user.name=eval -c user.email=eval@example.invalid -c commit.gpgsign=false"
    commands = [f"{git} init -q"]
    if files is not None:
        commands.append(f"{git} add -A && {git} {identity} commit -q -m start")
    for command in commands:
        done = await _shell(command, folder, COMMAND_TIMEOUT)
        if not done.passed:
            log.debug("the folder is not a git repository: %s", done.output)
            return


def _forget(session_dir: Path | None) -> None:
    """Remove a session's records, and its project's folder when nothing else is in it."""
    if session_dir is None:
        return
    shutil.rmtree(session_dir, ignore_errors=True)
    with contextlib.suppress(OSError):
        session_dir.parent.rmdir()  # only when empty


Told = Callable[[str, Run | None], None]


class SessionTarget:
    """A Locus Code session as the thing an ``EvalRunner`` runs.

    The runner hands over a prompt and reads the answer, the tool calls and
    the metrics off what comes back. Here the prompt is worked on by a whole
    session in a folder made for it, and the answer carries what the case's
    commands found in that folder afterwards.
    """

    def __init__(
        self,
        suite: Suite,
        *,
        model: str | None = None,
        mode: str | None = None,
        effort: str | None = None,
        keep: bool = False,
        told: Told | None = None,
    ) -> None:
        self.suite = suite
        self.model = model
        self.mode = mode or MODE
        self.effort = effort
        self.keep = keep
        self._told = told
        self._names = {case.prompt: case.name for case in suite.cases}
        #: Every run made, in the order they ended: for the totals.
        self.runs: list[Run] = []

    def _tell(self, case: str, run: Run | None) -> None:
        if self._told is not None:
            with contextlib.suppress(Exception):
                self._told(case, run)

    async def arun(self, prompt: str, **_: Any) -> Run:
        """One session on the case that has ``prompt``, and the checks of its folder."""
        name = self._names.get(prompt, "")
        plan = self.suite.plans.get(prompt, Plan())
        run = Run(case=name)
        self._tell(name, None)
        started = time.perf_counter()
        folder = Path(tempfile.mkdtemp(prefix="locus-code-eval-")).resolve()
        try:
            await _start_folder(folder, plan.files)
            lines: list[str] = []
            ready = True
            for command in plan.setup:
                done = await _shell(command, folder, plan.timeout)
                run.checks.append(done)
                if not done.passed:
                    lines.append(_line(SETUP_FAILED, done))
                    ready = False
                    break
            answer = ""
            if ready:
                answer = await self._session(prompt, folder, run)
                if run.error:
                    lines.append(f"{RUN_FAILED} {run.error}")
                if plan.check_files is not None:
                    shutil.copytree(plan.check_files, folder, dirs_exist_ok=True, symlinks=True)
                for command in plan.check:
                    done = await _shell(command, folder, plan.timeout)
                    run.checks.append(done)
                    lines.append(_line(PASSED if done.passed else FAILED, done))
            run.message = "\n\n".join(part for part in (answer.strip(), "\n".join(lines)) if part)
        finally:
            run.duration_ms = (time.perf_counter() - started) * 1000
            if self.keep:
                run.kept = folder
            else:
                _forget(run.records)
                run.records = None
                discard(folder)
            self.runs.append(run)
            self._tell(name, run)
        return run

    def run_sync(self, prompt: str, **_: Any) -> Run:
        return asyncio.run(self.arun(prompt))

    async def _session(self, prompt: str, folder: Path, run: Run) -> str:
        """Let a session work on ``prompt`` in ``folder``; fill ``run`` with what it did."""
        host = _Recorder()
        try:
            session = await Session.create(
                cwd=folder, host=host, model=self.model, mode=self.mode, effort=self.effort
            )
        except models.ModelError as exc:
            run.error = str(exc)
            return ""
        run.records = session.store.dir
        answer = ""
        try:
            result = await session.prompt([{"type": "text", "text": prompt}])
            answer = result.text
            run.metrics = Metrics(total_tokens=result.tokens.total, cost_usd=session.spent)
            if result.error:
                run.error = result.error
            elif result.stop_reason != "end_turn":
                run.error = f"the turn ended with {result.stop_reason}"
        except asyncio.CancelledError:
            session.cancel()
            raise
        except Exception as exc:
            log.debug("the session failed", exc_info=True)
            run.error = f"{type(exc).__name__}: {exc}"
        finally:
            run.iterations = host.calls
            run.tool_executions = executed(list(host.views.values()))
            if run.metrics.cost_usd is None:
                run.metrics = Metrics(run.metrics.total_tokens, session.spent)
            with contextlib.suppress(Exception):
                await session.close()
        return answer


# --------------------------------------------------------------- the suite --


@dataclass
class Outcome:
    """A suite that was run: the SDK's report, the gate's answer and the runs behind them."""

    suite: Suite
    report: EvalReport
    gate: GateResult
    runs: list[Run]

    @property
    def cost_usd(self) -> float | None:
        """What the sessions cost together, where a price is known for the model."""
        known = [run.metrics.cost_usd for run in self.runs if run.metrics.cost_usd is not None]
        return sum(known) if known else None


async def run(
    suite: Suite,
    *,
    model: str | None = None,
    mode: str | None = None,
    effort: str | None = None,
    repeats: int = 1,
    jobs: int = 1,
    keep: bool = False,
    gate: EvalGate | None = None,
    baseline: EvalReport | None = None,
    told: Told | None = None,
) -> Outcome:
    """Run every case of ``suite`` and grade it with the SDK's runner.

    ``gate`` is the rule the report has to clear, every case passing unless
    one is given; ``baseline`` is an earlier report of the same suite that a
    gate with ``no_regressions`` compares with.
    """
    models.ensure_demo_provider()
    target = SessionTarget(suite, model=model, mode=mode, effort=effort, keep=keep, told=told)
    runner = EvalRunner(target, concurrency=max(1, jobs), repeats=max(1, repeats))
    report = await runner.arun(list(suite.cases))
    rule = gate if gate is not None else EvalGate(min_pass_rate=1.0)
    return Outcome(suite, report, rule.check(report, baseline=baseline), target.runs)


def read_report(path: Path) -> EvalReport:
    """A report saved by an earlier run, to compare with."""
    try:
        return EvalReport.load(path)
    except OSError as exc:
        raise SuiteError(f"{path} cannot be read: {exc.strerror or exc}") from exc
    except ValueError as exc:
        raise SuiteError(f"{path} is not a saved report") from exc


__all__ = [
    "BUILT_IN",
    "FAILED",
    "PASSED",
    "RUN_FAILED",
    "SETUP_FAILED",
    "Checked",
    "Metrics",
    "Outcome",
    "Plan",
    "Run",
    "SessionTarget",
    "Suite",
    "SuiteError",
    "built_in",
    "executed",
    "load",
    "read_report",
    "run",
]
