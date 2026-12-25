# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A second, deliberately narrow reading of a shell command line.

The permission gate lets some command lines run without asking: lines that
only read, and lines an allow rule covers. Both depend on knowing every
command a line runs. The SDK's parser answers that for the gate, and a parser
that is wrong about one quoting rule hides a command behind an allowed one.

This module reads the line again, on its own, and only vouches for a small
grammar it fully understands:

- words, with single quotes, double quotes and backslashes;
- variables used as arguments (``$HOME``, ``${HOME}``);
- commands joined by ``;``, ``&&``, ``||``, ``|``, ``|&`` and newlines;
- comments, and redirections.

Anything else is named and reported, never guessed at:

``opaque``
    The line holds something outside that grammar, so not every command on it
    can be accounted for: ANSI-C quoting (``$'…'``), a here-document, a
    command, process or arithmetic substitution, backticks, a subshell or
    group, a shell keyword (``if``, ``for``, ``while``, ``case``,
    ``function`` …), a program named by an expansion or a pattern, a builtin
    that evaluates text or redefines commands (``eval``, ``source``,
    ``alias``, ``trap``), or an unbalanced quote.
``barred``
    Every command is accounted for, but the line does something that must not
    be approved automatically: it starts a command in the background, writes
    a file through a redirection, sets a variable in front of a command, or
    names a program by its path.

A line that is neither is :attr:`Line.plain`. The gate approves a line
automatically only when it is plain *and* the SDK's parser found the same
words (:func:`agrees`).

Whatever the line is, :attr:`Line.candidates` lists every command the scan
could find, keywords and assignments taken off the front and the program
reduced to its bare name, so that deny and ask rules are tested against
``touch x`` whether it was written ``/usr/bin/touch x``, ``then touch x`` or
on the line after a here-document.

A line longer than :data:`MAX_LINE` is not read at all.

Whether a plain line only reads is asked of each command on it
(:func:`reads`, :func:`harmless`, and :func:`reads_only` for the whole line).
A command's arguments are read as the words the program will be handed, and
the shell rewrites some words first: a variable becomes its value, a
file-name pattern the files it matches, a brace group one word for each part.
The scan marks such a word (:class:`Unsettled`). A program that only reads
whatever it is handed (``ls``, ``cat``, ``grep``) takes them. A program whose
arguments decide whether it reads (``find``, ``sort``, ``git``) is not
vouched for with one: when the reader is not sure, the line asks.
"""

from locus_code.engine.shellguard.harmless import _HARMLESS, _VERSIONED, harmless, reads_only
from locus_code.engine.shellguard.reading import MAX_LINE, Line, Unsettled
from locus_code.engine.shellguard.readonly import reads
from locus_code.engine.shellguard.scan import agrees, inspect

__all__ = [
    "MAX_LINE",
    "_HARMLESS",
    "_VERSIONED",
    "Line",
    "Unsettled",
    "agrees",
    "harmless",
    "inspect",
    "reads",
    "reads_only",
]
