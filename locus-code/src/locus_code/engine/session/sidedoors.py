# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What reaches a session besides a prompt: its files, a shell command, the audit log, and
the commands that tidy a conversation.
"""

from __future__ import annotations

import asyncio
import contextlib
from dataclasses import asdict
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any

from locus_code.engine import (
    connections,
    extras,
    render,
)
from locus_code.engine import keeper as keeper_mod
from locus_code.engine import ledger as ledger_mod
from locus_code.engine import memory as memory_mod
from locus_code.engine import prompt as prompt_mod
from locus_code.engine.session.common import (
    TITLE_MAX_CHARS,
    _error_text,
    _many,
    _plan_status,
    _relative,
    _short,
    _title,
    _view_dict,
    log,
)
from locus_code.engine.store import now_iso
from locus_code.engine.views import (
    Diff,
    PlanItem,
    ToolView,
    TurnResult,
)

if TYPE_CHECKING:
    from locus_code.engine.session.core import Session

SHELL_TIMEOUT_SECONDS = 120.0


SHELL_NOTE_CHARS = 8_000


def _dicts(value: Any) -> list[dict[str, Any]]:
    """The objects in ``value``, when it is a list; a saved line can hold anything."""
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _view_from(data: dict[str, Any]) -> ToolView | None:
    try:
        diffs = [Diff(**d) for d in _dicts(data.get("diffs"))]
        fields = {
            k: v for k, v in data.items() if k in ToolView.__dataclass_fields__ and k != "diffs"
        }
        return ToolView(diffs=diffs, **fields)
    except TypeError:
        return None


def _plain(record: Any) -> Any:
    """An audit record as JSON-ready data."""
    for method in ("model_dump", "to_dict", "as_dict"):
        dump = getattr(record, method, None)
        if callable(dump):
            try:
                return dump(mode="json") if method == "model_dump" else dump()
            except TypeError:
                return dump()
    if hasattr(record, "__dataclass_fields__"):
        return asdict(record)
    return record if isinstance(record, dict | list | str | int | float | bool) else str(record)


async def replay(self: Session) -> None:
    """Show a saved conversation again, as it was seen."""
    for index, entry in enumerate(self.store.shown()):
        kind = entry.get("kind")
        if kind == "user":
            if entry.get("woke"):
                # A turn nobody typed: what started it, then its prompt if it had one.
                await self.host.notice("info", str(entry["woke"]), "")
            if entry.get("text") or not entry.get("woke"):
                await self.host.user_text(str(entry.get("text", "")), f"r{index}")
        elif kind == "assistant":
            await self.host.agent_text(str(entry.get("text", "")), f"r{index}")
        elif kind == "thought":
            await self.host.agent_thought(str(entry.get("text", "")), f"r{index}")
        elif kind == "tool":
            saved = entry.get("view")
            view = _view_from(saved) if isinstance(saved, dict) else None
            if view is not None:
                await self.host.tool(view, started=True)
        elif kind == "plan":
            items = [
                PlanItem(
                    content=str(i.get("content", "")), status=_plan_status(str(i.get("status")))
                )
                for i in _dicts(entry.get("items"))
            ]
            await self.host.plan(items)
        elif kind == "notice":
            await self.host.notice(
                entry.get("severity", "info"),
                str(entry.get("title", "")),
                str(entry.get("text", "")),
            )
    await self.host.usage(self.usage())


def files(self: Session, query: str, limit: int = 20) -> list[str]:
    if self.remote is not None:
        return []  # the names it knows are of files on this machine
    return self._files.search(query, max(1, min(limit, 200)))


async def shell(self: Session, command: str) -> dict[str, Any]:
    """Run the person's own ``!`` command, and tell the agent next turn."""
    if self._turn is None:
        self.backend.resume()
    self._shells_running += 1
    try:
        # Their own command, on their own machine: not put in the sandbox.
        result = await asyncio.to_thread(
            self.backend.run, command, timeout=SHELL_TIMEOUT_SECONDS, outside=True
        )
    finally:
        self._shells_running -= 1
    # The person's own command, but what it wrote goes to the agent and
    # into the transcript: a provider key is taken out of it first.
    output = str(connections.scrub(result.output.decode("utf-8", errors="replace")))
    code = result.exit_code
    status = "timed out" if result.timed_out else f"exit {code}"
    noted = render.cap(output.rstrip("\n"), SHELL_NOTE_CHARS, SHELL_NOTE_CHARS // 2)
    # What is shown is cut like any command's output: megabytes of it
    # would cross the wire and fill the terminal.
    shown = render.cap(output.rstrip("\n"))
    self._next_notes.append(
        "The user ran this command themselves, in the workspace:\n"
        f"$ {command}\n{status}\n{noted or '(no output)'}"
    )
    view = ToolView(
        id=f"shell-{now_iso()}-{len(self._next_notes)}",
        tool="bash",
        title=f"!{command}",
        kind="execute",
        status="completed",
        raw_input={"command": command},
        text=shown or None,
        summary=status,
        is_error=code not in (0, None) or result.timed_out,
    )
    self.store.append("tool", view=_view_dict(view))
    if not self.meta.title:
        self.meta.title = _title("!" + command)
    return {"exitCode": code, "output": render.cap(output), "timedOut": result.timed_out}


def audit(self: Session) -> dict[str, Any]:
    """The session's permission decisions and whether the chain is intact."""
    trail = self.gate.trail
    try:
        records = [_plain(record) for record in trail.records()]
        verified = bool(trail.verify())
    except Exception:
        records, verified = [], False
    # A log that had to be set aside is part of this session's history:
    # the chain that is left does not vouch for it.
    aside = self.store.damaged(self.store.audit_path)
    report = {
        "records": records,
        "verified": verified and not aside,
        "path": str(self.store.audit_path),
        # Present only where the settings name a signing key: its id, and how
        # many of the records carry its signature.
        **self.audit_signing(),
    }
    if aside:
        report["damaged"] = aside
    return report


async def compact(self: Session, instructions: str = "") -> dict[str, Any]:
    """Replace the conversation so far with a summary of it.

    A conversation too short to gain from a summary is left as it is:
    that is an answer (``compacted`` false, with the ``reason``), not a
    failure.
    """
    from locus_code.engine.compact import NothingToCompact, compact_thread

    said = await self._lifecycle(
        "PreCompact", {"trigger": "manual", "custom_instructions": instructions.strip()}
    )
    if said:
        # The context a hook answers with is added to what the summary is told to keep.
        instructions = f"{instructions.strip()}\n{said}".strip()
    try:
        before, after = await compact_thread(self, instructions)
    except NothingToCompact as exc:
        used = self.context_used
        return {"before": used, "after": used, "compacted": False, "reason": str(exc)}
    self.context_used = after
    self.meta.context_used = after
    self.store.save_meta(self.meta)
    detail = f"{before:,} tokens → {after:,}"
    self.store.append("notice", severity="info", title="Conversation compacted", text=detail)
    await self.host.usage(self.usage())
    return {"before": before, "after": after, "compacted": True}


async def _compact_turn(self: Session, instructions: str) -> TurnResult:
    refused = await self._over_budget(None, "")
    if refused is not None:
        return refused  # the summary is a model call like any other
    if self._keep_wanted() and self.meta.turns > self._kept_turn:
        # What the summary leaves out cannot be looked through afterwards.
        await self._keep_pass(asked=False)
    try:
        counts = await self.compact(instructions)
    except Exception as exc:
        await self.host.notice("error", "Could not compact", _error_text(exc))
        return TurnResult(stop_reason="end_turn", error=_error_text(exc))
    if not counts["compacted"]:
        await self.host.notice("info", "Nothing to compact", str(counts["reason"]))
        return TurnResult(stop_reason="end_turn")
    await self.host.notice(
        "info", "Conversation compacted", f"{counts['before']:,} tokens → {counts['after']:,}"
    )
    state = await self.agent.get_state(self.id)
    self._kept_at = len(getattr(state, "messages", None) or [])
    return TurnResult(stop_reason="end_turn")


async def _rename_turn(self: Session, title: str) -> TurnResult:
    """``/rename``: the title the session is listed under."""
    title = " ".join(title.split())[:TITLE_MAX_CHARS]
    if not title:
        now = f'It is "{self.meta.title}". ' if self.meta.title else ""
        await self.host.notice("info", "Name the session", f"{now}/rename <title> sets it.")
        return TurnResult(stop_reason="end_turn")
    self.meta.title = title
    self.meta.updated_at = now_iso()
    self.store.save_meta(self.meta)
    await self.host.info(self.meta.title, self.meta.updated_at)
    await self.host.notice("info", "Session renamed", title)
    return TurnResult(stop_reason="end_turn")


async def _skills_again(self: Session, *, now: bool = False) -> None:
    """The skill files changed: the skills are read again, and the command menu with them.

    Looked at when a turn ends, for a skill the turn wrote (``/learn``): it is
    offered from the next message on. And when a turn starts (``now``), for a
    skill a person wrote by hand meanwhile: it is offered to that message.
    """
    mark = extras.skills_mark(self.cwd)
    if mark == self._skills_seen:
        return
    seen = set(self._skills_seen)
    changed = [Path(path) for path, stamp in mark if (path, stamp) not in seen]
    before = {str(skill.name) for skill in self.skills}
    # What did not load is said again by the build, as it is on disk now.
    self.problems = [p for p in self.problems if not extras.is_skill_problem(p)]
    self._build()
    await self.host.commands(self.command_infos())
    added: list[str] = []
    updated: list[str] = []
    for path in changed:
        name, problem = extras.read_skill(path)
        if name is None:
            await self._tell(
                "warning",
                "A skill did not load",
                f"{_short(path)}: {problem}. It needs name and description in the block "
                "at its top.",
            )
        else:
            (updated if name in before else added).append(name)
    if added or updated:
        parts = [
            f"added {', '.join(sorted(added))}" if added else "",
            f"updated {', '.join(sorted(updated))}" if updated else "",
        ]
        await self._tell(
            "info",
            "Skills " + " and ".join(part for part in parts if part),
            f"Offered from {'this' if now else 'the next'} message on.",
        )


def _keep_wanted(self: Session) -> bool:
    return self.memory is not None and keeper_mod.enabled(self.settings)


def _keep_later(self: Session) -> None:
    """A turn ended: when enough of them have, look for notes behind the person."""
    if not self._keep_wanted() or self._budget_out():
        return
    if self.meta.turns - self._kept_turn < keeper_mod.every(self.settings):
        return
    if self._keeping is not None and not self._keeping.done():
        return
    task = asyncio.get_running_loop().create_task(self._keep_pass(asked=False))
    self._keeping = task
    self._background.add(task)
    task.add_done_callback(self._background.discard)


async def _keep_pass(self: Session, *, asked: bool) -> list[memory_mod.Note] | None:
    """Look through what was said since the last look, and save what is worth keeping.

    Returns the notes saved, or ``None`` when the look did not happen.
    ``asked`` is whether the person asked for it: a look nobody asked for
    that fails is not their problem.
    """
    memory = self.memory
    if memory is None:
        return None
    self._kept_turn = self.meta.turns
    try:
        state = await self.agent.get_state(self.id)
        messages = list(getattr(state, "messages", None) or [])
        # A conversation that was summarized is shorter than where the last look ended.
        fresh = messages[self._kept_at if self._kept_at <= len(messages) else 0 :]
        if not fresh:
            return []
        wanted = keeper_mod.model_name(self.settings, self.meta.model)
        if self._keeper is None or self._keeper.name != wanted:
            self._keeper = keeper_mod.Keeper(wanted, self.settings)
        proposed, usage = await self._keeper.look(fresh, memory.index(), date.today().isoformat())
    except keeper_mod.KeeperError as exc:
        log.info("the notes pass failed: %s", exc)
        if asked:
            reason = str(exc)
            await self.host.notice("warning", "The conversation was not looked through", reason)
        return None
    except Exception:
        log.debug("the notes pass failed", exc_info=True)
        return None
    self.count_usage(usage, self._keeper.name)
    self._kept_at = len(messages)
    saved: list[memory_mod.Note] = []
    for note in proposed:
        kept = memory_mod.keep(memory, note.title, note.about, note.note, note.scope)
        if isinstance(kept, str):
            log.info("a note was not kept: %s", kept)
            continue
        saved.append(kept)
    if saved:
        titles = "; ".join(f"{note.title} ({note.scope})" for note in saved)
        await self._tell(
            "info",
            f"Kept {_many(len(saved), 'note')} for later sessions",
            f"{titles}. /memory lists the notes.",
        )
        self._next_notes.append(prompt_mod.kept_note(titles))
    with contextlib.suppress(Exception):
        await self.host.usage(self.usage())
    return saved


async def _memory_turn(self: Session, wanted: str = "") -> TurnResult:
    """``/memory``: the notes kept between sessions, and where they are."""
    if self.memory is None:
        await self.host.notice(
            "info", "Memory is off", 'The settings turn it off ("memory": false).'
        )
        return TurnResult(stop_reason="end_turn")
    if wanted == "save":
        saved = await self._keep_pass(asked=True)
        if saved is not None and not saved:
            await self.host.notice(
                "info",
                "Nothing new worth keeping",
                "The conversation since the last look holds nothing a later session needs. "
                "/remember <what to keep> saves a note you name.",
            )
        return TurnResult(stop_reason="end_turn")
    if wanted:
        await self.host.notice(
            "warning",
            f"/memory {wanted} is not a thing",
            "/memory lists the notes, /memory save looks through this conversation, "
            "/memory tidy puts the notes in order.",
        )
        return TurnResult(stop_reason="end_turn")
    notes = self.memory.notes()
    # A notice is one line in the interface: titles, then where the files are.
    listed = "; ".join(f"{note.title} ({note.scope})" for note in notes)
    folders = " and ".join(_short(folder) for folder in self.memory.dirs.values())
    count = f"{len(notes)} note{'' if len(notes) == 1 else 's'}"
    await self.host.notice(
        "info",
        f"Memory: {count}",
        f"{listed or 'No notes yet: /remember <what to keep> saves one'}. Kept in {folders}.",
    )
    return TurnResult(stop_reason="end_turn")


async def _sandbox_turn(self: Session, wanted: str) -> TurnResult:
    """``/sandbox [on | off]``: what the sandbox allows, shown or switched."""
    done = TurnResult(stop_reason="end_turn")
    box = self.shellbox
    word = wanted.strip().lower()
    if self.remote is not None:
        await self.host.notice(
            "info",
            "The sandbox does not apply here",
            f"It confines commands on this machine, and this session's run on "
            f"{self.remote.place}. It is off and cannot be switched on: a command there is "
            "asked about as your permission mode and rules say.",
        )
        return done
    if word and word not in ("on", "off"):
        await self.host.notice(
            "warning",
            f"{word} is not on or off",
            "/sandbox shows what the sandbox allows; /sandbox on and /sandbox off "
            "switch it for this session.",
        )
        return done
    if not word:
        keep = (
            ""
            if box.wanted
            else '\n/sandbox on turns it on for this session; "sandbox": true in '
            "~/.locus/settings.json keeps it on."
        )
        await self.host.notice("info", "Sandbox", box.describe(self.cwd) + keep)
        return done
    if (
        word == "off"
        and "sandbox" in self.settings.locked
        and self.settings.sandbox.get("enabled") is True
    ):
        await self.host.notice(
            "warning",
            "The sandbox stays on",
            f"Your administrator turned it on for this machine ({self.settings.managed}): "
            "it cannot be switched off in a session.",
        )
        return done
    why = box.switch(word == "on")
    if why is not None:
        await self.host.notice("warning", "The sandbox cannot be turned on here", f"{why}.")
        return done
    # The command tool says whether a call can ask to run outside.
    self._build()
    if word == "on":
        await self._tell(
            "info",
            "The sandbox is on for this session",
            box.policy.describe(self.cwd, box.how)
            + '\nTo keep it on, set "sandbox": true in ~/.locus/settings.json.',
        )
    else:
        await self._tell(
            "info",
            "The sandbox is off for this session",
            "Commands run on your machine as they are, and are put to you as your mode says.",
        )
    return done


async def _artifacts_turn(self: Session) -> TurnResult:
    """``/artifacts``: what the session produced for the person to take away."""
    produced = self.ledger.produced
    if not produced:
        await self.host.notice(
            "info",
            "Nothing recorded yet",
            "The agent records a file it made for you, the findings of a review "
            "(/review) and the sources of its research here.",
        )
        return TurnResult(stop_reason="end_turn")
    counts = [
        _many(len(produced.artifacts), "artifact") if produced.artifacts else "",
        ledger_mod.counted(produced.findings).lower()
        if produced.findings or produced.reviewed
        else "",
        _many(len(produced.sources), "source") if produced.sources else "",
    ]
    await self.host.notice(
        "info",
        "Produced: " + ", ".join(count for count in counts if count),
        ledger_mod.shown(produced, lambda path: _relative(path, self.cwd)),
    )
    return TurnResult(stop_reason="end_turn")
