# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The decision: allow, ask or deny, from the mode, the rules and the call."""

from __future__ import annotations

from typing import TYPE_CHECKING

from locus.harness import KIND_EXEC, KIND_NETWORK, KIND_READ, KIND_WRITE

from locus_code.engine import render
from locus_code.engine.permissions.base import (
    ACTS_AS_THE_PERSON,
    AUTO_MODE,
    DISCARDS_WORK,
    HIDES_TEXT,
    KIND_MEDIA,
    KIND_NOTE,
    KIND_SERVER,
    NAMES_SIGN_INS,
    OWN_TOOLS,
    RUNS_LATER,
    RUNS_OUTSIDE,
    UNCONFINED_PROGRAM,
    Decision,
    Pending,
    _rule_text,
)
from locus_code.engine.permissions.rulesets import _strictest
from locus_code.engine.permissions.shell import _read, line_of
from locus_code.engine.views import (
    BYPASS,
)

if TYPE_CHECKING:
    from locus_code.engine.permissions.core import PermissionGate


def decide(self: PermissionGate, call: Pending) -> Decision:
    """What happens to ``call``. Asks nobody, records nothing."""
    call = self._weighed(call)
    if "exec:never" in call.tags:
        why = ", ".join(call.reasons) or "it is on the never-run list"
        return Decision("deny", f"this command is never run ({why})", by="floor")
    line = line_of(call)
    reading = None if line is None else _read(line, self.language)
    if reading is None:
        match = self._match(self._views, call)
    elif call.tool == "bash":
        match = self._bash_limit(reading)
    else:
        # Text typed into a background command: a deny or ask rule for the
        # tool itself, and the rules for commands read against the text. The
        # strictest holds. An allow rule is weighed with the rest of the line.
        match = _strictest((self._match(self._views, call), self._bash_limit(reading)))
    if match is not None and match.outcome == "deny":
        return Decision("deny", "a permission rule denies it", _rule_text(match), by="rule")
    if call.tool in OWN_TOOLS:
        return Decision("allow", "the agent's own bookkeeping")
    unsafe = self._unsafe_target(call)
    if unsafe is not None:
        return unsafe
    hidden = ", ".join(render.hidden_characters(line or "")) if HIDES_TEXT in call.tags else ""
    if hidden and call.tool == "bash":
        # What the person is shown of the line could be less than what the
        # shell is given. A shell can produce any character from an escape,
        # so the line is refused in every mode and written again without it.
        return Decision(
            "deny",
            f"the command holds characters a terminal does not show as written ({hidden})",
            by="guard",
            say=(
                "Refused: the command holds characters a terminal does not show as written "
                f"({hidden}), so a person could not read all of what would run. Nothing was "
                "run. Write the command without them: end each line with a plain newline, "
                "and where a program needs such a character let the shell produce it, for "
                "example with printf '\\r'."
            ),
        )
    if self.mode == "plan" and call.kind in (KIND_WRITE, KIND_EXEC, KIND_MEDIA):
        return Decision("deny", "plan mode is on", by="plan")
    if RUNS_OUTSIDE in call.tags and call.tool == "write_stdin":
        # The command was let out by the person, for what it was then. What
        # is typed into it now is theirs to allow as well, each time.
        return Decision(
            "ask", "it is typed into a command that runs outside the sandbox", by="guard"
        )
    if RUNS_OUTSIDE in call.tags:
        # No mode, rule or hook answers for the person here, the bypass
        # mode included: the sandbox is what makes not asking safe.
        box = self.box
        if box is None or not box.policy.allow_unsandboxed:
            return Decision(
                "deny",
                "running outside the sandbox is turned off in the settings",
                by="sandbox",
                say=(
                    "Refused: the settings do not let a command run outside the sandbox. "
                    "Run it without unsandboxed, do it another way, or tell the user "
                    "what the sandbox stopped."
                ),
            )
        return Decision("ask", "it would run outside the sandbox", by="guard")
    if NAMES_SIGN_INS in call.tags:
        # The file tools refuse these places in every mode. A command is
        # the person's to allow, and only theirs: no mode, rule or hook
        # answers for them, and what it prints is scrubbed all the same.
        return Decision("ask", "it names where your sign-ins are stored", by="guard")
    if hidden:
        # Text typed into a background command cannot be written another
        # way, so it is the person's to allow, with the characters named.
        return Decision(
            "ask",
            f"the text holds characters a terminal does not show as written ({hidden})",
            by="guard",
        )
    if match is not None and match.outcome == "ask":
        return Decision("ask", "a permission rule asks for it", _rule_text(match), by="rule")
    hooked = call.hooked or self._hooked.get(self._hook_key(call.tool, call.arguments))
    if hooked is not None:
        # A hook is the person's own program speaking: its "ask" is a rule
        # to ask, and its "allow" is their answer given in advance.
        said, why = hooked
        return Decision(
            "ask" if said == "ask" else "allow",
            why or f"a hook said {said}",
            by="rule" if said == "ask" else "hook",
        )
    if reading is not None:
        return self._bash_rest(call, reading)
    if match is not None and match.outcome == "allow":
        return Decision("allow", "a permission rule allows it", _rule_text(match), by="rule")
    session = self._match(self._session, call)
    if session is not None and session.outcome == "allow":
        return Decision(
            "allow", "allowed earlier in this session", _rule_text(session), by="session"
        )
    if ACTS_AS_THE_PERSON in call.tags:
        # No mode answers for the person here: only they do, or a rule of theirs.
        return Decision("ask", "it acts in your own browser, signed in as you", by="guard")
    if self.mode == BYPASS:
        # The person took the questions away themselves. What refuses
        # (the never-run list, their deny rules, their hooks) has been
        # heard above; so have their own ask rules.
        return self._mode_default(call)
    if DISCARDS_WORK in call.tags:
        return Decision("ask", "it throws away work that is kept nowhere else", by="guard")
    if RUNS_LATER in call.tags:
        what = self._runs_later(call)
        named = f" ({what})" if what else ""
        return Decision(
            "ask", f"it changes a file that decides what is run later{named}", by="guard"
        )
    if UNCONFINED_PROGRAM in call.tags:
        return Decision(
            "ask", "it is a program that runs outside a sandbox, like a command", by="guard"
        )
    return self._mode_default(call)


def _mode_default(self: PermissionGate, call: Pending) -> Decision:
    if call.kind == KIND_READ:
        return Decision("allow", "reads run")
    if call.kind == KIND_NOTE and self.mode != BYPASS:
        # Automatic mode does not answer here: the note would be read by
        # sessions in other projects, long after this one.
        return Decision("ask", "keeps a note that every later session reads, in every project")
    if self.mode == "auto":
        return Decision("allow", AUTO_MODE)
    if self.mode == BYPASS:
        return Decision("allow", "the bypass-permissions mode")
    if call.kind == KIND_WRITE:
        if self.mode == "accept-edits":
            return Decision("allow", "the mode accepts edits")
        return Decision("ask", "changes a file")
    if call.kind == KIND_EXEC:
        return Decision("ask", "runs a command")
    if call.kind == KIND_NETWORK:
        return Decision("ask", "fetches from the network")
    if call.kind == KIND_SERVER:
        return Decision("ask", "starts a language server in this project")
    if call.kind == KIND_MEDIA:
        return Decision("ask", "a media model makes it, billed to your account")
    return Decision("ask", "runs a tool that was not reviewed")
