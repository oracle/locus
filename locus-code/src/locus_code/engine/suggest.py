# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A guess at the person's next message, shown in the empty prompt.

When a turn the person typed has ended well, a small, fast model reads the
last exchanges of the conversation and writes the message the person would
likely type next: "run the tests", "commit this", "yes, do the client too".
The client shows it, dimmed, in the empty prompt; Tab or the right arrow puts
it into the prompt, where it can be sent or changed. Nothing is sent by
itself.

What it is not:

* It is not in the way. It starts when the turn has ended, the turn does not
  wait for it, and a new turn takes it back. A guess that fails or runs out of
  time is no guess, and after two of those in a row it rests for a few
  minutes.
* It is not the agent. A guess decides nothing and runs nothing, and the
  guesses that read as the agent speaking, as praise or as a remark about the
  guess are let go (:func:`clean`).

It is on from the first session, by a small model of the provider the session
is signed in to (:func:`small_models`), where that provider has one. The
person is told so with the first guess they are shown, once, with what it
costs (:data:`DISCLAIMER`) and how to turn it off. ``/suggest`` chooses
another model or ``off`` and keeps the choice for later sessions
(:func:`save`); ``promptSuggestions.model`` in a settings file wins over that
choice, and ``"promptSuggestions": false`` turns it off whatever was chosen.

What one guess reads goes to the provider of the model chosen. What it may
spend is bounded: what one guess reads is cut to :data:`CONVERSATION_CHARS`,
about 1,500 tokens, it writes at most :data:`GUESS_TOKENS`, and a session
spends at most ``maxTokens`` on guesses (:data:`MAX_TOKENS` unless a setting
says otherwise); after that it guesses no more until a new session.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import subprocess
import time
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from locus_code.engine import autocheck, models
from locus_code.engine.effort import PREFERENCES_FILE
from locus_code.engine.instructions import git_command
from locus_code.engine.settings import Settings, home, is_trusted

log = logging.getLogger("locus_code.suggest")

#: Seconds one guess may take, and the range a setting is kept in.
TIMEOUT = 8.0
_TIMEOUTS = (2.0, 30.0)
#: Guesses that fail one after another before guessing rests, and for how long.
REST_AFTER = 2
REST_SECONDS = 300.0
#: Exchanges the model reads, how much of each side of one, and of all of them.
EXCHANGES = 4
ASKED_CHARS = 500
ANSWER_CHARS = 1_500
CONVERSATION_CHARS = 6_000
#: Calls of a turn named, and how much of each.
CALLS = 8
CALL_CHARS = 80
#: The tokens a session may spend on guesses, and the range a setting is kept in.
MAX_TOKENS = 100_000
_MAX_TOKENS = (5_000, 2_000_000)
#: A reply's tokens are estimated at a token for this many characters where the
#: provider reports none.
CHARS_PER_TOKEN = 4
#: Guesses left unused one after another before fewer are made, and then how
#: many turns of the person's go by for each one that gets a guess.
FEWER_AFTER = 5
FEWER_EVERY = 3
#: Tokens for a guess, and room for a model that reasons before it writes one.
GUESS_TOKENS = 60
REASONING_ROOM = 1_000
#: The longest guess shown, in characters and in words.
MAX_CHARS = 100
MAX_WORDS = 12
#: A guess in a script written without spaces is counted in characters.
MAX_WIDE_CHARS = 30

SYSTEM = """\
You guess the next message a person will type to a coding agent, from the \
conversation so far.

Write the message as the person would type it: their words, their style, \
their language, from 2 to 12 words. It is the natural next step, a request \
or a question to the agent: "run the tests", "commit this", "now do the same \
for the client", "why did the build fail?". When the agent's last message \
asks the person something or offers to do something, the answer to that is \
the likeliest next message: "yes, go ahead", "do option 2".

Do not write as the agent ("Let me", "I'll"). Do not praise or thank \
("looks good", "thanks"). Do not explain. Write one line: the message alone, \
with no quotes and no label. When no next message is likely, write NONE."""

