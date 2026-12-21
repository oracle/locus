# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Which model looks: the candidates a session's provider offers, in the order they are tried."""

from __future__ import annotations

from dataclasses import dataclass

from locus_code.engine import connections, models
from locus_code.engine.autocheck.base import _SMALL, LETTER, LOGPROB
from locus_code.engine.autocheck.config import Config
from locus_code.engine.settings import Settings


@dataclass(frozen=True)
class Candidate:
    """A model that may be the one that looks, and how its answer is read."""

    model: str
    how: str


def _both(model: str) -> list[Candidate]:
    """``model`` read by its probabilities where its provider may give them, then by letter."""
    found = [Candidate(model, LETTER)]
    if models.kind_of(model) != "anthropic":
        found.insert(0, Candidate(model, LOGPROB))
    return found


def candidates(
    session_model: str, settings: Settings, config: Config | None = None
) -> list[Candidate]:
    """The models that may look for a session on ``session_model``, in the order tried.

    A model the person named comes alone. Otherwise the provider the session is
    signed in to decides: its small models where the provider is one whose
    models are known, and the model the session is on anywhere else, because
    it is the only one known to be there.
    """
    config = config if config is not None else Config.of(settings)
    if config.model:
        return _both(config.model)
    prefix = models.provider_of(session_model)
    if not prefix or prefix == "demo":
        return []
    kind = models.kind_of(session_model)
    connection = connections.get(prefix)
    described = connection is not None and connection.provider == connections.CUSTOM.id
    if not described and kind in _SMALL:
        return [Candidate(f"{prefix}:{name}", how) for name, how in _SMALL[kind]]
    return _both(session_model)
