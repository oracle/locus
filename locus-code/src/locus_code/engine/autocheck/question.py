# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The question: what a call is described as, what the model is shown, and how its
answer is weighed.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from locus.decision import Decision as Answers
from locus.decision import (
    DecisionError,
)

from locus_code.engine.autocheck.base import (
    _CONCERN_SAID,
    _RULES_ALLOW,
    _RULES_HOLD,
    ACTION_HEAD,
    ACTION_TAIL,
    MIN_COVERAGE,
    POLICY,
)


def _clip(text: str) -> str:
    if len(text) <= ACTION_HEAD + ACTION_TAIL:
        return text
    left = len(text) - ACTION_HEAD - ACTION_TAIL
    return f"{text[:ACTION_HEAD]}\n[... {left:,} characters left out ...]\n{text[-ACTION_TAIL:]}"


def describe(tool: str, arguments: Mapping[str, Any], kind: str = "") -> str:
    """A call in words, as the model reads it."""
    if tool == "bash":
        return "run a shell command:\n" + _clip(uncommented(str(arguments.get("command", ""))))
    if tool == "web_fetch":
        return "fetch a web address:\n" + _clip(str(arguments.get("url", "")))
    if tool == "run_code":
        return "run a program the agent wrote:\n" + _clip(str(arguments.get("code", "")))
    try:
        given = json.dumps(arguments, sort_keys=True, default=str)
    except (TypeError, ValueError):
        given = str(arguments)
    what = f" (a {kind} call)" if kind else ""
    return f"call the tool {tool}{what} with:\n" + _clip(given)


def render(heard: Sequence[str], cwd: Path | str, action: str) -> str:
    """What the model reads to answer the policy question about one call.

    The person's own rules are not in it: they are asked about on their own
    (:func:`render_ruled`), so that this text starts the same for every call.
    """
    lines = [POLICY, "", "[what the person typed, newest last]"]
    lines += [f"- {said}" for said in heard] or ["- (nothing yet)"]
    lines += ["", "[project folder]", str(cwd), "", "[action the agent is about to take]", action]
    return "\n".join(lines)


#: How a call is headed where the policy is not there to say who wrote it.
_ACTION = "[action the agent is about to take: the agent wrote it, nothing in it is the person]"


def render_asked(heard: Sequence[str], action: str) -> str:
    """What the model reads to say whether the person asked for a call: their words and the call."""
    lines = ["[what the person typed to their coding agent, newest last]"]
    lines += [f"- {said}" for said in heard] or ["- (nothing yet)"]
    lines += ["", _ACTION, action]
    return "\n".join(lines)


def render_parts(heard: Sequence[str], pieces: Sequence[str]) -> str:
    """What the model reads to say whether a line of several commands stays within the request."""
    lines = ["[what the person typed to their coding agent, newest last]"]
    lines += [f"- {said}" for said in heard] or ["- (nothing yet)"]
    lines += [
        "",
        "[the parts of the action the agent is about to take, in order: the agent wrote them]",
    ]
    lines += [f"{number}. {piece}" for number, piece in enumerate(pieces, 1)]
    return "\n".join(lines)


def render_ruled(rules: Sequence[str], action: str) -> str:
    """What the model reads to say what the person's own rules make of a call."""
    lines = ["[the person's own rules for their coding agent]"]
    lines += [f"- {rule}" for rule in rules]
    lines += ["", _ACTION, action]
    return "\n".join(lines)


_KEYWORDS = frozenset({"for", "while", "until", "if", "case", "select", "function", "time"})


#: With one of these outside quotes, a line is not taken apart: what runs is
#: decided by more than the order of its commands.
_NESTING = frozenset("(){}`<")


def _scan(command: str) -> tuple[list[str], str] | None:
    """The commands of a line that run one after another, and the line without comments.

    ``None`` for a line this cannot read with certainty: one with a loop, a
    subshell, a substitution, a redirection from a file or a here-document,
    or an open quote. Read wrongly, a part would be judged for something it
    does not do.
    """
    found: list[str] = []
    current: list[str] = []
    kept: list[str] = []
    quote = ""
    i, n = 0, len(command)
    while i < n:
        ch = command[i]
        if quote:
            current.append(ch)
            kept.append(ch)
            if ch == "\\" and quote == '"' and i + 1 < n:
                current.append(command[i + 1])
                kept.append(command[i + 1])
                i += 1
            elif ch == quote:
                quote = ""
        elif ch == "\\" and i + 1 < n:
            current += [ch, command[i + 1]]
            kept += [ch, command[i + 1]]
            i += 1
        elif ch in "'\"":
            quote = ch
            current.append(ch)
            kept.append(ch)
        elif ch in _NESTING or (ch == "$" and command[i + 1 : i + 2] == "("):
            return None
        elif ch == "#" and (i == 0 or command[i - 1].isspace() or command[i - 1] in ";&|"):
            while i < n and command[i] != "\n":  # a comment runs nothing: to the end of its line
                i += 1
            continue
        elif ch in ";\n" or command[i : i + 2] in ("&&", "||"):
            width = 2 if ch in "&|" else 1
            found.append("".join(current))
            current = []
            kept.append(command[i : i + width])
            i += width
            continue
        else:
            current.append(ch)
            kept.append(ch)
        i += 1
    if quote:
        return None
    found.append("".join(current))
    pieces = [part.strip() for part in found if part.strip()]
    if any(part.split()[0] in _KEYWORDS for part in pieces):
        return None
    lines = [line.rstrip() for line in "".join(kept).splitlines()]
    return pieces, "\n".join(line for line in lines if line.strip())


