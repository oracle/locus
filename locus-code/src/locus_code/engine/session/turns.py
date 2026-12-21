# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A turn: one prompt in, the agent's work, and how it ends."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
from pathlib import Path
from typing import TYPE_CHECKING, Any

from locus_code.engine import (
    background,
    models,
    pictures,
    typed,
)
from locus_code.engine import commands as commands_mod
from locus_code.engine import goal as goal_mod
from locus_code.engine import keeper as keeper_mod
from locus_code.engine import prompt as prompt_mod
from locus_code.engine import settings as settings_mod
from locus_code.engine import tools as tools_mod
from locus_code.engine import wake as wake_mod
from locus_code.engine.session.common import (
    _PERSON_ONLY,
    REPEATS_BEFORE_STOP,
    _error_text,
    _relative,
    _title,
    _Turn,
    _view_dict,
    log,
)
from locus_code.engine.store import now_iso
from locus_code.engine.views import (
    Question,
    TurnResult,
)

if TYPE_CHECKING:
    from locus_code.engine.session.core import Session

#: How long a turn gets to end by itself after "stop" before it is cut off.
STOP_GRACE_SECONDS = 2.0


ATTACH_MAX_CHARS = 60_000


#: How many questions may wait for the person at once without the agent waiting.
QUESTIONS_WAITING = 3


_TOO_MANY_PICTURES = f"a message carries at most {pictures.MAX_PER_MESSAGE} pictures"


#: A rough size of a token, and the share of the context window one message
#: may take. A message beyond it is refused, not sent.
CHARS_PER_TOKEN = 4


MAX_PROMPT_SHARE = 0.75


def stop_turn(self: Session) -> None:
    """End the running turn after the current step (the person said no)."""
    if self._turn is not None:
        self.agent.cancel(thread_id=self.id)


def cancel(self: Session) -> None:
    """Stop the running turn now (the person pressed Esc)."""
    if self._turn is None:
        if self._shells_running:
            self.backend.interrupt()  # their own `!` command
        return
    self._stopped.set()
    self.gate.halted = True
    self.agent.cancel(thread_id=self.id)
    for place in self._isolated:
        # A subagent the agent waits for stops with the turn; one that
        # works behind it goes on.
        if not place.background:
            place.backend.interrupt()
    if self.backend.interrupt():
        # A command was killed under these calls: they did not fail, they
        # were stopped, and the row should say so.
        self._turn.interrupted |= self._turn.running
    task = self._turn_task
    if task is None or task.done():
        return
    # Nothing running a tool means the wait is on the model: cut it now.
    # Otherwise give the killed command a moment to return its output.
    grace = STOP_GRACE_SECONDS if self._turn.running else 0.05
    loop = asyncio.get_running_loop()
    loop.call_later(grace, lambda: None if task.done() else task.cancel())


def typed_waiting(self: Session, count: int) -> None:
    """The host holds ``count`` messages the person typed while the agent works."""
    self._typed.waiting = max(0, count) if self._turn is not None else 0


async def _take_typed(self: Session) -> list[str]:
    """Take what the person typed from the host: the agent reads it now."""
    if self._turn is None or self._stopped.is_set():
        return []  # the turn is ending: the host sends them as the next one
    try:
        messages = await self._raw_host.typed()
    except Exception:
        log.debug("typed messages not taken", exc_info=True)
        return []
    kept = [m.strip()[: typed.MAX_CHARS] for m in messages if isinstance(m, str) and m.strip()]
    for message in kept:
        # In the transcript where the agent read it, not at the end of the turn.
        self.store.append("user", text=message, typed=True)
        self._heard(message)
    return kept


def ask_later(self: Session, call_id: str, questions: list[Question]) -> str:
    """Put ``questions`` to the person and let the agent go on. What it is told."""
    if len(self._asked) >= QUESTIONS_WAITING:
        return prompt_mod.TOO_MANY_ASKED.format(open=len(self._asked), names=", ".join(self._asked))
    self._questions += 1
    name = f"q{self._questions}"
    self._asked[name] = asyncio.get_running_loop().create_task(
        self._await_answer(name, call_id, questions)
    )
    return prompt_mod.ASKED_LATER.format(name=name)


