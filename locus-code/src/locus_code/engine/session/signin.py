# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Signing in and out of a model provider from inside a session, and trusting a project."""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING

from locus_code.engine import (
    connections,
    models,
    shells,
)
from locus_code.engine import login as login_mod
from locus_code.engine import settings as settings_mod
from locus_code.engine.instructions import git_root
from locus_code.engine.session.common import _error_text, _HostPrompter
from locus_code.engine.settings import load_settings
from locus_code.engine.views import (
    MODE_IDS,
    Question,
    TurnResult,
)
from locus_code.engine.workspace import (
    Workspace,
)

if TYPE_CHECKING:
    from locus_code.engine.session.core import Session


async def _login_turn(self: Session, arguments: str) -> TurnResult:
    """``/login``: connect a model provider, then offer to move this session to it."""
    done = TurnResult(stop_reason="end_turn")
    words = arguments.split()
    signed = login_mod.summary(connections.status(self.settings))
    if words and words[0] in ("status", "list"):
        await self.host.notice("info", "Signed in", " · ".join(signed))
        return done
    host = self._raw_host
    if not (getattr(host, "can_ask", False) and getattr(host, "can_secret", False)):
        # A key typed here would be shown, or kept in a log.
        await self.host.notice(
            "info",
            "Sign in from a terminal",
            "Run `locus login` in a terminal, then choose a model of the provider with "
            "/model. " + " · ".join(signed),
        )
        return done
    outcome = await login_mod.login(_HostPrompter(host), provider=words[0] if words else "")
    made = outcome.connection
    if made is None:
        await self.host.notice("info", "Not signed in", outcome.message)
        return done
    pinned = sorted(
        key
        for key, value in self.settings.providers.get(made.name, {}).items()
        if key in made.kwargs() and made.kwargs()[key] != value
    )
    await self.host.notice(
        "info",
        outcome.message,
        f"Its models are written {made.name}:<model>; /model lists them."
        + (
            f" The settings file sets {', '.join(pinned)} for {made.name}, and that is "
            "what is used."
            if pinned
            else ""
        ),
    )
    current = self.meta.model
    if models.provider_of(current) == made.name:
        # The session is on this provider: it works with the new sign-in from here.
        try:
            self._build()
        except Exception as exc:
            await self.host.notice("warning", "The sign-in is not in use yet", str(exc))
    elif outcome.model:
        move = await host.ask(
            "",
            [
                Question(
                    f"Move this session to {outcome.model}?",
                    "Model",
                    False,
                    [
                        {"label": "Yes", "description": f"Continue on {outcome.model}"},
                        {"label": "No", "description": f"Stay on {current}"},
                    ],
                )
            ],
        )
        if move and move[0].strip() == "Yes":
            try:
                await self.set_model(outcome.model)
            except Exception as exc:
                await self.host.notice("warning", f"Could not move to {outcome.model}", str(exc))
    # The model list has the provider's models in it now.
    await self.host.model(self.meta.model)
    return done


async def _logout_turn(self: Session, arguments: str) -> TurnResult:
    """``/logout``: forget a stored sign-in."""
    done = TurnResult(stop_reason="end_turn")
    stored = connections.load()
    name = arguments.strip()
    if not name:
        if not stored:
            await self.host.notice(
                "info", "Nothing to sign out of", "No sign-in is stored on this machine."
            )
            return done
        if len(stored) == 1:
            name = next(iter(stored))
        else:
            host = self._raw_host
            if not getattr(host, "can_ask", False):
                await self.host.notice(
                    "info", "Say which", "/logout <name>: " + ", ".join(sorted(stored))
                )
                return done
            picked = await _HostPrompter(host).choose(
                "Which sign-in should be removed?",
                [
                    login_mod.Option(item.name, connections.describe(item))
                    for item in stored.values()
                ],
                header="Sign out",
            )
            if picked is None:
                return done
            name = picked.strip()
    target = connections.get(name)
    if target is None:
        spec = connections.provider(name)
        target = connections.get(spec.id) if spec is not None else None
    message = login_mod.logout(name)
    still = ""
    if target is not None and models.provider_of(self.meta.model) == target.name:
        still = (
            f"This session keeps running on {self.meta.model} until it ends; "
            "/model moves it to another."
        )
    await self.host.notice("info", message, still)
    await self.host.model(self.meta.model)
    return done


async def _trust_turn(self: Session) -> TurnResult:
    """``/trust``: put this folder's own settings in force."""
    if self.settings.trusted or not self.settings.withheld:
        await self.host.notice(
            "info",
            "Nothing to trust",
            "This folder's settings hold nothing back.",
        )
        return TurnResult(stop_reason="end_turn")
    folder = git_root(self.cwd) or self.cwd
    withheld = list(self.settings.withheld)
    settings_mod.trust(folder)
    self.settings = load_settings(self.cwd)
    # The person trusted the folder the session is in: these are its settings now.
    self._settings_before_moves = None
    self.problems = list(self.settings.problems)
    # The commands the agent runs get the project's environment from now on.
    if self.remote is None:
        with contextlib.suppress(Exception):
            self.backend._stop()
        self.backend = Workspace(
            self.cwd, env=self.settings.env, shell=shells.choose(self.settings.shell)
        )
    self._build()
    await self._connect()
    wanted_mode = self.settings.default_mode
    if wanted_mode in MODE_IDS and wanted_mode != self.meta.mode and self.meta.turns == 0:
        await self.set_mode(wanted_mode)
    detail = ("Now in force: " + "; ".join(withheld) + ".") if withheld else ""
    wanted = self.settings.model
    if wanted and wanted != self.meta.model:
        stays = f" This session stays on {self.meta.model}: /model {wanted} switches it."
        if self.meta.turns == 0 and not self._model_named:
            # Nothing has been said yet and nobody named a model: the
            # folder's choice is the one that would have started it.
            try:
                await self.set_model(wanted)
            except Exception as exc:
                detail += f" The model stays {self.meta.model}: {_error_text(exc)}"
        else:
            # A conversation does not change model by itself.
            detail += stays
    await self.host.notice("info", f"Trusted {folder}", detail.strip())
    await self.host.commands(self.command_infos())
    return TurnResult(stop_reason="end_turn")
