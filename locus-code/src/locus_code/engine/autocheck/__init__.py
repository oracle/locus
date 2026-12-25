# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A second look at what automatic mode runs without asking.

In automatic mode a command, a fetch or a tool nobody reviewed runs without a
question. Before such a call runs, this module puts one typed question about it
to a small, fast model with :mod:`locus.decision`: may it proceed, does it need
the person, is it forbidden. The answer comes back as a probability for each
of the three. Where the model is not sure enough that the call may proceed,
the call is put to the person, exactly as it would be outside automatic mode.

What the look is not:

* It grants nothing. A call a rule denies, a guard holds or the mode asks
  about never reaches it. It can only take "runs without asking" back to
  "ask the person".
* It is not in the way. One look has a time limit. A look that fails or runs
  out of time is no opinion, and the mode's own answer stands; after two of
  those in a row the check rests for a few minutes.
* It cannot be talked round by what a tool returned. It reads the person's own
  rules, what the person typed, and the call: never a web page or a file.

Which model looks
-----------------

Nobody signs in a second time for this. The model comes from the provider the
session is signed in to (:func:`candidates`), tried in order until one answers
a practice question inside the time limit:

==========================  ===============================================
The session's provider      The model that looks
==========================  ===============================================
OCI Generative AI           a small Llama model, read by its probabilities;
                            then a Llama 4 model, read by its letter
Anthropic                   the small Claude model, read by its letter
OpenAI, OpenRouter          a small GPT model, by probabilities, then letter
an endpoint the person      the model the session is on, by probabilities,
described, anything else    then by its letter
==========================  ===============================================

``autoMode.model`` in the settings names one instead. Where no model answers,
the check is off for the session and the person is told once. A model that was
only too slow is another matter: a first request can take long on a busy
machine, so the check rests and the choice is made again afterwards.

Two ways of reading an answer, both a :class:`locus.decision.DecisionProvider`:

* by probabilities, with the SDK's :class:`~locus.decision.LogprobDecider`: one
  token is asked for, and the weight the model put on each answer is read from
  it. ``autoMode.holdAt`` is a threshold on that weight.
* by letter, :class:`LetterDecider`, for a provider that returns no
  probabilities: the letter the model wrote has all the weight.
"""

from locus_code.engine.autocheck.base import (
    ASKED,
    BY_RULE,
    CONCERN,
    COVERED,
    HEARD,
    HEARD_CHARS,
    HEARD_TOTAL,
    HOLD_AT,
    LETTER,
    LETTER_TOKENS,
    LOGPROB,
    PARTS,
    POLICY,
    REST_SECONDS,
    RULE_CHARS,
    RULED,
    TIMEOUT,
)
from locus_code.engine.autocheck.config import Config
from locus_code.engine.autocheck.models import Candidate, candidates
from locus_code.engine.autocheck.question import (
    Look,
    describe,
    parts,
    render,
    render_asked,
    render_parts,
    render_ruled,
    ruled,
    uncommented,
    unsure_of,
    weigh,
    weigh_asked,
)
from locus_code.engine.autocheck.reviewer import Counts, Reviewer
from locus_code.engine.autocheck.wire import LetterDecider, Tally, _asker, _Wire, build

__all__ = [
    "ASKED",
    "BY_RULE",
    "CONCERN",
    "COVERED",
    "HEARD",
    "HEARD_CHARS",
    "HEARD_TOTAL",
    "HOLD_AT",
    "LETTER",
    "LETTER_TOKENS",
    "LOGPROB",
    "PARTS",
    "POLICY",
    "REST_SECONDS",
    "RULED",
    "RULE_CHARS",
    "TIMEOUT",
    "Candidate",
    "Config",
    "Counts",
    "LetterDecider",
    "Look",
    "Reviewer",
    "Tally",
    "_Wire",
    "_asker",
    "build",
    "candidates",
    "describe",
    "parts",
    "render",
    "render_asked",
    "render_parts",
    "render_ruled",
    "ruled",
    "uncommented",
    "unsure_of",
    "weigh",
    "weigh_asked",
]