async def _await_answer(self: Session, name: str, call_id: str, questions: list[Question]) -> None:
    """Wait for the person to deal with question ``name``, and pass on what they said."""
    try:
        # Asked of the host itself: the question outlives the step, and the
        # turn, it was asked in.
        answers = await self._raw_host.ask(call_id, questions)
    except asyncio.CancelledError:
        raise
    except Exception:
        log.debug("a question was not answered", exc_info=True)
        answers = None
    finally:
        self._asked.pop(name, None)
    lines = tools_mod.answer_lines(questions, answers) if answers is not None else None
    note = prompt_mod.answered_note(name, lines)
    self.store.append(
        "notice",
        severity="info",
        title=f"Question {name} {'answered' if lines is not None else 'dismissed'}",
        text=lines or "",
    )
    if self._turn is not None:
        # The agent is working: its next tool result carries the answer.
        self._answers.put(note)
        return
    self._next_notes.append(note)
    if lines is None or self._busy or not self.can_wake:
        return  # the next message carries it
    if self.settings.wake.get("background") is False:
        return
    await self.waker.background("Going on: you answered a question", prompt_mod.ANSWER_WAKE, name)


async def prompt(self: Session, blocks: list[dict[str, Any]]) -> TurnResult:
    """Run one turn: the person's message in, the agent's work out."""
    # Decided before anything is awaited: reading an attached file gives a
    # second prompt the chance to slip in.
    if self._busy or self._turn is not None:
        raise RuntimeError("a turn is already running in this session")
    self._busy = True
    try:
        held = await self._unmanaged()
        return held or await self._prompt(blocks)
    finally:
        self._busy = False


async def _unmanaged(self: Session) -> TurnResult | None:
    """The turn that is not run: the administrator's file broke since the session began."""
    why = settings_mod.unmanaged(self.settings)
    if why is None:
        return None
    await self.host.notice("error", "The administrator's settings cannot be used", why)
    return TurnResult(stop_reason="end_turn", error=why)


async def wake(self: Session, wake_id: str) -> TurnResult:
    """Run the turn the client was asked to start: a schedule's round, or background news."""
    if self._busy or self._turn is not None:
        # Another turn got in first: this one is offered again when it ends.
        self.waker.defer(wake_id)
        return TurnResult(stop_reason="end_turn")
    woke = self.waker.take(wake_id)
    if woke is None:
        return TurnResult(stop_reason="end_turn")  # ended or taken back meanwhile
    self._busy = True
    try:
        held = await self._unmanaged()
        if held is not None:
            return held
        return await self._prompt([{"type": "text", "text": woke.prompt}], woke=woke)
    finally:
        self._busy = False
        if self.waker.running is woke:  # the turn ended before it began
            await self.waker.finished(woke, stopped=False, failed=False)


async def _own_command(self: Session, name: str, arguments: str, text: str) -> TurnResult | None:
    """Runs a command the session answers itself. None when ``name`` is not one of them."""
    if name == "loop":
        return await self._loop_turn(arguments, text)
    if name == "goal" and goal_mod.enabled(self.settings):
        return await self._goal_turn(arguments, text)
    if name == "compact":
        self.store.append("user", text=text)
        return await self._compact_turn(arguments)
    if name == "trust":
        return await self._trust_turn()
    if name == "rename":
        return await self._rename_turn(arguments)
    if name == "fork":
        return await self._fork_turn(arguments)
    # /memory tidy is work for the agent; the rest of /memory is not.
    tidy = name == "memory" and self.memory is not None and arguments.split()[:1] == ["tidy"]
    if name == "memory" and not tidy:
        return await self._memory_turn(arguments.partition(" ")[0])
    if name == "artifacts":
        return await self._artifacts_turn()
    if name == "effort":
        return await self._effort_turn(arguments)
    if name == "sandbox":
        return await self._sandbox_turn(arguments)
    if name == "export":
        return await self._export_turn(arguments)
    if name == "tasks":
        return await self._tasks_turn(arguments)
    if name == "worktree":
        return await self._worktree_turn(arguments)
    if name == "rewind":
        return await self._rewind_turn(arguments)
    if name == "login":
        return await self._login_turn(arguments)
    if name == "logout":
        return await self._logout_turn(arguments)
    return None