#: One-word messages a person does type.
_ONE_WORD = frozenset(
    {
        "yes",
        "no",
        "ok",
        "okay",
        "continue",
        "proceed",
        "go",
        "commit",
        "push",
        "deploy",
        "test",
        "retry",
        "undo",
        "revert",
        "stop",
        "both",
    }
)
#: The start of a guess that is the agent speaking, or a remark about the guess.
_NOT_THEIRS = re.compile(
    r"^(let me|let's see|i'll|i will|here is|here's|sure|"
    r"certainly|of course|the (user|person) |user:|assistant:|agent:|suggestion|"
    r"next message|none\b|nothing\b|no (suggestion|next|message)|n/a\b|silence)",
    re.IGNORECASE,
)
#: Praise and thanks: a message that asks for nothing.
_PRAISE = re.compile(
    r"^(thanks|thank you|thx|great|perfect|awesome|nice|cool|looks good|lgtm|good job|"
    r"well done|excellent|amazing)\b[\s!.,]*(work|job|thanks|thank you)?[\s!.]*$",
    re.IGNORECASE,
)
#: A label the model put before the message.
_LABEL = re.compile(r"^(?:>\s*|(?:next|suggested)?\s*(?:message|prompt|reply)\s*:\s*)", re.I)
_QUOTES = "\"'`\u201c\u201d\u2018\u2019\u00ab\u00bb"


# ------------------------------------------------------------------ settings --


#: Where the choice of ``/suggest`` is kept, in the preferences file.
PREFERENCE = "promptSuggestions"
#: What ``/suggest`` takes for no guesses.
OFF = "off"
#: Who chose the model: a settings file, the person with ``/suggest``, or nobody,
#: and then a small model of the session's provider guesses.
SETTINGS, CHOSEN, NOBODY = "settings", "chosen", "nobody"


