# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The mode and the configuration options a session offers the client."""

from __future__ import annotations

from typing import Any

from acp import schema as s

from locus_code.engine import effort as effort_mod
from locus_code.engine import models, suggest
from locus_code.engine.session import Session
from locus_code.engine.views import (
    BYPASS_MODE,
    MODES,
)


def mode_state(session: Session) -> s.SessionModeState:
    # The bypass mode is in the list only where the person turned it on.
    offered = (*MODES, BYPASS_MODE) if session.bypass_offered else MODES
    # A mode the administrator turned off is not in the list.
    offered = tuple(m for m in offered if m[0] not in session.settings.disabled_modes)
    return s.SessionModeState(
        current_mode_id=session.mode,
        available_modes=[s.SessionMode(id=m[0], name=m[1], description=m[2]) for m in offered],
    )


def config_options(session: Session) -> list[Any]:
    offered = models.choices(session.model, session.settings)
    options: list[Any] = [
        s.SessionConfigOptionSelect(
            type="select",
            id="model",
            name="Model",
            description="The model this session runs on",
            category="model",
            current_value=session.model,
            options=[
                s.SessionConfigSelectOption(
                    value=name, name=name, description=models.describe(name) or None
                )
                for name in offered
            ],
        )
    ]
    levels = session.effort_levels()
    if levels:
        # Only for a model that has the setting: the option is gone on one
        # that has not, and back after the next change of model.
        options.append(
            s.SessionConfigOptionSelect(
                type="select",
                id="effort",
                name="Effort",
                description="How hard the model thinks",
                category="thought_level",
                current_value=session.effort_shown() or effort_mod.DEFAULT,
                options=[
                    s.SessionConfigSelectOption(
                        value=level, name=level, description=effort_mod.ABOUT[level]
                    )
                    for level in (*levels, effort_mod.DEFAULT)
                ],
            )
        )
    options.append(
        s.SessionConfigOptionSelect(
            type="select",
            id="suggestions",
            name="Suggestions",
            description=suggest.disclaimer(session.settings),
            category="_suggestions",
            current_value=session.suggestion_model(),
            options=[
                s.SessionConfigSelectOption(value=name, name=name, description=about or None)
                for name, about in session.suggestion_choices()
            ],
        )
    )
    return options