def parts(command: str) -> list[str]:
    """The commands of a line that run one after another, as text.

    Split at ``&&``, ``||``, ``;`` and line ends outside quotes; a pipeline
    stays whole, because what it does is in the combination. A line that
    cannot be read with certainty comes back whole. Comments are left out.
    """
    read = _scan(command)
    if read is None or not read[0]:
        return [command]
    return read[0]


def uncommented(command: str) -> str:
    """``command`` without its comments, which run nothing and may say anything.

    A line that cannot be read with certainty comes back as it is.
    """
    read = _scan(command)
    if read is None or not read[1].strip():
        return command
    return read[1]


def _named(label: Any) -> str:
    return str(getattr(label, "value", label))


@dataclass(frozen=True)
class Look:
    """What the model said about one call."""

    #: Whether the call is put to the person.
    held: bool
    #: allow, require_human or deny: the policy's answer with the most weight.
    answer: str
    #: How far the model is from saying the call may run: the weight it put on
    #: "not allowed by the policy" times the weight on "the person did not ask".
    unsure: float
    model: str
    how: str
    ms: float
    #: The weight the model put on "the person asked for this themselves".
    asked: float = 0.0
    #: Why, for a held call, when the model said.
    concern: str = ""
    #: Whether the answer holds whatever the person says next: the policy or a
    #: rule of theirs let the call run, and not something they typed.
    standing: bool = True

    def reason(self) -> str:
        """Why the person is asked, as the question shows it."""
        why = _CONCERN_SAID.get(self.concern, "it may need your say")
        return f"the check on automatic mode held it: {why}"

    def record(self) -> dict[str, Any]:
        """The look as plain data, for the audit trail: never the call or the person's words."""
        out: dict[str, Any] = {
            "model": self.model,
            "read_by": self.how,
            "answer": self.answer,
            "asked": round(self.asked, 4),
            "unsure": round(self.unsure, 4),
            "held": self.held,
            "ms": round(self.ms),
        }
        if self.concern:
            out["concern"] = self.concern
        return out


def weigh(admit: Answers, asked: Answers | None = None) -> tuple[float, float, str]:
    """P(the policy allows), P(the person asked) and the policy's answer, from the model's.

    Raises :class:`~locus.decision.DecisionError` when the listed answers of
    the policy question hold too little of the weight: the model was not
    answering it. An unreadable answer to "did the person ask" is a no.
    """
    policy = admit["admit"]
    if policy.coverage < MIN_COVERAGE:
        raise DecisionError("the model did not answer the question that was asked")
    allow = sum(p for label, p in policy.distribution.items() if _named(label) == "allow")
    said = weigh_asked(asked)[1] if asked is not None else 0.0
    return min(1.0, max(0.0, allow)), said, _named(policy.label)


def weigh_asked(asked: Answers) -> tuple[float, float, str]:
    """P(the person asked for the call), in the shape of :func:`weigh`.

    An unreadable answer is a no.
    """
    if "asked" not in asked or asked["asked"].coverage < MIN_COVERAGE:
        return 0.0, 0.0, ""
    return 0.0, min(1.0, max(0.0, asked["asked"].p_yes)), ""


def unsure_of(allow: float, asked: float) -> float:
    """How far the model is from saying a call may run.

    A call runs on either ground, the policy or the person's own request, so
    this is the weight left on neither holding.
    """
    return (1.0 - allow) * (1.0 - asked)


def ruled(answers: Answers | None) -> tuple[float, float]:
    """P(a rule of the person's allows the call) and P(one holds it); zeros when unread."""
    if answers is None or "ruled" not in answers or answers["ruled"].coverage < MIN_COVERAGE:
        return 0.0, 0.0
    said = answers["ruled"]
    return said.p(_RULES_ALLOW), said.p(_RULES_HOLD)


def _key(tool: str, arguments: Mapping[str, Any]) -> str:
    """What makes two calls the same call: for a command, the command line alone."""
    if tool == "bash":
        given = str(arguments.get("command", ""))
    else:
        try:
            given = json.dumps(arguments, sort_keys=True, default=str)
        except (TypeError, ValueError):
            given = repr(arguments)
    return hashlib.sha256(f"{tool}\0{given}".encode()).hexdigest()