def _preferences() -> dict[str, Any]:
    try:
        data = json.loads((home() / PREFERENCES_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def _kept() -> dict[str, Any]:
    kept = _preferences().get(PREFERENCE)
    return dict(kept) if isinstance(kept, dict) else {}


def saved() -> str:
    """What the person chose with ``/suggest``: a model, :data:`OFF`, or ``""`` for no choice."""
    model = _kept().get("model")
    return model.strip() if isinstance(model, str) else ""


def told() -> bool:
    """Whether the person was told that guesses are made without their choosing a model."""
    return _kept().get("told") is True


def _write(kept: dict[str, Any]) -> Path:
    path = home() / PREFERENCES_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    data = _preferences()
    if kept:
        data[PREFERENCE] = kept
    else:
        data.pop(PREFERENCE, None)
    # Written whole and moved into place: a reader never sees half a file.
    draft = path.with_name(f".{path.name}.{os.getpid()}")
    draft.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(draft, path)
    return path


def save(model: str | None) -> Path:
    """Keep ``model`` (or :data:`OFF`) as the choice of ``/suggest``, in later sessions too;
    ``None`` forgets the choice, and a small model guesses again.

    Returns the file.
    """
    kept = _kept()
    if model:
        kept["model"] = model
    else:
        kept.pop("model", None)
    return _write(kept)


def keep_told() -> Path:
    """Keep that the person was told guesses are made without their choosing a model."""
    return _write({**_kept(), "told": True})


@dataclass(frozen=True)
class Config:
    """The ``promptSuggestions`` settings, and the choice of ``/suggest``, read."""

    #: On unless the person chose ``off`` or a settings file says ``false``.
    enabled: bool = True
    #: ``provider:model``: the model that guesses; ``""`` when nobody chose one,
    #: and a small model of the session's provider does (:func:`candidates`).
    model: str = ""
    #: :data:`SETTINGS`, :data:`CHOSEN` or :data:`NOBODY`.
    by: str = NOBODY
    #: A settings file said ``false``.
    refused: bool = False
    timeout: float = TIMEOUT
    #: The tokens one session may spend on guesses.
    max_tokens: int = MAX_TOKENS

    @classmethod
    def of(cls, settings: Settings) -> Config:
        said = settings.prompt_suggestions
        named = said.get("model")
        named = named.strip() if isinstance(named, str) else ""
        chosen = "" if named else saved()
        off = chosen.lower() == OFF
        model = named or ("" if off else chosen)
        refused = said.get("enabled") is False
        low, high = _TIMEOUTS
        limit = said.get("timeout")
        if isinstance(limit, bool) or not isinstance(limit, int | float):
            limit = TIMEOUT
        most = said.get("maxTokens")
        if isinstance(most, bool) or not isinstance(most, int | float):
            most = MAX_TOKENS
        floor, ceiling = _MAX_TOKENS
        return cls(
            enabled=not off and not refused,
            model=model,
            by=SETTINGS if named else CHOSEN if chosen else NOBODY,
            refused=refused,
            timeout=min(max(float(limit), low), high),
            max_tokens=int(min(max(most, floor), ceiling)),
        )


def candidates(session_model: str, settings: Settings, config: Config | None = None) -> list[str]:
    """The models that may guess, in the order they are tried: the one chosen, alone;
    the small models of the session's provider when nobody chose one."""
    config = config if config is not None else Config.of(settings)
    if not config.enabled:
        return []
    return [config.model] if config.model else small_models(session_model, settings)


#: What a person is told about choosing the model: shown with the list of
#: ``/suggest`` and when a model is chosen.
DISCLAIMER = (
    "Suggestions send a short request to a small model of your provider, or to the "
    "model you choose, after each of your "
    "turns, and it is billed like any other request: to your provider account, at "
    "that model's price. A small model costs least; the model this session runs on "
    "costs the most. A session spends at most {limit:,} tokens on suggestions."
)


def small_models(session_model: str, settings: Settings) -> list[str]:
    """The small models of the provider the session is on, where its models are known.

    The ones the check on automatic mode uses. They guess when the person has
    chosen no model, and ``/suggest`` lists them marked small, since what a
    guess costs depends on the model.
    """
    found = autocheck.candidates(session_model, settings, autocheck.Config())
    small = [c.model for c in found if c.model != session_model]
    return [m for m in dict.fromkeys(small) if models.allowed(m, settings)]


def disclaimer(settings: Settings) -> str:
    """:data:`DISCLAIMER` with the session's token limit."""
    return DISCLAIMER.format(limit=Config.of(settings).max_tokens)


# ------------------------------------------------- examples before any turn --

#: Examples the empty prompt offers at most, and how far back the history is read.
EXAMPLES = 4
RECENT_COMMITS = 30
#: Files that tell nothing about the work: lock files, generated and vendored ones.
_NOT_WORK = re.compile(
    r"(^|/)(package-lock\.json|yarn\.lock|pnpm-lock\.yaml|poetry\.lock|uv\.lock|"
    r"Cargo\.lock|go\.sum|Gemfile\.lock|composer\.lock|CHANGELOG[^/]*|"
    r"node_modules/.*|dist/.*|build/.*|vendor/.*|\.[^/]+)$"
)
_CODE = re.compile(
    r"\.(py|ts|tsx|js|jsx|mjs|go|rs|java|kt|swift|c|cc|cpp|h|hpp|cs|rb|php|scala|ex|exs)$"
)
_TEST = re.compile(r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]*$|[._-](test|spec)\.[a-z]+$")
#: The longest path an example names; a longer one is not offered.
PATH_CHARS = 60


def _git(cwd: Path, *args: str) -> str:
    """What a read-only git command prints in ``cwd``; ``""`` when it fails."""
    try:
        done = subprocess.run(
            [*git_command(cwd), *args],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return done.stdout if done.returncode == 0 else ""


def _shown(path: str) -> bool:
    return (
        0 < len(path) <= PATH_CHARS
        and path.isprintable()
        and '"' not in path
        and not _NOT_WORK.search(path)
    )


#: What keeps a ``git diff`` or ``git log`` of the engine's own from starting a
#: program the repository's configuration names for showing a difference or
#: for turning a file into text.
_PLAIN = ("--no-ext-diff", "--no-textconv")


def examples(cwd: Path, *, trusted: bool | None = None) -> list[str]:
    """Messages to offer in the empty prompt before the first turn, from the project's git.

    Read from the working tree and the recent history, so they name the files
    the person has been working on: uncommitted changes to review, the branch
    to summarize, a file changed often lately to explain or to test. No model
    is asked, and nothing is spent. Empty outside a git repository, or where
    git says nothing useful: the client then shows its own examples.

    Before the folder is trusted git is asked for the name of the branch and
    nothing else. Comparing the files with what is committed puts their
    content through the filters the repository's configuration names, and
    reading the history can start what it names for checking a signature or
    for fetching what is missing: programs the folder chose. In a trusted
    folder both are read, and still no signature is checked and no program
    is started to show a difference.

    Args:
        cwd: The session's folder.
        trusted: Whether the folder is trusted. Left out, the person's own
            record of trusted folders says.
    """
    if not _git(cwd, "rev-parse", "--is-inside-work-tree").strip():
        return []
    if trusted is None:
        trusted = is_trusted(cwd)
    found: list[str] = []
    if trusted:
        # Paths as the session names them: from its folder, and only the files under it.
        changed = [
            path.strip()
            for path in _git(
                cwd, "diff", *_PLAIN, "--name-only", "--relative", "HEAD", "--"
            ).splitlines()
        ]
        changed = [path for path in changed if _shown(path)]
        if len(changed) == 1:
            found.append(f"review my changes to {changed[0]}")
        elif changed:
            found.append("review my uncommitted changes")
    branch = _git(cwd, "rev-parse", "--abbrev-ref", "HEAD").strip()
    if branch and branch not in ("HEAD", "main", "master", "trunk", "develop"):
        found.append("summarize what this branch changes")
    if not trusted:
        return found[:EXAMPLES]
    counts: dict[str, int] = {}
    log = _git(
        cwd,
        "log",
        f"-n{RECENT_COMMITS}",
        "--no-merges",
        "--no-show-signature",
        *_PLAIN,
        "--name-only",
        "--relative",
        "--format=",
    )
    for path in log.splitlines():
        path = path.strip()
        if _shown(path) and _CODE.search(path):
            counts[path] = counts.get(path, 0) + 1
    recent = sorted(counts, key=lambda path: -counts[path])
    code = [path for path in recent if not _TEST.search(path)]
    if code:
        found.append(f"explain how {code[0]} works")
    if len(code) > 1:
        found.append(f"add tests for {code[1]}")
    return found[:EXAMPLES]


# ------------------------------------------------------------ what it reads --


@dataclass(frozen=True)
class Exchange:
    """One turn: what the person sent, what the agent did, and its answer."""

    asked: str
    answer: str
    calls: tuple[str, ...] = ()


def _short(text: str, limit: int) -> str:
    """``text`` with its middle left out when it is longer than ``limit``.

    The end of an answer is kept whole more often than its start: a question
    or an offer to the person is usually last.
    """
    text = text.strip()
    if len(text) <= limit:
        return text
    head = limit // 3
    return f"{text[:head]}\n…\n{text[-(limit - head) :]}"


def _one_line(text: str, limit: int) -> str:
    line = " ".join(text.split())
    return line if len(line) <= limit else line[: limit - 1].rstrip() + "…"


def _exchange(exchange: Exchange) -> str:
    parts = [f"person: {_short(exchange.asked, ASKED_CHARS)}"]
    if exchange.calls:
        listed = "; ".join(_one_line(call, CALL_CHARS) for call in exchange.calls[-CALLS:])
        parts.append(f"agent's tool calls: {listed}")
    parts.append(f"agent: {_short(exchange.answer, ANSWER_CHARS)}")
    return "\n".join(parts)


def conversation(exchanges: Sequence[Exchange]) -> str:
    """The last exchanges as the model reads them, oldest first.

    The newest is always read; older ones only while the whole stays within
    :data:`CONVERSATION_CHARS`.
    """
    kept: list[str] = []
    room = CONVERSATION_CHARS
    for exchange in reversed(exchanges[-EXCHANGES:]):
        shown = _exchange(exchange)
        if kept and len(shown) > room:
            break
        kept.insert(0, shown)
        room -= len(shown)
    body = "\n\n".join(kept)
    return f"<conversation>\n{body}\n</conversation>\n\nThe person's next message:"


# --------------------------------------------------------- what is kept of it --


def _plain(text: str) -> str:
    """``text`` as compared with a guess: lower case, one space between words."""
    return " ".join(text.lower().split())


def _wide(text: str) -> bool:
    """Whether ``text`` is mostly in a script written without spaces (Chinese, Japanese)."""
    wide = sum(1 for ch in text if unicodedata.east_asian_width(ch) in ("W", "F"))
    return wide * 2 > len(text.replace(" ", ""))


def clean(reply: str) -> str | None:
    """The message in a model's reply, or ``None`` when the reply is not one to show.

    Kept: one line of 2 to 12 words (2 to 30 characters in a script without
    spaces), at most 100 characters, one sentence, no formatting. A single
    word only when it is a message a person types alone ("yes", "commit") or
    a slash command. Let go: the agent's voice, praise and thanks, a label,
    and a remark that there is nothing to suggest.
    """
    lines = [line.strip() for line in reply.strip().splitlines() if line.strip()]
    if len(lines) != 1:
        return None
    said = _LABEL.sub("", lines[0]).strip()
    if len(said) >= 2 and said[0] in _QUOTES and said[-1] in _QUOTES:
        said = said[1:-1].strip()
    said = said.rstrip(".").strip()
    if not said or len(said) > MAX_CHARS:
        return None
    if _NOT_THEIRS.match(said) or _PRAISE.match(said):
        return None
    if any(mark in said for mark in ("**", "`", "](", "\t")) or said[0] in "#-*":
        return None
    if re.search(r"[.!?;]\s+\S", said):
        return None  # more than one sentence
    if said.startswith("/"):
        return said if re.fullmatch(r"/[\w:-]+(?: .*)?", said) else None
    if _wide(said):
        return said if 2 <= len(said) <= MAX_WIDE_CHARS else None
    words = said.split()
    if len(words) > MAX_WORDS:
        return None
    if len(words) == 1 and words[0].lower().strip("!?,") not in _ONE_WORD:
        return None
    return said


# ------------------------------------------------------------------ the guess --


Spent = Callable[[dict[str, int], str], None]
Building = Callable[[str, Settings], Any]


async def _ask(built: Any, system: str, user: str, tokens: int) -> tuple[str, dict[str, int]]:
    """A built model's reply to one question, and what the call used."""
    brief = getattr(built, "brief", None)
    if callable(brief):
        said, usage = await brief(system, user, tokens)
        return str(said or ""), dict(usage or {})
    from locus.core.messages import Message

    response = await built.complete([Message.system(system), Message.user(user)], max_tokens=tokens)
    return str(response.message.content or ""), dict(response.usage or {})


def _used(usage: dict[str, int]) -> int:
    """The tokens a call's usage reports, read and written; 0 when it reports none."""
    counted = (
        "prompt_tokens",
        "completion_tokens",
        "cache_read_input_tokens",
        "cache_creation_input_tokens",
    )
    return sum(max(0, int(usage.get(key, 0) or 0)) for key in counted)


def _build(name: str, settings: Settings) -> Any:
    return models.build_model(name, settings, effort="low")


def _reasons(name: str) -> bool:
    """Whether ``name`` reasons before it answers, and so needs room for it."""
    try:
        return bool(models.effort_levels(name))
    except Exception:
        return False


class Suggester:
    """Guesses the next message of one session's person."""

    def __init__(
        self,
        settings: Settings,
        model: str,
        *,
        spent: Spent | None = None,
        building: Building | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._spent = spent
        self._building = building
        self._clock = clock
        #: The session's turns so far, as the model reads them; the newest last.
        self.exchanges: list[Exchange] = []
        #: Guesses made, how many of them were shown, and the tokens they took.
        self.made = 0
        self.shown = 0
        self.tokens = 0
        #: Guesses the person used, the ones left unused since the last used one,
        #: and the guess on the screen now.
        self.used = 0
        self.unused = 0
        self.offered = ""
        self._quiet = 0
        self.configure(settings, model)

    def configure(self, settings: Settings, model: str) -> None:
        """Start over on ``settings`` and the session's ``model``: no model chosen yet."""
        self._settings = settings
        self.config = Config.of(settings)
        self._candidates = candidates(model, settings, self.config)
        self._built: Any = None
        #: The model that guesses, once one has answered.
        self.model = ""
        #: Why nothing guesses, when models were tried and none could be set up.
        self.problem = ""
        self._failed = 0
        self._resting_until = 0.0

    @property
    def on(self) -> bool:
        """Whether a guess may be made: turned on, a model to try, none given up on,
        and tokens left to spend."""
        return (
            self.config.enabled
            and bool(self._candidates)
            and not self.problem
            and not self.spent_all
        )

    @property
    def guesser(self) -> str:
        """The model that guesses: the one that answered, else the first to be tried."""
        return self.model or (self._candidates[0] if self._candidates else "")

    @property
    def unchosen(self) -> bool:
        """Whether guesses are made without the person having chosen the model."""
        return self.config.by == NOBODY

    @property
    def spent_all(self) -> bool:
        """Whether the session has spent what it may on guesses."""
        return self.tokens >= self.config.max_tokens

    @property
    def resting(self) -> bool:
        return self._clock() < self._resting_until

    def status(self) -> str:
        """One line for ``/status``."""
        if self.config.refused:
            return "off in the settings"
        if not self.config.enabled:
            return "off: turned off with /suggest"
        if not self._candidates:
            # The session's provider has no small model to guess with.
            return "off: choose a model with /suggest"
        if self.problem:
            return f"off: {self.problem}"
        if self.spent_all:
            return f"off: this session spent its {self.config.max_tokens:,} tokens on guesses"
        if self.resting:
            return f"resting: {self.model or ', '.join(self._candidates)} did not answer"
        if not self.made:
            return (
                f"on, by {self.guesser}, no guess made yet · "
                f"up to {self.config.max_tokens:,} tokens"
            )
        who = f"{self.model} · " if self.model else ""
        spent = f"{self.tokens:,} of {self.config.max_tokens:,} tokens"
        fewer = f" · fewer: {self.unused} unused in a row" if self.fewer else ""
        return (
            f"on, {who}{self.made} guessed, {self.shown} shown, {self.used} used{fewer} · {spent}"
        )

    @property
    def fewer(self) -> bool:
        """Whether guesses went unused so often that fewer are made."""
        return self.unused >= FEWER_AFTER

    def answered(self, text: str) -> bool:
        """The person sent ``text``: count whether it used the guess on the screen.

        A message used it when it starts with it, edited after or not; a command
        counts neither way. Returns
        True when this makes guesses fewer, for the person to be told once.
        """
        offered, self.offered = self.offered, ""
        if not offered:
            return False
        if text.lstrip().startswith("/") and not offered.startswith("/"):
            return False  # a command is not an answer to the conversation
        if _plain(text).startswith(_plain(offered)):
            self.used += 1
            self.unused = 0
            self._quiet = 0
            return False
        self.unused += 1
        return self.unused == FEWER_AFTER

    def wanted(self) -> bool:
        """Whether this turn gets a guess: every turn, or one in :data:`FEWER_EVERY`
        once :data:`FEWER_AFTER` went unused in a row, until one is used."""
        if not self.fewer:
            return True
        self._quiet += 1
        if self._quiet < FEWER_EVERY:
            return False
        self._quiet = 0
        return True

    def remember(self, exchange: Exchange) -> None:
        """Keep a turn for the guesses after it."""
        self.exchanges = [*self.exchanges, exchange][-EXCHANGES:]

    async def guess(self) -> str | None:
        """The person's likely next message, or ``None``.

        Never raises for a model that fails: a guess that cannot be made is none.
        """
        if not self.on or self.resting or not self.exchanges:
            return None
        asked = conversation(self.exchanges)
        tried = [self.model] if self._built is not None else self._candidates
        unusable: list[str] = []
        for name in tried:
            try:
                built = self._built or (self._building or _build)(name, self._settings)
            except Exception as exc:
                log.debug("%s cannot guess the next message: %s", name, exc)
                unusable.append(f"{name}: {_one_line(str(exc), 120)}")
                continue
            try:
                reply = await asyncio.wait_for(self._ask(built, name, asked), self.config.timeout)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.debug("%s did not guess the next message: %s", name, exc or type(exc))
                continue
            self._built, self.model = built, name
            self._failed = 0
            self.made += 1
            guessed = clean(reply)
            if guessed is not None:
                self.shown += 1
            return guessed
        if self._built is None and unusable and len(unusable) == len(tried):
            # Not one of them can be set up: asking again would change nothing.
            self.problem = "; ".join(unusable)
            return None
        self._failed += 1
        if self._failed >= REST_AFTER:
            self._failed = 0
            self._resting_until = self._clock() + REST_SECONDS
        return None

    async def _ask(self, built: Any, name: str, asked: str) -> str:
        tokens = GUESS_TOKENS + (REASONING_ROOM if _reasons(name) else 0)
        try:
            said, usage = await _ask(built, SYSTEM, asked, tokens)
        except BaseException:
            # A request cut off may still be billed: it is counted as sent.
            self.tokens += (len(SYSTEM) + len(asked)) // CHARS_PER_TOKEN
            raise
        self.tokens += _used(usage) or (len(SYSTEM) + len(asked) + len(said)) // CHARS_PER_TOKEN
        if usage and self._spent is not None:
            try:
                self._spent(usage, name)
            except Exception:
                log.debug("the guess's tokens were not counted", exc_info=True)
        return said


__all__ = [
    "DISCLAIMER",
    "FEWER_AFTER",
    "FEWER_EVERY",
    "OFF",
    "SYSTEM",
    "TIMEOUT",
    "Config",
    "Exchange",
    "Suggester",
    "candidates",
    "clean",
    "conversation",
    "disclaimer",
    "examples",
    "keep_told",
    "save",
    "saved",
    "small_models",
    "told",
]
