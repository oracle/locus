# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The gate every tool call passes: mode, rules, and the person.

One :class:`PermissionGate` per session. It wraps each tool once, when the
toolset is built, so there is no path from the model to a tool body that does
not go through :meth:`PermissionGate._call`.

A call is decided in this order, first match wins:

1. **The floor.** A command the SDK classifies as never-run (a recursive
   delete of the root, a download piped into a shell) is refused in every
   mode, whatever the rules say.
2. **A deny rule** refuses.
3. **The agent's own bookkeeping** runs: its task list, reading or stopping a
   command it started.
4. **A target the file tools cannot handle** is refused: a named pipe, a
   socket or a device, which could block for ever, and a change to a file
   that is not UTF-8 text, which the tool would damage.
5. **Plan mode** refuses anything that changes a file or runs a command.
6. **A command the person alone can allow** asks, in every mode: one that
   asks out of the sandbox, a line typed into a background command that was
   let out of it, and one that names where the sign-ins are stored with no
   sandbox to keep it from them (:mod:`.signins`). No rule or hook answers,
   and "don't ask again" is not offered.
7. **An ask rule** asks, in every mode.
8. **An allow rule**, from the settings files or added during the session
   with "don't ask again", runs the call.
9. **A call no mode answers for** asks, in every mode but the one that takes
   the questions away, and "don't ask again" is not offered: one that throws
   away work kept nowhere else, a program run outside a sandbox, and a file
   tool's change to a file that decides what is run later (:mod:`.later`).
10. **The mode's default** for the kind of action: reads run; file changes
    ask unless the mode accepts edits; commands and fetches ask unless the
    mode is ``auto``; a note kept for every project asks unless the mode
    takes the questions away.

Asking means a :class:`~locus_code.engine.views.PermissionRequest` to the
host, with the diff or the command. Every decision, with who made it, is
recorded on the session's hash-chained audit trail through
:func:`locus.control.admit`.

Shell command lines
-------------------

A line runs without a question only when every command on it is accounted
for. :mod:`locus_code.engine.shellguard` reads the line a second time,
independently of the SDK's parser, and the gate holds to this:

- **Read-only.** A line counts as a read only if the second reading finds
  it *plain* (words, quotes, variables as arguments, ``;`` ``&&`` ``||``
  ``|``, harmless redirections: nothing else), both readings found the same
  words, the SDK tagged nothing on it (no network, nothing deleted, not in
  the background), and every command on it is one of two kinds. Either a
  program on the read-only list by its exact name, which the engine and the
  SDK both find used to read (not ``sort -o``, ``sed -i``, ``file -C``,
  ``git -c …``). Or a command :func:`shellguard.harmless` knows changes
  nothing and starts nothing: ``echo`` and ``printf`` (unless they print a
  variable that may hold a secret), ``cd``, ``test``, a filter such as
  ``tr``, a checksum, ``git tag --list``, a tool asked for its
  ``--version``. Anything else is a command: default mode asks, plan mode
  refuses.
- **Allow rules.** A pattern rule (``Bash(npm test:*)``, ``Bash(npm run *)``)
  approves plain lines only, on which every command matches. A line that is
  not plain (a here-document, a substitution, ANSI-C quoting, a keyword or a
  group, ``&``, a redirection that writes, ``NAME=value`` in front of a
  command, a program given by path) is approved only by ``Bash`` with no
  pattern, or by a rule that spells out the whole line, which is what "don't
  ask again" saves for such a line.
- **Deny and ask rules** are tested against the line as the SDK reads it and
  against every command the second reading finds, each reduced to its bare
  program name: after ``then`` and ``do``, inside substitutions, after a
  here-document, behind ``env`` and ``nice``, as ``/usr/bin/touch``. The
  strictest answer holds.
- **What cannot be read is not waved through.** If the line holds something
  outside the plain grammar, so that a command could be hidden on it, and
  any deny or ask rule for ``Bash`` exists, the line asks (plan mode
  refuses) unless a rule spells out that exact line. This holds in ``auto``
  mode too.
- **Length.** A line longer than :data:`shellguard.MAX_LINE` characters is
  not parsed at all. It asks in every mode, plan mode refuses it, only a
  hook's answer or the person's can run it, and "don't ask again" is not
  offered.
- **Text typed into a background command.** What ``write_stdin`` writes is
  read as a command line as well, since a shell may be what reads it. The
  never-run list and the deny, ask and allow rules for ``Bash`` hold for the
  text. It is never a read, the sandbox answers for nothing (the line runs
  wherever the background command was started), and "don't ask again" is
  not offered.

Paths
-----

A path rule is tested against the path as given, against the file it really
is once symbolic links are followed, and, on a volume that ignores case,
against both with case set aside. A deny wins over an ask, and an allow holds
only if it holds for every one of those names. A ``Read`` rule that denies or
asks about a file also covers changing it, because a change is shown as a
diff of its text, and ``grep`` leaves out the lines of files such a rule
covers.
"""

from locus_code.engine.permissions.base import (
    ACTS_AS_THE_PERSON,
    DISCARDS_WORK,
    FILE_TOOLS,
    IN_BACKGROUND,
    KIND_MEDIA,
    KIND_NOTE,
    KIND_SERVER,
    NAMES_SIGN_INS,
    RUNS_OUTSIDE,
    STOPPED_REFUSAL,
    UNCONFINED_PROGRAM,
    Pending,
    plan_view,
)
from locus_code.engine.permissions.core import PermissionGate
from locus_code.engine.permissions.rulesets import rules_from_settings
from locus_code.engine.permissions.shell import always_rule_for_command
from locus_code.engine.permissions.targets import GREP_NOTE

__all__ = [
    "ACTS_AS_THE_PERSON",
    "DISCARDS_WORK",
    "FILE_TOOLS",
    "GREP_NOTE",
    "IN_BACKGROUND",
    "KIND_MEDIA",
    "KIND_NOTE",
    "KIND_SERVER",
    "NAMES_SIGN_INS",
    "RUNS_OUTSIDE",
    "STOPPED_REFUSAL",
    "UNCONFINED_PROGRAM",
    "Pending",
    "PermissionGate",
    "always_rule_for_command",
    "plan_view",
    "rules_from_settings",
]