async def _command_prompt(self: Session, name: str, arguments: str) -> str | TurnResult:
    """What a command sends the agent: its text, or the result of a turn it ended itself."""
    tidy = name == "memory" and self.memory is not None and arguments.split()[:1] == ["tidy"]
    staged: str | None = None
    if name in ("team", "workflow"):
        # Answered here (a list, a mistake) or made into work for the agent.
        staged = await (
            self._team_prompt(arguments) if name == "team" else self._workflow_prompt(arguments)
        )
        if staged is None:
            return TurnResult(stop_reason="end_turn")
    command = keeper_mod.TIDY_COMMAND if tidy else self.commands.get(name)
    if staged is not None:
        return staged
    elif command is None:
        await self.host.notice(
            "warning",
            f"Unknown command /{name}",
            "Type / to see the commands.",
        )
        return TurnResult(stop_reason="end_turn")
    else:
        return command.expand(arguments.partition("tidy")[2] if tidy else arguments)


async def _compose(
    self: Session,
    sent: str,
    attachments: list[str],
    about_pictures: list[str],
    woke: wake_mod.Wake | None,
    announce: tuple[str, str] | None,
) -> str | TurnResult:
    """The prompt as the model gets it, with the notes that go with this turn.

    A message too long for the model is refused here, and its notes kept for
    the next turn.
    """
    notes = list(self._next_notes)
    self._next_notes.clear()
    notes.extend(self._background_notes())
    kept = len(notes)
    notes.extend(about_pictures)
    if woke is not None and woke.entry is not None:
        notes.append(prompt_mod.woke_note(woke.entry))
    if self.meta.mode == "plan":
        notes.append(prompt_mod.PLAN_MODE_NOTE)
    if self.goal is not None and announce is None:
        # A turn that does not set the goal still ends with its check.
        notes.append(goal_mod.NOTE.format(goal=self.goal.text))
    full = prompt_mod.turn_prompt(sent, attachments=attachments, notes=notes)
    too_long = self._too_long(full)
    if too_long:
        # Once in the conversation it could never be sent, and nothing
        # after it could either: compaction keeps the newest message whole.
        self._next_notes[:0] = notes[:kept]
        await self.host.notice("error", "The message is too long", too_long)
        return TurnResult(stop_reason="max_tokens", error=too_long)
    return full


async def _run_agent(self: Session, turn: _Turn, full: str) -> None:
    """Runs the agent on the prompt until its work ends, is stopped, or fails."""
    try:
        sending: str | None = full
        while sending is not None:
            async for event in self.agent.run(sending, thread_id=self.id, stream_tokens=True):
                await self._on_event(event, turn)
            if self._moved:
                await self._resettle()
            late = self._answers.take()
            if late and turn.stop == "end_turn" and not self._stopped.is_set():
                # An answer came after the agent's last tool call: it goes
                # on with it in the same turn.
                await self._flush_text(turn)
                sending = prompt_mod.LATE_ANSWER.format(messages=background.listed(late))
                continue
            self._next_notes.extend(late)
            # With a goal set, the end of the agent's work is checked against it.
            sending = await self._goal_next(turn)
    except asyncio.CancelledError:
        if not self._stopped.is_set():
            raise
        # The turn was cut off by cancel(): that is an ending, not a failure.
        task = asyncio.current_task()
        if task is not None:
            while task.uncancel():
                pass
        turn.stop = "cancelled"
    except Exception as exc:
        # The host is told through a notice and the turn's result; the
        # log keeps the traceback for whoever asks for it.
        log.info("turn failed: %s", exc)
        log.debug("turn failure", exc_info=True)
        turn.error = _error_text(exc)
        hint = (
            self._unsaved_hint(exc)
            or await self._effort_refused(turn.error)
            or models.sign_in_hint(self.meta.model, turn.error, self.settings)
        )
        if hint:
            turn.error = f"{hint} ({turn.error})"
    finally:
        self._turn = None
        self._turn_task = None
        self._live.stop_all()
        # What nobody read stays with the host, which sends it as the next turn.
        self._typed.waiting = 0


async def _close_turn(self: Session, turn: _Turn, woke: wake_mod.Wake | None) -> None:
    """What follows the agent's work: the record of the turn, what is said of how it ended,
    and what the session starts by itself next."""
    cut_short = turn.streamed
    await self._flush_text(turn)
    if self._stopped.is_set() or (self.gate.halted and turn.stop == "cancelled"):
        turn.stop = "cancelled"
    if self._stopped.is_set():
        # The model's record of the turn ends where it was cut: say so, with
        # the reply it never finished, or the next turn starts from a gap.
        self._next_notes.append(prompt_mod.interrupted_note(cut_short))
    await self._settle(turn)
    if self._moved:
        # The turn ended in another folder than it began in, and not at the
        # end of the agent's work (it was stopped, or it failed).
        await self._resettle()
    await _say_ending(self, turn)
    stopped = turn.stop == "cancelled"
    if woke is not None:
        await self.waker.finished(woke, stopped=stopped, failed=turn.error is not None)
    self._watch_background()
    await self.waker.release()
    with contextlib.suppress(Exception):
        await self._skills_again()
    if not stopped:
        await self._wake_for_background()
        if turn.error is None:
            self._keep_later()


async def _say_ending(self: Session, turn: _Turn) -> None:
    """Tells the person when a turn went in circles or failed, and keeps it on the record."""
    if turn.looped:
        detail = (
            f"Its last {REPEATS_BEFORE_STOP} tool calls repeated earlier ones and returned "
            "the same results, so the turn was stopped. Say what to do next."
        )
        await self.host.notice("warning", "The model was going in circles", detail)
        self.store.append(
            "notice", severity="warning", title="The model was going in circles", text=detail
        )
        self._next_notes.append(prompt_mod.LOOPED_NOTE)
    if turn.error is not None:
        await self.host.notice("error", "The turn failed", turn.error)
        self.store.append("notice", severity="error", title="The turn failed", text=turn.error)


async def _prompt(
    self: Session,
    blocks: list[dict[str, Any]],
    *,
    woke: wake_mod.Wake | None = None,
    typed: str | None = None,
    announce: tuple[str, str] | None = None,
) -> TurnResult:
    """One turn. ``woke`` is the wake it answers, when nobody typed it; ``typed`` is
    what the person did type to set it off, when that is not the prompt itself;
    ``announce`` is a notice (title, detail) for the start of the turn."""
    text, attachments, about_pictures = await self._ingest(blocks)
    if not attachments and not pictures.without_labels(text).strip():
        # Nothing was said, or nothing but pictures that could not be sent.
        return TurnResult(stop_reason="end_turn")

    invoked = commands_mod.split_command(text)
    sent = text
    if invoked is not None and woke is not None and invoked[0] in _PERSON_ONLY:
        return await self._not_scheduled(woke, invoked[0])
    if invoked is not None:
        name, arguments = invoked
        answered = await _own_command(self, name, arguments, text)
        if answered is not None:
            return answered
        expanded = await _command_prompt(self, name, arguments)
        if isinstance(expanded, TurnResult):
            return expanded
        sent = expanded

    full = await _compose(self, sent, attachments, about_pictures, woke, announce)
    if isinstance(full, TurnResult):
        return full

    self.backend.resume()
    for place in self._isolated:
        place.backend.resume()
    turn = _Turn(number=self.meta.turns + 1)
    self._turn = turn
    self._turn_task = asyncio.current_task()
    self._stopped.clear()
    self.gate.start_turn()
    await self._record_start(turn, text, woke, typed)
    if announce is not None:
        await self._tell("info", *announce)
    await _run_agent(self, turn, full)
    await _close_turn(self, turn, woke)
    return TurnResult(
        stop_reason=turn.stop,  # type: ignore[arg-type]
        tokens=turn.tokens,
        error=turn.error,
        text=turn.last_text,
        output=turn.output,
        has_output=turn.has_output,
        goal_met=turn.goal.met if turn.goal is not None else None,
        goal_reason=turn.goal.reason if turn.goal is not None else "",
    )


def _too_long(self: Session, full: str) -> str | None:
    """Why ``full`` cannot be sent to the model, when it is too long for it."""
    if self._model_info is None:
        return None
    window = models.working_window(self._model_info)
    estimate = pictures.tokens(full, CHARS_PER_TOKEN)
    if estimate <= window * MAX_PROMPT_SHARE:
        return None
    return (
        f"It is about {estimate:,} tokens and {self.meta.model} holds {window:,}. "
        "Send a smaller part, or put the content in a file and ask about that file."
    )


async def _record_start(
    self: Session, turn: _Turn, text: str, woke: wake_mod.Wake | None, typed: str | None
) -> None:
    """Write the start of a turn to the record, and show what the person did not type."""
    if woke is None or woke.first:
        # The person typed it: their client has shown it already.
        said = typed if typed is not None else text
        self.store.append("user", text=said, turn=turn.number)
        self._heard(said)
        label = said
        if woke is not None:
            await self._tell("info", f"{woke.title} started", woke.detail)
    else:
        shown = "" if woke.background else text
        await self.host.notice("info", woke.title, woke.detail)
        if shown:
            await self.host.user_text(shown, f"w{turn.number}")
        self.store.append("user", text=shown, turn=turn.number, woke=woke.title)
        label = shown or woke.title
    if not self.meta.title:
        self.meta.title = _title(label)
    await self._mark_turn(turn.number, label)


def _keep_schedules(self: Session, items: list[dict[str, Any]]) -> None:
    """Keep what is scheduled with the session, so a resumed session takes it up."""
    path = self._schedules_path
    try:
        if not items:
            path.unlink(missing_ok=True)
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(items, indent=2) + "\n", encoding="utf-8")
        tmp.replace(path)
    except OSError:
        log.debug("the schedules were not saved", exc_info=True)


def _saved_schedules(self: Session) -> list[Any]:
    try:
        items = json.loads(self._schedules_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return []
    return items if isinstance(items, list) else []


def _heard(self: Session, said: str) -> None:
    """The person typed ``said``: the check on automatic mode reads it with each call."""
    if self.reviewer is not None:
        self.reviewer.hear(said)


async def _tell(self: Session, severity: str, title: str, detail: str = "") -> None:
    """Say something to the person, and keep it in the record."""
    await self.host.notice(severity, title, detail)  # type: ignore[arg-type]
    self.store.append("notice", severity=severity, title=title, text=detail)


async def _settle(self: Session, turn: _Turn) -> None:
    """Close what the turn left open and save where the session stands."""
    for view in turn.views.values():
        if view.status in ("pending", "in_progress"):
            view.status = "failed"
            view.live = False
            view.summary = "Interrupted" if turn.stop == "cancelled" else "Did not finish"
            await self.host.tool(view, started=False)
            self.store.append("tool", view=_view_dict(view))
    self.meta.turns += 1
    self.meta.updated_at = now_iso()
    self.meta.tokens = self.tokens.as_dict()
    self.meta.cost_usd = self.cost_usd
    self.meta.context_used = self.context_used
    self.store.save_meta(self.meta)
    await self._tell_unsaved()
    await self.host.usage(self.usage())
    await self.host.info(self.meta.title, self.meta.updated_at)


def _unsaved_hint(self: Session, exc: BaseException) -> str:
    """What a failure to write the session's own folder means for the person."""
    name = getattr(exc, "filename", None)
    if not isinstance(exc, OSError) or not isinstance(name, (str, os.PathLike)):
        return ""
    try:
        Path(name).resolve().relative_to(self.store.dir.resolve())
    except (ValueError, OSError):
        return ""
    return (
        "The conversation could not be saved, so the model will not remember this turn. "
        f"Check the session's folder: {self.store.dir}"
    )


async def _tell_unsaved(self: Session) -> None:
    """Say, once, that the session's record could not be written."""
    if self.store.problem and not self._unsaved_told:
        self._unsaved_told = True
        await self.host.notice(
            "warning",
            "This session is not being saved",
            f"{self.store.problem}. The conversation goes on, but it may not be there to resume.",
        )


async def _ingest(self: Session, blocks: list[dict[str, Any]]) -> tuple[str, list[str], list[str]]:
    """What a message holds: the person's text, what is attached, and notes on pictures.

    A mentioned file is read through the gate. A picture, pasted or
    mentioned, is attached for a model that can see it; for one that
    cannot, the person is told and so is the model. A picture that cannot
    be sent keeps its number, so the labels in the text still name the
    right ones.
    """
    texts: list[str] = []
    attachments: list[str] = []
    notes: list[str] = []
    refused: list[str] = []
    pasted = 0  # image blocks so far: the number in each one's label
    carried = 0  # pictures the message will take to the model
    unseen = 0  # pictures the model cannot be shown
    for block in blocks:
        kind = block.get("type")
        if kind == "text":
            texts.append(str(block.get("text", "")))
        elif kind == "file":
            path = str(block.get("path", ""))
            if not path:
                continue
            shown = _relative(path, self.cwd)
            texts.append(f"@{shown}")
            body = await self._read_attachment(shown)
            held = pictures.count(body)
            if held and carried + held > pictures.MAX_PER_MESSAGE:
                refused.append(f"{shown}: {_TOO_MANY_PICTURES}")
                body = pictures.shown(body)
                held = 0
            carried += held
            if pictures.is_picture_file(shown) and not self.sees_pictures:
                unseen += 1
            attachments.append(prompt_mod.attached_file(shown, body))
        elif kind == "embedded":
            name = str(block.get("name") or "attachment")
            body = str(block.get("text", ""))[:ATTACH_MAX_CHARS]
            attachments.append(prompt_mod.attached_file(name, body))
        elif kind == "image":
            pasted += 1
            name = pictures.label(pasted)
            if not self.sees_pictures:
                unseen += 1
                continue
            try:
                if carried >= pictures.MAX_PER_MESSAGE:
                    raise pictures.NotAPicture(_TOO_MANY_PICTURES)
                picture = pictures.decoded(str(block.get("data", "")))
            except pictures.NotAPicture as exc:
                refused.append(f"{name}: {exc}")
                notes.append(f"{name} could not be attached: {exc}.")
                continue
            carried += 1
            attachments.append(pictures.embedded(pasted, picture))
    text = " ".join(part for part in texts if part).strip()
    # A label the person did not place still belongs in what the log keeps.
    missing = [n for n in range(1, pasted + 1) if pictures.label(n) not in text]
    text = " ".join([text, *(pictures.label(n) for n in missing)]).strip()
    if unseen:
        what = "a picture" if unseen == 1 else f"{unseen} pictures"
        await self.host.notice(
            "warning",
            f"{self.meta.model} cannot see pictures",
            f"The message had {what}, not sent. /model lists the models; "
            "the ones marked vision can see pictures.",
        )
        notes.append(
            f"The user attached {what} to this message. This model cannot see pictures, "
            "so none was sent. Say so if the request depends on what a picture shows."
        )
    if refused:
        title = "A picture was not sent" if len(refused) == 1 else "Pictures were not sent"
        await self.host.notice("warning", title, "; ".join(refused) + ".")
    return text, attachments, notes


async def _read_attachment(self: Session, path: str) -> str:
    """A mentioned file, read with the agent's own ``read`` so the rules apply."""
    target = (self.cwd / path) if not os.path.isabs(path) else Path(path)
    if target.is_dir():
        try:
            reader = self.harness.tool("ls")
            return str(await reader.execute(path=path))[:ATTACH_MAX_CHARS]
        except Exception as exc:
            return f"(could not list {path}: {exc})"
    try:
        reader = self.harness.tool("read")
        body = str(await reader.execute(path=path))
    except Exception as exc:
        return f"(could not read {path}: {exc})"
    if pictures.count(body):
        return body  # a picture is whole or it is nothing; `read` bounds its size
    if len(body) > ATTACH_MAX_CHARS:
        body = body[:ATTACH_MAX_CHARS] + "\n[cut here: read the file for the rest]"
    return body
