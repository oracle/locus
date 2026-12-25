# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The sandbox for commands: what the settings mean, and what the system then refuses.

The first half reads the policy, the profile and the proxy without starting
anything outside this process. The second half runs harmless commands
(``echo``, ``cat``, ``mv``, a Python one-liner) through the real macOS
sandbox, in made-up folders, and is skipped where that sandbox is missing.
Nothing here reaches a host other than a test server on this machine.
"""

from __future__ import annotations

import dataclasses
import http.server
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from locus_code.engine import netproxy, sandbox
from locus_code.engine.sandbox import Found, Network, Policy, Sandbox, SandboxError

pytestmark = pytest.mark.skipif(
    sys.platform == "win32",
    reason=(
        "the sandbox for commands is built on Seatbelt (macOS) and bubblewrap (Linux): "
        "there is none on Windows, so its policy, its profile and its proxy have nothing to hold"
    ),
)

# ------------------------------------------------------------------ places --


@dataclasses.dataclass
class Place:
    """A made-up machine: a person's home, a project, and one temp folder."""

    base: Path
    person: Path
    locus: Path
    project: Path
    scratch: Path

    def policy(self, raw: object = True) -> Policy:
        return Policy.from_settings(raw, home=self.locus, user_home=self.person)


def repository(root: Path) -> None:
    """Enough of a git folder for the layout to find one."""
    (root / ".git" / "hooks").mkdir(parents=True)
    (root / ".git" / "config").write_text("[core]\n\tbare = false\n", encoding="utf-8")
    (root / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")


@pytest.fixture
def place(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Place:
    base = Path(os.path.realpath(tmp_path))
    person = base / "person"
    (person / ".ssh").mkdir(parents=True)
    (person / ".ssh" / "id_made_up").write_text("a made-up key\n", encoding="utf-8")
    locus = base / "locus-home"
    locus.mkdir()
    project = base / "project"
    project.mkdir()
    repository(project)
    (project / ".locus").mkdir()
    (project / ".locus" / "settings.json").write_text("{}\n", encoding="utf-8")
    (project / "README.md").write_text("hello\n", encoding="utf-8")
    scratch = base / "scratch"
    scratch.mkdir()
    # The tests themselves live in the machine's temp folder, which a
    # sandboxed command may write. Here one folder stands in for it, so the
    # rest of ``base`` is outside.
    monkeypatch.setattr(sandbox.policy, "_temp_folders", lambda: [scratch])
    return Place(base=base, person=person, locus=locus, project=project, scratch=scratch)


@pytest.fixture
def forget() -> Iterator[None]:
    """Forget what was found out about this machine, and put it back afterwards."""
    kept = dict(sandbox._found)
    sandbox._found.clear()
    yield
    sandbox._found.clear()
    sandbox._found.update(kept)


# ---------------------------------------------------------------- settings --


def test_off_unless_the_settings_turn_it_on(place: Place) -> None:
    for raw in (None, False):
        policy = place.policy(raw)
        assert not policy.enabled
        assert policy.problems == ()
    on = place.policy(True)
    assert on.enabled
    assert on.network == Network(mode="none")
    assert on.local is False
    assert on.allow_unsandboxed


def test_every_option_is_read(place: Place) -> None:
    policy = place.policy(
        {
            "enabled": True,
            "network": {"allow": ["PyPI.org.", "*.github.com", "[::1]"]},
            "local": [3000, 5432, 3000],
            "allowWrite": ["~/.cache/uv", "build-output"],
            "denyRead": "~/notes",
            "allowRead": ["~/.ssh/known_hosts"],
            "excluded": ["docker", "git  push", "docker"],
            "allowUnsandboxed": False,
        }
    )
    assert policy.problems == ()
    assert policy.enabled
    assert policy.network == Network(mode="hosts", hosts=("pypi.org", "*.github.com", "::1"))
    assert policy.local == (3000, 5432)
    assert policy.allow_write == ("~/.cache/uv", "build-output")
    assert policy.deny_read == ("~/notes",)
    assert policy.allow_read == ("~/.ssh/known_hosts",)
    assert policy.excluded == (("docker",), ("git", "push"))
    assert not policy.allow_unsandboxed
    assert place.policy({"enabled": True, "network": True}).network == Network(mode="all")
    assert place.policy({"enabled": True, "local": True}).local is True


@pytest.mark.parametrize(
    ("raw", "said"),
    [
        ("yes", "sandbox: expected true, false or a set of options"),
        ({"enabled": "yes"}, "sandbox.enabled: expected true or false"),
        ({"enabled": True, "network": "open"}, "sandbox.network: expected true, false or"),
        ({"enabled": True, "network": {"allow": 7}}, "sandbox.network.allow: expected a list"),
        ({"enabled": True, "network": {"allow": ["a b"]}}, "'a b' is not a host name"),
        ({"enabled": True, "network": {"deny": []}}, "sandbox.network.deny: not an option"),
        ({"enabled": True, "local": "all"}, "sandbox.local: expected true, false or a list"),
        ({"enabled": True, "local": [0]}, "sandbox.local: expected true, false or a list"),
        ({"enabled": True, "allowWrite": 3}, "sandbox.allowWrite: expected a list"),
        ({"enabled": True, "excluded": ["docker", 3]}, "sandbox.excluded: every entry is"),
        ({"enabled": True, "allowUnsandboxed": 1}, "sandbox.allowUnsandboxed: expected true"),
        ({"enabled": True, "writable": ["/"]}, "sandbox.writable: not an option"),
    ],
)
def test_what_is_not_understood_is_named_and_left_closed(
    place: Place, raw: object, said: str
) -> None:
    policy = place.policy(raw)
    assert any(said in problem for problem in policy.problems), policy.problems
    # Never more open than the defaults.
    assert policy.network.mode in ("none", "hosts")
    assert policy.network.hosts in ((), ("docker",))
    assert policy.local is False
    assert policy.allow_write == ()
    assert policy.allow_unsandboxed is True


@pytest.mark.parametrize(
    ("line", "outside"),
    [
        ("docker ps", True),
        ("docker ps 2>&1", True),
        ("git push origin main", True),
        ("docker ps; docker images", True),
        ("git pull", False),
        ("docker ps > out.txt", False),
        ("docker ps; rm notes.txt", False),
        ("cd sub && docker ps", False),
        ("env docker ps", False),
        ("sudo docker ps", False),
        ("/usr/local/bin/docker ps", False),
        ("DOCKER_HOST=elsewhere docker ps", False),
        ("docker $(echo ps)", False),
        ("docker ps | cat", False),
        ("docker ps &", False),
        ("", False),
    ],
)
def test_only_a_line_of_excluded_commands_runs_outside(
    place: Place, line: str, outside: bool
) -> None:
    policy = place.policy({"enabled": True, "excluded": ["docker", "git push"]})
    assert policy.is_excluded(line) is outside
    assert place.policy(True).is_excluded("docker ps") is False


# ------------------------------------------------------------------ layout --


def test_the_layout_of_a_project(place: Place) -> None:
    layout = place.policy({"enabled": True, "allowWrite": ["~/cache"]}).layout(place.project)
    assert layout.root == place.project
    assert layout.writable == (place.project, place.scratch, place.person / "cache")
    for name in (".locus/settings.json", ".locus/settings.local.json"):
        assert place.project / name in layout.protected
    for name in ("hooks", "config", "config.worktree"):
        assert place.project / ".git" / name in layout.protected
    assert place.project / ".git" in layout.pinned
    assert place.project / ".locus" in layout.pinned
    assert place.person / ".ssh" in layout.unreadable
    assert place.locus / "credentials.json" in layout.unreadable
    assert place.locus / "mcp-tokens" in layout.unreadable
    assert place.locus in layout.never
    assert place.person / ".zshrc" in layout.never


def test_what_the_layout_says_about_a_path(place: Place) -> None:
    layout = place.policy().layout(place.project)
    assert layout.blocks_write(place.project / "src" / "new.py") is None
    assert layout.blocks_write(place.scratch / "x") is None
    assert "outside the project" in str(layout.blocks_write(place.base / "elsewhere.txt"))
    assert "never lets a command change" in str(
        layout.blocks_write(place.project / ".git" / "hooks" / "pre-commit")
    )
    assert "never lets a command change" in str(
        layout.blocks_write(place.project / ".locus" / "settings.json")
    )
    assert "holds files" in str(layout.blocks_write(place.project / ".git"))
    # The hooks and the configuration of a repository in a subfolder, in any case.
    nested = place.project / "vendor" / "lib" / ".GIT" / "Hooks" / "pre-commit"
    assert "never lets a command change" in str(layout.blocks_write(nested))
    # A branch may be called config: that is a file of another kind.
    assert (
        layout.blocks_write(place.project / ".git" / "refs" / "heads" / "feat" / "config") is None
    )
    assert layout.blocks_read(place.person / ".ssh" / "id_made_up")
    assert layout.blocks_read(place.locus / "credentials.json")
    assert layout.blocks_read(place.locus / "mcp-tokens" / "tracker-0123456789abcdef.json")
    assert not layout.blocks_read(place.project / "README.md")


def test_reading_can_be_closed_and_opened_again(place: Place) -> None:
    policy = place.policy(
        {"enabled": True, "denyRead": ["~/notes"], "allowRead": ["~/.ssh/known_hosts"]}
    )
    layout = policy.layout(place.project)
    assert layout.blocks_read(place.person / "notes" / "diary.md")
    assert not layout.blocks_read(place.person / ".ssh" / "known_hosts")
    assert layout.blocks_read(place.person / ".ssh" / "id_made_up")


def test_a_project_without_a_repository_cannot_be_given_one(place: Place) -> None:
    bare = place.base / "bare"
    bare.mkdir()
    layout = place.policy().layout(bare)
    assert bare / ".git" in layout.pinned
    assert bare / ".git" / "hooks" in layout.protected
    assert "never" in str(layout.blocks_write(bare / ".git" / "hooks" / "x"))


def test_a_project_below_the_repository_cannot_be_given_one_of_its_own(place: Place) -> None:
    package = place.project / "packages" / "one"
    package.mkdir(parents=True)
    layout = place.policy().layout(package)
    # The repository above is found, and writing its git folder is what a commit does.
    assert place.project / ".git" in layout.writable
    assert place.project / ".git" / "hooks" in layout.protected
    assert package / ".git" in layout.pinned
    assert package / ".git" / "hooks" in layout.protected


def test_a_worktree_keeps_the_file_that_names_its_git_folder(place: Place) -> None:
    shared = place.project / ".git"
    own = shared / "worktrees" / "side"
    own.mkdir(parents=True)
    (own / "commondir").write_text("../..\n", encoding="utf-8")
    side = place.base / "side"
    side.mkdir()
    (own / "gitdir").write_text(f"{side}/.git\n", encoding="utf-8")
    (side / ".git").write_text(f"gitdir: {own}\n", encoding="utf-8")

    layout = place.policy().layout(side)
    assert side / ".git" in layout.protected
    assert shared in layout.writable
    assert shared / "hooks" in layout.protected
    assert own / "config.worktree" in layout.protected
    assert "never" in str(layout.blocks_write(side / ".git"))


def test_hooks_kept_in_another_folder_are_held_too(place: Place) -> None:
    (place.project / ".git" / "config").write_text(
        "[core]\n\thooksPath = tools/hooks\n", encoding="utf-8"
    )
    layout = place.policy().layout(place.project)
    assert place.project / "tools" / "hooks" in layout.protected


def test_the_folders_above_are_held_when_a_command_could_rename_them(
    place: Place, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Held by nothing while the folder above the project is not writable.
    assert place.project not in place.policy().layout(place.project).pinned

    deep = place.scratch / "one" / "two" / "project"
    deep.mkdir(parents=True)
    repository(deep)
    layout = place.policy().layout(deep)
    for folder in (deep, deep.parent, deep.parent.parent):
        assert folder in layout.pinned, folder
    # The temp folder itself has nothing writable above it to be renamed from.
    assert place.scratch not in layout.pinned

    # The same when the settings open the folder above.
    opened = place.policy({"enabled": True, "allowWrite": [str(place.base)]}).layout(place.project)
    assert place.project in opened.pinned


def test_a_project_inside_a_closed_folder_is_still_the_project(place: Place) -> None:
    inside = place.person / ".ssh" / "project"
    inside.mkdir()
    layout = place.policy().layout(inside)
    assert inside in layout.kept
    assert inside in layout.readable
    assert not layout.blocks_read(inside / "notes.md")
    assert layout.blocks_write(inside / "notes.md") is None
    assert layout.blocks_read(place.person / ".ssh" / "id_made_up")


def test_the_policy_in_words(place: Place) -> None:
    policy = place.policy(
        {
            "enabled": True,
            "network": {"allow": ["pypi.org"]},
            "excluded": ["docker"],
            "allowUnsandboxed": False,
            "nonsense": 1,
        }
    )
    text = policy.describe(place.project, sandbox.MAC)
    assert "Commands run in the macOS sandbox." in text
    assert "They can write in the project folder and the temp folders." in text
    assert ".git/hooks" in text
    assert "~/.ssh" in text
    assert "The network reaches only pypi.org." in text
    assert "Run outside the sandbox: docker." in text
    assert "No command can ask to run outside the sandbox." in text
    assert "Not understood in the settings: sandbox.nonsense: not an option." in text
    assert "you are asked each time" in place.policy().describe(place.project)
    assert "No network." in place.policy().describe(place.project)


# ----------------------------------------------------------- macOS profile --


def test_the_profile_closes_everything_then_opens_the_project(place: Place) -> None:
    policy = place.policy()
    profile = sandbox.mac_profile(policy, policy.layout(place.project))
    lines = profile.splitlines()
    assert lines[0] == "(version 1)"
    closed = lines.index('(deny file-write* (subpath "/"))')
    opened = next(at for at, line in enumerate(lines) if line.startswith("(allow file-write* "))
    assert closed < opened
    assert f'(subpath "{place.project}")' in lines[opened]
    assert f'(subpath "{place.scratch}")' in lines[opened]
    # What is closed again comes after what was opened: the later rule wins.
    held = next(at for at, line in enumerate(lines) if "[hH][oO][oO][kK][sS]" in line)
    assert held > opened
    assert f'(subpath "{place.person / ".ssh"}")' in profile
    assert "(deny file-read* " in profile
    assert "(deny mach-lookup)" in profile
    assert "(deny appleevent-send)" in profile
    assert "(allow signal (target same-sandbox))" in profile
    # No program is let out of the sandbox: not top, which can signal any
    # process, and not ps, which shows what other processes were started with.
    assert "no-sandbox" not in profile
    assert "/usr/bin/top" not in profile
    assert "/bin/ps" not in profile


def test_the_profile_holds_names_in_any_case_and_any_alphabet(place: Place) -> None:
    odd = place.base / "Büro one" / "project"
    odd.mkdir(parents=True)
    repository(odd)
    policy = place.policy()
    profile = sandbox.mac_profile(policy, policy.layout(odd))
    # A letter of ASCII in both cases; one outside it, and so of several bytes, as it is.
    assert "[bB]ü[rR][oO][ ][oO][nN][eE]/[pP][rR][oO][jJ][eE][cC][tT]" in profile
    assert (
        "[.][lL][oO][cC][uU][sS]/[sS][eE][tT][tT][iI][nN][gG][sS][.][jJ][sS][oO][nN](/|$)"
        in profile
    )
    # Any git folder in the project, not only its own: closed as a whole, and
    # the hooks in it under any spelling.
    assert "/(.*/)?[.][gG][iI][tT](/|$)" in profile
    assert "/(.*/)?[.][gG][iI][tT]/(" in profile
    assert "([hH][oO][oO][kK][sS]|[cC][oO][nN][fF][iI][gG]|" in profile


def test_a_project_folder_with_a_quote_in_its_name_is_still_held_by_a_pattern(
    place: Place,
) -> None:
    odd = place.base / 'a "quoted" name'
    odd.mkdir()
    repository(odd)
    policy = place.policy()
    profile = sandbox.mac_profile(policy, policy.layout(odd))
    # Any one character stands for the quote, so the rule is still the
    # project's own and still in any case.
    name = "[aA][ ][^/][qQ][uU][oO][tT][eE][dD][^/][ ][nN][aA][mM][eE]"
    assert f"{name}/(.*/)?[.][gG][iI][tT]/(" in profile
    assert f"{name}/[.][gG][iI][tT](/|$)" in profile
    assert f"{name}/[.][lL][oO][cC][uU][sS]/[sS][eE][tT][tT][iI][nN][gG][sS][.]" in profile
    assert '(regex #"/' not in profile


def test_a_folder_that_is_not_there_yet_cannot_be_put_there(place: Place) -> None:
    bare = place.base / "bare"
    bare.mkdir()
    policy = place.policy()
    profile = sandbox.mac_profile(policy, policy.layout(bare))
    assert "(deny file-write-unlink " in profile
    lines = profile.splitlines()
    created = [line for line in lines if line.startswith("(deny file-write-create (")]
    assert len(created) == 1
    assert "[.][gG][iI][tT]$" in created[0]
    assert "[.][lL][oO][cC][uU][sS]$" in created[0]


def test_the_network_rules_of_the_profile(place: Place) -> None:
    def profile(raw: dict[str, Any], port: int | None = None) -> str:
        policy = place.policy({"enabled": True, **raw})
        return sandbox.mac_profile(policy, policy.layout(place.project), proxy_port=port)

    closed = profile({})
    assert "(deny network*)" in closed
    assert "allow network" not in closed

    listed = profile({"network": {"allow": ["pypi.org"]}}, port=40123)
    assert "(deny network*)" in listed
    assert '(allow network-outbound (remote ip "localhost:40123"))' in listed
    assert listed.count("allow network") == 1
    # Without a proxy to go through, a list of hosts opens nothing.
    assert "allow network" not in profile({"network": {"allow": ["pypi.org"]}})

    opened = profile({"network": True})
    assert "(deny network*)" not in opened
    assert '(deny network-outbound (remote ip "localhost:*"))' in opened
    assert "(deny network-outbound (remote unix-socket))" in opened
    assert "(deny network-bind)" in opened

    ports = profile({"local": [3000]})
    assert '(allow network-outbound (remote ip "localhost:3000"))' in ports
    assert '(allow network-bind (local ip "localhost:3000"))' in ports
    assert 'localhost:*"' not in ports
    assert '(allow network-outbound (remote ip "localhost:*"))' in profile({"local": True})


# ------------------------------------------------------- Linux command line --


def test_the_bubblewrap_command_line(place: Place, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    deep = place.scratch / "one" / "project"
    deep.mkdir(parents=True)
    repository(deep)
    policy = place.policy()
    arguments = sandbox.linux_arguments(
        policy, policy.layout(deep), bwrap="/usr/bin/bwrap", cwd=deep
    )
    assert arguments[0] == "/usr/bin/bwrap"
    assert arguments[-3:] == ["--chdir", str(deep), "--"]
    for flag in ("--die-with-parent", "--new-session", "--unshare-pid", "--unshare-net"):
        assert flag in arguments
    start = arguments.index("--ro-bind")
    assert arguments[start : start + 3] == ["--ro-bind", "/", "/"]

    def mounts(kind: str) -> list[str]:
        return [
            arguments[at + 1]
            for at, word in enumerate(arguments)
            if word == kind and arguments[at + 1] == arguments[at + 2]
        ]

    # From the outside in, so that the project is a mount of its own and stays one.
    writable = mounts("--bind")
    assert writable[:3] == [str(place.scratch), str(deep.parent), str(deep)]
    closed = mounts("--ro-bind")
    assert str(deep / ".git" / "hooks") in closed
    assert str(deep / ".git" / "config") in closed
    assert arguments.index(str(deep / ".git" / "hooks")) > arguments.index(str(deep))
    hidden = [arguments[at + 1] for at, word in enumerate(arguments) if word == "--tmpfs"]
    assert str(place.person / ".ssh") in hidden
    # What is protected and not there yet is held in place: a file by an empty
    # file, a folder by an empty folder that cannot be written.
    assert sandbox.absent(policy.layout(deep)) == [
        (deep / ".git" / "config.worktree", False),
        (deep / ".git" / "info", True),
        (deep / ".locus", True),
    ]
    assert str(deep / ".locus") in hidden
    shut = [arguments[at + 1] for at, word in enumerate(arguments) if word == "--remount-ro"]
    assert shut == [str(deep / ".git" / "info"), str(deep / ".locus")]
    held = arguments.index(str(deep / ".git" / "config.worktree"))
    assert arguments[held - 2 : held] == ["--ro-bind", str(place.locus / "sandbox" / "empty")]

    opened = place.policy({"enabled": True, "network": True})
    assert "--unshare-net" not in sandbox.linux_arguments(
        opened, opened.layout(deep), bwrap="/usr/bin/bwrap", cwd=deep
    )


@pytest.mark.skipif(getattr(os, "geteuid", lambda: 1)() == 0, reason="no folder is closed to root")
def test_a_folder_that_cannot_be_looked_into_does_not_stop_the_sandbox(
    place: Place, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A system keeps the socket of a service in a folder of its own, closed to
    # everybody else: asking whether the socket is there is refused.
    closed = place.base / "service"
    closed.mkdir()
    (closed / "service.sock").write_text("", encoding="utf-8")
    closed.chmod(0)
    try:
        monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
        monkeypatch.setattr(sandbox.linux, "LINUX_SOCKETS", (str(closed / "service.sock"),))
        policy = place.policy()
        arguments = sandbox.linux_arguments(
            policy, policy.layout(place.project), bwrap="/usr/bin/bwrap", cwd=place.project
        )
    finally:
        closed.chmod(0o700)
    assert str(closed / "service.sock") not in arguments
    assert arguments[-3:] == ["--chdir", str(place.project), "--"]


def test_what_linux_holds_in_place_for_a_project(place: Place) -> None:
    # A project with nothing in it: no repository of its own, no settings folder.
    bare = place.base / "bare"
    bare.mkdir()
    policy = place.policy()
    assert sandbox.absent(policy.layout(bare)) == [(bare / ".git", True), (bare / ".locus", True)]
    # With the settings folder there, the two files in it, and the folder
    # the engine makes worktrees in.
    (bare / ".locus").mkdir()
    assert sandbox.absent(policy.layout(bare)) == [
        (bare / ".git", True),
        (bare / ".locus" / "settings.json", False),
        (bare / ".locus" / "settings.local.json", False),
        (bare / ".locus" / "worktrees", True),
    ]
    # What is there is a mount of its own, and nothing is put in its place.
    (bare / ".locus" / "settings.json").write_text("{}\n", encoding="utf-8")
    repository(bare)
    assert sandbox.absent(policy.layout(bare)) == [
        (bare / ".git" / "config.worktree", False),
        (bare / ".git" / "info", True),
        (bare / ".locus" / "settings.local.json", False),
        (bare / ".locus" / "worktrees", True),
    ]


def test_a_linux_line_takes_away_what_it_put_in_place(
    place: Place, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    # The programs the line starts, in a folder no sandboxed command writes:
    # each is named by its full path.
    system = place.base / "system"
    system.mkdir()
    for name in ("bwrap", "mkdir", "rm", "rmdir"):
        (system / name).write_text("#!/bin/sh\n", encoding="utf-8")
        (system / name).chmod(0o755)
    monkeypatch.setenv("PATH", str(system))
    (place.project / ".locus" / "settings.local.json").unlink(missing_ok=True)
    policy = place.policy()
    wrapped = sandbox.wrap(
        "echo hi", policy, policy.layout(place.project), how=sandbox.LINUX, cwd=place.project
    )
    line = wrapped.line
    running = place.locus / "sandbox" / "running"
    made = f'\'{system}/mkdir\' -p "$m" 2>/dev/null && : > "$m/$$"; '
    assert line.startswith(f"m='{running}'; {made}")
    # The mounts are in a file that bwrap reads, and not on the line: the
    # line is no longer for having more of them.
    (handed,) = (place.locus / "sandbox" / "args").iterdir()
    started = f"'{system}/bwrap' '--args' '9' '--' '/bin/sh' '-c' 'echo hi' 9<'{handed}'"
    assert f"{started}; s=$?; " in line
    assert "--die-with-parent" in handed.read_bytes().decode().split("\0")
    assert "--die-with-parent" not in line
    assert line.endswith("exit $s")
    # The shell stays to tidy, so the sandbox is not started in its place.
    assert "exec " not in line.split(f"'{system}/bwrap'")[0]
    local = place.project / ".locus" / "settings.local.json"
    worktree = place.project / ".git" / "config.worktree"
    gone = f"'{system}/rm' -f"
    assert f"{{ [ -f '{local}' ] && [ ! -s '{local}' ] && {gone} '{local}'; }}" in line
    assert f"[ -f '{worktree}' ]" in line
    # What was put in place is written down, for a command that is stopped before it tidies.
    noted = json.loads((place.locus / "sandbox" / "put-in-place.json").read_text())
    info = place.project / ".git" / "info"
    worktrees = place.project / ".locus" / "worktrees"
    for folder in (info, worktrees):
        assert f"'{system}/rmdir' '{folder}' 2>/dev/null" in line
    # And a file that names another git folder, which nothing can hold in
    # place, is taken away if it appeared.
    shared = place.project / ".git" / "commondir"
    belongs = place.project / ".git" / "gitdir"
    # So is the file of mounts, which was read when the command started.
    taken = "".join(f"{gone} '{path}' 2>/dev/null; " for path in (shared, belongs, handed))
    assert f's=$?; {taken}{gone} "$m/$$"; ' in line
    assert noted == {
        str(worktree): False,
        str(info): True,
        str(local): False,
        str(worktrees): True,
        str(shared): "taken",
        str(belongs): "taken",
    }


def test_what_a_stopped_command_left_in_place_is_swept(place: Place) -> None:
    home = place.locus
    ghost = place.project / ".locus" / "settings.local.json"
    folder = place.base / "bare" / ".git"
    written = place.project / ".git" / "config.worktree"
    folder.mkdir(parents=True)
    ghost.unlink(missing_ok=True)
    ghost.write_text("", encoding="utf-8")
    written.write_text("[core]\n", encoding="utf-8")
    sandbox._note(home, [(ghost, False), (folder, True), (written, False)])
    running = home / "sandbox" / "running"
    running.mkdir(parents=True)
    # While a sandboxed command runs nothing is touched: its mounts sit on these.
    (running / str(os.getpid())).write_text("")
    sandbox.sweep(home)
    assert ghost.exists() and folder.exists()
    (running / str(os.getpid())).unlink()
    # A number nobody runs under is a command that was stopped.
    (running / "not-a-number").write_text("")
    sandbox.sweep(home)
    assert not ghost.exists()
    assert not folder.exists()
    # What somebody wrote in the meantime is theirs.
    assert written.read_text() == "[core]\n"
    assert not (home / "sandbox" / "put-in-place.json").exists()
    assert list(running.iterdir()) == []


# ---------------------------------------------------------------- wrapping --


def test_a_wrapped_command_is_one_line_that_starts_the_sandbox(place: Place) -> None:
    policy = place.policy()
    layout = policy.layout(place.project)
    command = "echo 'it''s' > \"out file.txt\""
    wrapped = sandbox.wrap(command, policy, layout, how=sandbox.MAC, cwd=place.project)
    assert wrapped.command == command
    assert wrapped.line.startswith("exec '/usr/bin/sandbox-exec' '-p' '(version 1)")
    assert wrapped.line.endswith("'/bin/sh' '-c' 'echo '\\''it'\\'''\\''s'\\'' > \"out file.txt\"'")
    assert wrapped.env == {}
    assert wrapped.layout is layout
    assert wrapped.cwd == place.project
    assert wrapped.at <= time.time()


def test_a_command_that_may_reach_hosts_is_pointed_at_the_proxy(place: Place) -> None:
    policy = place.policy({"enabled": True, "network": {"allow": ["pypi.org"]}})
    proxy = netproxy.Proxy(policy.network.hosts)
    proxy.port = 40123  # not started: only its address is read
    wrapped = sandbox.wrap(
        "true",
        policy,
        policy.layout(place.project),
        how=sandbox.MAC,
        cwd=place.project,
        proxy=proxy,
    )
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy"):
        assert wrapped.env[name] == "http://127.0.0.1:40123"
    assert wrapped.env["NO_PROXY"] == ""
    assert 'localhost:40123"' in wrapped.line


def test_a_sandbox_that_is_not_there_is_an_error_and_not_a_plain_run(
    place: Place, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy = place.policy()
    layout = policy.layout(place.project)
    with pytest.raises(SandboxError, match="no sandbox called"):
        sandbox.wrap("true", policy, layout, how="a made-up sandbox", cwd=place.project)
    # No bwrap in any folder of the PATH.
    monkeypatch.setenv("PATH", str(place.base))
    with pytest.raises(SandboxError, match="bwrap"):
        sandbox.wrap("true", policy, layout, how=sandbox.LINUX, cwd=place.project)


# ------------------------------------------------------ the session's sandbox --


def found(how: str | None, reason: str = "") -> Any:
    return lambda *, again=False: Found(how, reason)


def test_off_means_a_command_runs_as_it_is(place: Place, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sandbox.runtime, "check", found(sandbox.MAC))
    box = Sandbox(place.policy(False))
    assert not box.on and not box.wanted
    assert box.wrap("echo hi", place.project) is None
    assert not box.confines("echo hi")
    assert box.describe(place.project).startswith(
        "The sandbox is off: commands run on your machine"
    )
    assert box.status()["on"] is False


def test_on_wraps_every_command_but_the_excluded(
    place: Place, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sandbox.runtime, "check", found(sandbox.MAC))
    box = Sandbox(place.policy({"enabled": True, "excluded": ["docker"]}))
    assert box.on and box.wanted and box.how == sandbox.MAC
    wrapped = box.wrap("echo hi", place.project)
    assert wrapped is not None
    assert "sandbox-exec" in wrapped.line
    assert wrapped.cwd == place.project
    assert box.confines("echo hi")
    assert box.wrap("docker ps", place.project) is None
    assert not box.confines("docker ps")
    assert box.confines("docker ps; echo hi")
    assert box.describe(place.project).startswith("The sandbox is on. Commands run in the macOS")
    assert box.status() == {
        "on": True,
        "wanted": True,
        "how": sandbox.MAC,
        "reason": "",
        "network": "none",
        "hosts": [],
    }


def test_the_engines_own_folders_can_be_added(
    place: Place, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sandbox.runtime, "check", found(sandbox.MAC))
    # Also inside Locus Code's own folder, which is otherwise closed.
    own = place.locus / "sessions" / "one" / "files"
    own.mkdir(parents=True)
    box = Sandbox(place.policy(), extra_write=[own])
    wrapped = box.wrap("true", place.project)
    assert wrapped is not None
    assert own in wrapped.layout.writable
    assert own in wrapped.layout.kept
    assert wrapped.layout.blocks_write(own / "note.txt") is None
    assert wrapped.layout.blocks_write(place.locus / "settings.json") is not None


def test_on_without_a_sandbox_runs_nothing(place: Place, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        sandbox.runtime, "check", found(None, "bubblewrap (the bwrap program) is missing")
    )
    box = Sandbox(place.policy())
    assert box.wanted and not box.on and box.how is None
    with pytest.raises(SandboxError, match=r"cannot be used: bubblewrap .* Nothing was run"):
        box.wrap("echo hi", place.project)
    assert "No command runs until it is turned off" in box.describe(place.project)
    assert box.status()["reason"] == "bubblewrap (the bwrap program) is missing"
    # Turned off by the person, commands run again, as they are.
    assert box.switch(False) is None
    assert box.wrap("echo hi", place.project) is None
    # And it cannot be turned on: the reason comes back.
    assert box.switch(True) == "bubblewrap (the bwrap program) is missing"
    assert not box.wanted


def test_switching_and_new_settings(place: Place, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sandbox.runtime, "check", found(sandbox.MAC))
    box = Sandbox(place.policy(False))
    assert box.switch(True) is None
    assert box.on
    box.replace(place.policy({"enabled": True, "network": True}))
    assert box.on and box.policy.network.mode == "all"
    box.replace(place.policy(False))
    assert not box.on
    box.close()


# ------------------------------------------------------- finding the sandbox --


def test_a_machine_without_the_mechanism_says_why(
    monkeypatch: pytest.MonkeyPatch, forget: None
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("PATH", os.path.dirname(os.path.abspath(__file__)))
    result = sandbox.check()
    assert result.how is None
    assert "bubblewrap" in result.reason
    assert sandbox.available() is None
    assert "bubblewrap" in sandbox.unavailable_reason()
    monkeypatch.setattr(sys, "platform", "win32")
    assert "no sandbox for commands on this system" in sandbox.check().reason


#: What a probe reports of a sandbox that holds: every forbidden thing
#: refused, and what a command needs let through.
HELD = dict.fromkeys(sandbox.runtime.REFUSED, False) | dict.fromkeys(sandbox.runtime.ALLOWED, True)


@pytest.mark.parametrize(
    ("did", "said"),
    [
        (HELD | {"outside": True}, "did not stop writing outside the project"),
        (
            HELD | {"read": True, "network": True},
            "did not stop reading a file the policy keeps closed and reaching the network",
        ),
        (
            {name: went for name, went in HELD.items() if name != "network"},
            "did not stop reaching the network",
        ),
        (HELD | {"inside": False}, "did not let a command write in its project"),
    ],
)
def test_a_sandbox_that_does_not_hold_is_not_offered(
    home: Path, monkeypatch: pytest.MonkeyPatch, forget: None, did: dict[str, bool], said: str
) -> None:
    monkeypatch.setattr(sandbox.runtime, "_mechanism", lambda: Found(sandbox.MAC))
    monkeypatch.setattr(sandbox.runtime, "probe", lambda how: (did, ""))
    result = sandbox.check()
    assert result.how is None
    assert said in result.reason
    assert not (home / "sandbox" / "proven.json").exists()


def test_a_probe_that_cannot_start_is_not_a_sandbox(
    monkeypatch: pytest.MonkeyPatch, forget: None
) -> None:
    monkeypatch.setattr(sandbox.runtime, "_mechanism", lambda: Found(sandbox.MAC))
    monkeypatch.setattr(
        sandbox.runtime, "probe", lambda how: (None, "sandbox_apply: not permitted")
    )
    result = sandbox.check()
    assert result.how is None
    assert "could not start a sandbox here: sandbox_apply: not permitted" in result.reason


def test_a_sandbox_that_held_is_remembered(
    home: Path, monkeypatch: pytest.MonkeyPatch, forget: None
) -> None:
    held = dict(HELD)
    asked: list[str] = []

    def probe(how: str) -> tuple[dict[str, bool] | None, str]:
        asked.append(how)
        return held, ""

    monkeypatch.setattr(sandbox.runtime, "_mechanism", lambda: Found(sandbox.MAC))
    monkeypatch.setattr(sandbox.runtime, "probe", probe)
    assert sandbox.check().how == sandbox.MAC
    record = json.loads((home / "sandbox" / "proven.json").read_text(encoding="utf-8"))
    assert record["held"] is True
    # Not tried again in this process, nor in the next one.
    assert sandbox.check().how == sandbox.MAC
    sandbox._found.clear()
    assert sandbox.check().how == sandbox.MAC
    assert asked == [sandbox.MAC]
    # Unless asked to, or the profile changed since.
    assert sandbox.check(again=True).how == sandbox.MAC
    assert len(asked) == 2
    sandbox._found.clear()
    monkeypatch.setattr(sandbox.runtime, "VERSION", sandbox.VERSION + 1)
    assert sandbox.check().how == sandbox.MAC
    assert len(asked) == 3


# -------------------------------------------------------------- explaining --


def wrapped_in(place: Place, raw: object = True) -> tuple[sandbox.Wrapped, Policy]:
    policy = place.policy(raw)
    layout = policy.layout(place.project)
    return sandbox.wrap("true", policy, layout, how=sandbox.MAC, cwd=place.project), policy


def test_a_refused_write_is_put_down_to_the_sandbox(place: Place) -> None:
    wrapped, policy = wrapped_in(place)
    outside = place.base / "elsewhere.txt"
    note = sandbox.explain(
        f"/bin/sh: {outside}: Operation not permitted", wrapped, policy, exit_code=1
    )
    assert note is not None
    assert note.startswith(f"[sandbox] The sandbox blocked writing to {outside} (it is outside")
    assert "run it again with unsandboxed=true" in note
    # The shell that speaks is not what was written to.
    assert "/bin/sh" not in note
    kill = sandbox.explain(
        "/bin/sh: line 0: kill: (4242) - Operation not permitted", wrapped, policy, exit_code=1
    )
    assert kill is not None and "/bin/sh" not in kill and "signal a process" in kill

    hook = sandbox.explain(
        "sh: .git/hooks/pre-commit: Operation not permitted", wrapped, policy, exit_code=1
    )
    assert hook is not None
    assert f"writing to {place.project / '.git' / 'hooks' / 'pre-commit'}" in hook
    assert "never lets a command change" in hook


def test_a_refused_read_and_a_closed_network_are_named(place: Place) -> None:
    wrapped, policy = wrapped_in(place)
    key = place.person / ".ssh" / "id_made_up"
    read = sandbox.explain(f"cat: {key}: Operation not permitted", wrapped, policy, exit_code=1)
    assert read is not None
    assert f"reading {key} (the sandbox keeps credentials closed)" in read

    lookup = sandbox.explain(
        "curl: (6) Could not resolve host: example.com", wrapped, policy, exit_code=6
    )
    assert lookup is not None
    assert "The sandbox blocked the network: commands have none." in lookup
    assert "Services on this machine (localhost) are closed too." in lookup

    signal = sandbox.explain("kill: (4242) - Operation not permitted", wrapped, policy, exit_code=1)
    assert signal is not None
    assert "does not let a command signal a process it did not start" in signal


def test_the_hosts_the_proxy_turned_away_are_named(place: Place) -> None:
    wrapped, policy = wrapped_in(place, {"enabled": True, "network": {"allow": ["pypi.org"]}})
    refused = [
        netproxy.Refusal(at=1.0, host="example.com", why="not on the list"),
        netproxy.Refusal(at=2.0, host="example.com", why="not on the list"),
        netproxy.Refusal(at=3.0, host="example.org", why="not on the list"),
    ]
    note = sandbox.explain("", wrapped, policy, exit_code=0, refused=refused)
    assert note is not None
    assert "example.com and example.org are not on the allow list (sandbox.network)" in note


def test_what_the_sandbox_did_not_cause_is_not_put_down_to_it(place: Place) -> None:
    wrapped, policy = wrapped_in(place)
    assert sandbox.explain("anything at all", wrapped, policy, exit_code=0) is None
    assert sandbox.explain("FAILED tests/test_x.py::test_one", wrapped, policy, exit_code=1) is None
    assert (
        sandbox.explain("ls: nothing: No such file or directory", wrapped, policy, exit_code=1)
        is None
    )
    # A file in the project that its own permissions close is not the sandbox's doing.
    own = sandbox.explain("cat: ./README.md: Permission denied", wrapped, policy, exit_code=1)
    assert own is not None
    assert own.startswith("[sandbox] This may be the sandbox")
    # With the network open, a failed lookup is the network's own.
    _, opened = wrapped_in(place, {"enabled": True, "network": True})
    assert sandbox.explain("Could not resolve host: x", wrapped, opened, exit_code=6) is None


def test_no_way_out_is_offered_when_the_settings_close_it(place: Place) -> None:
    wrapped, policy = wrapped_in(place, {"enabled": True, "allowUnsandboxed": False})
    note = sandbox.explain(
        f"sh: {place.base / 'x'}: Operation not permitted", wrapped, policy, exit_code=1
    )
    assert note is not None
    assert "unsandboxed=true" not in note
    assert "Running outside the sandbox is turned off in the settings" in note


# --------------------------------------------------------------- host names --


@pytest.mark.parametrize(
    ("host", "patterns", "pattern"),
    [
        ("pypi.org", ["pypi.org"], "pypi.org"),
        ("PyPI.org.", ["pypi.org"], "pypi.org"),
        ("api.github.com", ["*.github.com"], "*.github.com"),
        ("a.b.github.com", ["*.github.com"], "*.github.com"),
        ("github.com", ["*.github.com"], None),
        ("notgithub.com", ["*.github.com"], None),
        ("github.com.example.net", ["*.github.com", "github.com"], None),
        ("evil-pypi.org", ["pypi.org"], None),
        ("pypi.org.example.net", ["pypi.org"], None),
        ("anything.example", ["*"], "*"),
        ("[::1]", ["::1"], "::1"),
        ("", ["*"], None),
        ("pypi.org", [], None),
    ],
)
def test_which_hosts_a_list_lets_through(
    host: str, patterns: list[str], pattern: str | None
) -> None:
    assert netproxy.host_allowed(host, patterns) == pattern


@pytest.mark.parametrize(
    ("target", "parts"),
    [
        ("example.com:443", ("example.com", 443)),
        ("example.com", ("example.com", 80)),
        ("[::1]:8080", ("::1", 8080)),
        ("[::1]", ("::1", 80)),
        ("::1", ("::1", 80)),
        ("example.com:0", None),
        ("example.com:99999", None),
        ("example.com:http", None),
        ("[::1", None),
        ("[::1]8080", None),
        ("", None),
    ],
)
def test_a_host_and_its_port(target: str, parts: tuple[str, int] | None) -> None:
    assert netproxy._split_host_port(target, 80) == parts


@pytest.mark.parametrize(
    ("address", "guarded"),
    [
        ("127.0.0.1", True),
        ("127.8.9.10", True),
        ("::1", True),
        ("::ffff:127.0.0.1", True),
        ("0.0.0.0", True),
        ("169.254.169.254", True),
        ("fe80::1", True),
        ("fd00:ec2::254", True),
        ("not an address", True),
        ("192.0.2.10", False),
        ("2001:db8::10", False),
    ],
)
def test_which_addresses_a_wildcard_never_reaches(address: str, guarded: bool) -> None:
    assert netproxy._guarded(address) is guarded


# ------------------------------------------------------------------- proxy --


class _Hello(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = f"hello from the test server: {self.path}".encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Seen-Proxy-Header", self.headers.get("Proxy-Authorization", "none"))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        return


@pytest.fixture
def web() -> Iterator[int]:
    """A server on this machine's loopback: the only host these tests reach."""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Hello)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)


@pytest.fixture
def proxy() -> Iterator[Any]:
    started: list[netproxy.Proxy] = []

    def make(*allow: str) -> netproxy.Proxy:
        made = netproxy.Proxy(allow)
        made.start()
        started.append(made)
        return made

    yield make
    for made in started:
        made.stop()


def ask(port: int, *sent: bytes) -> bytes:
    """Send each piece to the proxy, waiting for a reply head in between."""
    with socket.create_connection(("127.0.0.1", port), timeout=10) as client:
        got = b""
        for at, piece in enumerate(sent):
            client.sendall(piece)
            if at < len(sent) - 1:
                while b"\r\n\r\n" not in got:
                    chunk = client.recv(65536)
                    if not chunk:
                        return got
                    got += chunk
        while chunk := client.recv(65536):
            got += chunk
        return got


def get(host: str, path: str = "/") -> bytes:
    return f"GET http://{host}{path} HTTP/1.1\r\nHost: {host}\r\n\r\n".encode()


def test_a_host_on_the_list_is_reached_through_the_proxy(web: int, proxy: Any) -> None:
    through = proxy("127.0.0.1")
    assert through.running and through.port > 0
    answer = ask(
        through.port,
        f"GET http://127.0.0.1:{web}/page HTTP/1.1\r\nHost: 127.0.0.1:{web}\r\n"
        "Proxy-Authorization: Basic made-up\r\n\r\n".encode(),
    )
    assert answer.startswith(b"HTTP/1.0 200")
    assert b"hello from the test server: /page" in answer
    # What was meant for the proxy is not passed on.
    assert b"X-Seen-Proxy-Header: none" in answer
    assert list(through.refused) == []


def test_a_tunnel_is_opened_to_a_host_on_the_list(web: int, proxy: Any) -> None:
    through = proxy("127.0.0.1")
    answer = ask(
        through.port,
        f"CONNECT 127.0.0.1:{web} HTTP/1.1\r\nHost: 127.0.0.1:{web}\r\n\r\n".encode(),
        b"GET /inside HTTP/1.0\r\n\r\n",
    )
    assert answer.startswith(b"HTTP/1.1 200 Connection established\r\n\r\n")
    assert b"hello from the test server: /inside" in answer


def test_a_host_that_is_not_on_the_list_is_turned_away(web: int, proxy: Any) -> None:
    through = proxy("127.0.0.1")
    before = time.time()
    plain = ask(through.port, get("blocked.invalid"))
    assert plain.startswith(b"HTTP/1.1 403 Forbidden")
    assert (
        b"Locus Code sandbox: blocked.invalid is not on the sandbox's network allow list" in plain
    )
    tunnel = ask(through.port, b"CONNECT other.invalid:443 HTTP/1.1\r\n\r\n")
    assert tunnel.startswith(b"HTTP/1.1 403 Forbidden")
    assert [refusal.host for refusal in through.refused_since(before)] == [
        "blocked.invalid",
        "other.invalid",
    ]
    assert through.refused_since(time.time() + 60) == []
    # A name written into the address in front of an "@" is not the host.
    sly = ask(through.port, get(f"127.0.0.1:{web}@blocked.invalid"))
    assert sly.startswith(b"HTTP/1.1 403 Forbidden")


def test_a_wildcard_never_reaches_this_machine(web: int, proxy: Any) -> None:
    through = proxy("*")
    for host in (f"127.0.0.1:{web}", f"localhost:{web}", f"[::1]:{web}", f"0.0.0.0:{web}"):
        answer = ask(through.port, get(host))
        assert answer.startswith(b"HTTP/1.1 403 Forbidden"), host
        assert b"only when it names the host" in answer
        assert b"hello from the test server" not in answer
    tunnel = ask(through.port, f"CONNECT 127.0.0.1:{web} HTTP/1.1\r\n\r\n".encode())
    assert tunnel.startswith(b"HTTP/1.1 403 Forbidden")
    assert len(through.refused) == 5
    # Named exactly, it is the person's own choice.
    named = proxy("localhost")
    assert b"hello from the test server" in ask(named.port, get(f"localhost:{web}"))


def test_what_is_not_a_proxy_request_is_answered_and_dropped(web: int, proxy: Any) -> None:
    through = proxy("127.0.0.1")
    assert ask(through.port, b"hello\r\n\r\n").startswith(b"HTTP/1.1 400 Bad Request")
    secure = ask(through.port, b"GET https://127.0.0.1/ HTTP/1.1\r\n\r\n")
    assert secure.startswith(b"HTTP/1.1 400 Bad Request")
    assert b"HTTPS goes through CONNECT" in secure
    assert ask(through.port, b"CONNECT 127.0.0.1:port HTTP/1.1\r\n\r\n").startswith(b"HTTP/1.1 400")
    assert ask(through.port, b"GET /local/path HTTP/1.1\r\n\r\n").startswith(b"HTTP/1.1 400")
    # A host on the list that does not answer is a bad gateway, not a refusal.
    with socket.socket() as unused:
        unused.bind(("127.0.0.1", 0))
        closed = unused.getsockname()[1]
    assert ask(through.port, get(f"127.0.0.1:{closed}")).startswith(b"HTTP/1.1 502")
    assert list(through.refused) == []


def test_the_proxy_stops_and_lets_go_of_its_port() -> None:
    made = netproxy.Proxy(["127.0.0.1"])
    port = made.start()
    assert made.start() == port
    assert made.running
    made.stop()
    assert not made.running
    with pytest.raises(OSError), socket.create_connection(("127.0.0.1", port), timeout=2):
        pass
    made.stop()  # twice is fine
    # Stopped the moment it started, it does not linger.
    for _ in range(5):
        quick = netproxy.Proxy(["127.0.0.1"])
        quick.start()
        began = time.monotonic()
        quick.stop()
        assert time.monotonic() - began < netproxy.START_SECONDS - 1
    lingering = [t for t in threading.enumerate() if t.name == "locus-code-netproxy"]
    assert lingering == []


def test_the_sessions_sandbox_runs_one_proxy_and_stops_it(
    place: Place, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sandbox.runtime, "check", found(sandbox.MAC))
    box = Sandbox(place.policy({"enabled": True, "network": {"allow": ["127.0.0.1"]}}))
    first = box.wrap("true", place.project)
    second = box.wrap("true", place.project)
    assert first is not None and second is not None
    assert first.env["HTTPS_PROXY"] == second.env["HTTPS_PROXY"]
    port = int(first.env["HTTPS_PROXY"].rsplit(":", 1)[1])
    assert ask(port, get("blocked.invalid")).startswith(b"HTTP/1.1 403")
    note = box.explain("", first, exit_code=22)
    assert note is not None and "blocked.invalid is not on the allow list" in note

    # A new list is a new proxy; with the sandbox off there is none.
    box.replace(place.policy({"enabled": True, "network": {"allow": ["localhost"]}}))
    with pytest.raises(OSError), socket.create_connection(("127.0.0.1", port), timeout=2):
        pass
    third = box.wrap("true", place.project)
    assert third is not None
    other = int(third.env["HTTPS_PROXY"].rsplit(":", 1)[1])
    box.close()
    with pytest.raises(OSError), socket.create_connection(("127.0.0.1", other), timeout=2):
        pass


# ------------------------------------- real runs, in this machine's sandbox --


def _mac_sandbox_starts() -> bool:
    if sys.platform != "darwin" or not os.access(sandbox.SANDBOX_EXEC, os.X_OK):
        return False
    try:
        done = subprocess.run(
            [sandbox.SANDBOX_EXEC, "-p", "(version 1)(allow default)", "/usr/bin/true"],
            capture_output=True,
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    # A process that is itself in a sandbox cannot start another.
    return done.returncode == 0


def _linux_sandbox_starts() -> bool:
    bwrap = shutil.which("bwrap") if sys.platform.startswith("linux") else None
    if not bwrap:
        return False
    try:
        done = subprocess.run(
            [bwrap, "--ro-bind", "/", "/", "--unshare-net", "true"],
            capture_output=True,
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    # A container that does not let a process make namespaces cannot start one.
    return done.returncode == 0


#: The sandbox these runs are made in: this machine's.
HOW = sandbox.MAC if _mac_sandbox_starts() else sandbox.LINUX if _linux_sandbox_starts() else ""
real = pytest.mark.skipif(
    not HOW, reason="no sandbox (sandbox-exec, bwrap) can be started on this machine"
)
mac_only = pytest.mark.skipif(HOW != sandbox.MAC, reason="what only the macOS sandbox does")

#: What a step that was refused prints. macOS says the same thing each time;
#: Linux says what the mount is: read-only, in use, or not there.
REFUSED = re.compile(
    "Operation not permitted|Read-only file system|Permission denied"
    "|Device or resource busy|No such file or directory|Invalid cross-device link"
    "|No such process|Connection refused|Network is unreachable|File exists|Already exists"
)


def refused(output: str) -> bool:
    return bool(REFUSED.search(output))


def refusals(output: str) -> int:
    """How many steps of a command were refused: one line of output for each."""
    return sum(1 for line in output.splitlines() if REFUSED.search(line))


PYTHON = sandbox._shell(sys.executable)


def run(wrapped: sandbox.Wrapped | None, place: Place) -> tuple[int, str]:
    """Start a wrapped command the way the engine starts one."""
    assert wrapped is not None
    env = {**os.environ, "HOME": str(place.person), "TMPDIR": str(place.scratch), **wrapped.env}
    # The line is this module's: a harmless command inside the profile under test.
    done = subprocess.run(
        wrapped.line,
        shell=True,
        capture_output=True,
        text=True,
        cwd=wrapped.cwd,
        env=env,
        timeout=60,
        check=False,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
    )
    return done.returncode, done.stdout + done.stderr


def inside(
    place: Place, command: str, raw: object = True, root: Path | None = None
) -> tuple[int, str]:
    policy = place.policy(raw)
    layout = policy.layout(root or place.project)
    return run(sandbox.wrap(command, policy, layout, how=HOW, cwd=layout.root), place)


@real
def test_real_a_command_writes_in_the_project_and_the_temp_folder(place: Place) -> None:
    code, output = inside(
        place,
        f"echo one > new.txt && mkdir -p src/deep && echo two > src/deep/file.txt && "
        f"cat new.txt src/deep/file.txt && rm new.txt && echo three > {place.scratch}/t.txt",
    )
    assert (code, output) == (0, "one\ntwo\n")
    assert not (place.project / "new.txt").exists()
    assert (place.project / "src" / "deep" / "file.txt").read_text() == "two\n"
    assert (place.scratch / "t.txt").read_text() == "three\n"


@real
def test_real_a_write_outside_is_refused(place: Place) -> None:
    outside = place.base / "outside.txt"
    code, output = inside(place, f"echo x > {outside}")
    assert code != 0
    assert refused(output)
    assert not outside.exists()
    # Nor in the person's home, nor over a file a shell runs by itself.
    code, _ = inside(place, f"echo x > {place.person}/.zshrc; echo x > {place.person}/new")
    assert code != 0
    assert not (place.person / ".zshrc").exists()
    assert not (place.person / "new").exists()
    # And what failed is explained from what the command printed.
    policy = place.policy()
    wrapped = sandbox.wrap(
        f"echo x > {outside}",
        policy,
        policy.layout(place.project),
        how=HOW,
        cwd=place.project,
    )
    code, output = run(wrapped, place)
    note = sandbox.explain(output, wrapped, policy, exit_code=code)
    assert note is not None
    assert f"The sandbox blocked writing to {outside}" in note


@real
@pytest.mark.parametrize(
    "command",
    [
        "echo x > .git/hooks/pre-commit",
        "echo x >> .git/config",
        "echo x > .git/config.worktree",
        "echo '{}' > .locus/settings.json",
        "echo '{}' > .locus/settings.local.json",
        "rm .locus/settings.json",
        "mv .locus/settings.json .locus/kept.json",
        "echo '{}' > new.json && mv new.json .locus/settings.json",
        "mv .git .git-aside",
        "mv .locus .locus-aside",
        "rm -rf .git/hooks",
        "ln .git/config alias && echo x >> alias",
        "ln -s .git/hooks hk && echo x > hk/pre-commit",
        # A file system that does not tell capitals apart: the same folder.
        pytest.param("echo x > .GIT/HOOKS/pre-commit", marks=mac_only),
        # A repository the command makes itself, further down. macOS refuses
        # by the shape of the path; a mount on Linux holds only a path that
        # is known beforehand, so there this is not refused.
        pytest.param(
            "mkdir -p vendor/lib/.git/hooks && echo x > vendor/lib/.git/hooks/pre-commit",
            marks=mac_only,
        ),
        pytest.param("mkdir -p vendor/lib/.git && echo x > vendor/lib/.git/config", marks=mac_only),
    ],
)
def test_real_what_would_run_outside_later_cannot_be_changed(place: Place, command: str) -> None:
    config = (place.project / ".git" / "config").read_text()
    code, output = inside(place, command)
    assert code != 0, output
    assert refused(output)
    assert (place.project / ".git" / "config").read_text() == config
    assert list((place.project / ".git" / "hooks").iterdir()) == []
    assert (place.project / ".locus" / "settings.json").read_text() == "{}\n"
    assert not (place.project / ".locus" / "settings.local.json").exists()
    assert not (place.project / "vendor" / "lib" / ".git" / "hooks").exists()
    assert not (place.project / "vendor" / "lib" / ".git" / "config").exists()


@real
def test_real_the_engines_own_folder_is_written_and_the_rest_of_its_home_is_not(
    place: Place, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sandbox.runtime, "check", found(HOW))
    own = place.locus / "sessions" / "one" / "files"
    own.mkdir(parents=True)
    box = Sandbox(place.policy(), extra_write=[own])
    code, output = run(
        box.wrap(
            f"echo kept > {own}/note.txt; echo x > {place.locus}/settings.json", place.project
        ),
        place,
    )
    assert code != 0 and refused(output)
    assert (own / "note.txt").read_text() == "kept\n"
    assert not (place.locus / "settings.json").exists()


@real
def test_real_the_rest_of_the_git_folder_is_written(place: Place) -> None:
    code, output = inside(
        place,
        "mkdir -p .git/refs/heads/feat && echo 0 > .git/refs/heads/feat/config && "
        "echo x > .git/index && echo ok",
    )
    assert (code, output) == (0, "ok\n")


@real
def test_real_a_project_without_a_repository_cannot_be_given_one(place: Place) -> None:
    bare = place.base / "bare"
    bare.mkdir()
    _, output = inside(
        place, "mkdir .git; mkdir made && mkdir made/hooks && mv made .git; ls -a", root=bare
    )
    assert refusals(output) == 2
    assert not (bare / ".git").exists()
    assert (bare / "made" / "hooks").is_dir()


@real
def test_real_a_worktree_cannot_be_pointed_at_another_git_folder(place: Place) -> None:
    own = place.project / ".git" / "worktrees" / "side"
    own.mkdir(parents=True)
    (own / "commondir").write_text("../..\n", encoding="utf-8")
    side = place.base / "side"
    side.mkdir()
    (own / "gitdir").write_text(f"{side}/.git\n", encoding="utf-8")
    marker = f"gitdir: {own}\n"
    (side / ".git").write_text(marker, encoding="utf-8")
    code, output = inside(
        place, "echo 'gitdir: ./made-up' > .git; rm .git; mv .git aside; echo x > ok.txt", root=side
    )
    assert code == 0
    assert refusals(output) == 3
    assert (side / ".git").read_text() == marker
    assert (side / "ok.txt").exists()
    # The shared git folder is written (a commit does), its hooks are not.
    code, output = inside(
        place,
        f"echo x > {place.project}/.git/index-of-side && echo y > {place.project}/.git/hooks/h",
        root=side,
    )
    assert code != 0
    assert (place.project / ".git" / "index-of-side").exists()
    assert not (place.project / ".git" / "hooks" / "h").exists()


@real
def test_real_the_folders_above_a_project_in_a_temp_folder_stay_in_place(place: Place) -> None:
    deep = place.scratch / "one" / "project"
    deep.mkdir(parents=True)
    repository(deep)
    aside = place.scratch / "aside"
    code, output = inside(
        place,
        f"mv {deep} {aside}; mv {deep.parent} {aside}; rm -rf {deep.parent}; echo done",
        root=deep,
    )
    assert code == 0
    if HOW == sandbox.MAC:
        assert refusals(output) >= 2
        assert not aside.exists()
    # On Linux a folder that is a mount is not renamed, and ``mv`` then makes
    # a copy beside it. The copy is nobody's repository; the project is where
    # it was, with its hooks as they were.
    assert (deep / ".git" / "hooks").is_dir()
    assert list((deep / ".git" / "hooks").iterdir()) == []
    # Everything else in the temp folder moves as it always did.
    code, output = inside(
        place,
        f"mkdir {place.scratch}/a && mv {place.scratch}/a {place.scratch}/b && echo ok",
        root=deep,
    )
    assert (code, output) == (0, "ok\n")


@real
def test_real_a_path_outside_ascii_is_held_as_well(place: Place) -> None:
    odd = place.base / "Büro one" / "project"
    odd.mkdir(parents=True)
    repository(odd)
    _, output = inside(
        place, "echo x > ok.txt; echo x > .git/hooks/pre-commit; echo x >> .git/config", root=odd
    )
    assert refusals(output) == 2
    assert (odd / "ok.txt").exists()
    assert list((odd / ".git" / "hooks").iterdir()) == []


@real
def test_real_a_project_folder_with_a_quote_in_its_name(place: Place) -> None:
    odd = place.base / 'a "quoted" name' / "it's here"
    odd.mkdir(parents=True)
    repository(odd)
    _, output = inside(
        place,
        "echo x > ok.txt; echo x > .git/hooks/pre-commit; echo x >> .git/config; mv .git aside",
        root=odd,
    )
    assert refusals(output) == 3
    assert (odd / "ok.txt").exists()
    assert list((odd / ".git" / "hooks").iterdir()) == []


@real
def test_real_a_made_up_credential_is_not_read(place: Place) -> None:
    key = place.person / ".ssh" / "id_made_up"
    for command in (
        f"cat {key}",
        f"cp {key} copy.txt",
        f"ln {key} linked.txt",
        f"ln -s {key} pointer && cat pointer",
        f"ls {place.person}/.ssh",
    ):
        code, output = inside(place, command)
        # On Linux the folder is there and empty, so listing it shows nothing.
        empty = HOW == sandbox.LINUX and command.startswith("ls ") and output == ""
        assert code != 0 or empty, command
        assert refused(output) or empty, command
        assert "a made-up key" not in output
    assert not (place.project / "copy.txt").exists()
    assert not (place.project / "linked.txt").exists()
    # The rest of the home folder is read.
    (place.person / "notes.txt").write_text("plain notes\n", encoding="utf-8")
    assert inside(place, f"cat {place.person}/notes.txt") == (0, "plain notes\n")


@real
def test_real_a_stored_sign_in_to_an_mcp_server_is_not_read(place: Place) -> None:
    tokens = place.locus / "mcp-tokens"
    tokens.mkdir(parents=True, exist_ok=True)
    kept = tokens / "tracker-0123456789abcdef.json"
    kept.write_text('{"tokens": "a made-up sign-in"}\n', encoding="utf-8")
    for command in (f"cat {kept}", f"cp {kept} copy.json", f"cat {tokens}/*.json"):
        code, output = inside(place, command)
        assert code != 0, command
        assert "a made-up sign-in" not in output
    assert not (place.project / "copy.json").exists()
    # A folder the settings close, and a file they open again.
    (place.person / ".ssh" / "known_hosts").write_text("a made-up host\n", encoding="utf-8")
    raw = {"enabled": True, "denyRead": ["~/notes.txt"], "allowRead": ["~/.ssh/known_hosts"]}
    code, output = inside(
        place, f"cat {place.person}/.ssh/known_hosts; cat {place.person}/notes.txt", raw
    )
    assert code != 0
    assert "a made-up host" in output
    assert "plain notes" not in output


CONNECT = (
    PYTHON
    + ' -I -c "import socket\n'
    + "socket.create_connection(('127.0.0.1', {port}), timeout=5).close()\n"
    + "print('reached')\""
)


@real
def test_real_no_network_and_no_service_of_this_machine(place: Place, web: int) -> None:
    code, output = inside(place, CONNECT.format(port=web))
    assert code != 0
    assert "reached" not in output
    assert refused(output) or "PermissionError" in output
    if HOW != sandbox.MAC:
        # On Linux the command has a network of its own with nothing in it. A
        # port of this machine cannot be opened one by one there, and an open
        # network is this machine's whole network.
        return
    # The settings can open one port of this machine, and only that one.
    assert inside(place, CONNECT.format(port=web), {"enabled": True, "local": [web]}) == (
        0,
        "reached\n",
    )
    code, output = inside(place, CONNECT.format(port=web), {"enabled": True, "local": [web + 1]})
    assert code != 0 and "reached" not in output
    # With the network open, this machine's own services stay closed.
    code, output = inside(place, CONNECT.format(port=web), {"enabled": True, "network": True})
    assert code != 0 and "reached" not in output


FETCH = (
    PYTHON
    + ' -I -c "import sys, urllib.request, urllib.error\n'
    + "try:\n"
    + "    print(urllib.request.urlopen(sys.argv[1], timeout=10).read().decode())\n"
    + "except urllib.error.HTTPError as exc:\n"
    + "    print('refused', exc.code, exc.read().decode())\n"
    + '    sys.exit(22)" '
)


@real
def test_real_a_listed_host_is_reached_through_the_proxy_and_nothing_else(
    place: Place, web: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sandbox.runtime, "check", found(HOW))
    box = Sandbox(place.policy({"enabled": True, "network": {"allow": ["127.0.0.1"]}}))
    try:
        allowed = box.wrap(FETCH + f"http://127.0.0.1:{web}/listed", place.project)
        assert run(allowed, place) == (0, "hello from the test server: /listed\n")

        blocked = box.wrap(FETCH + "http://blocked.invalid/", place.project)
        code, output = run(blocked, place)
        assert code == 22
        assert "refused 403 Locus Code sandbox: blocked.invalid is not on" in output
        assert blocked is not None
        note = box.explain(output, blocked, exit_code=code)
        assert note is not None
        assert "blocked.invalid is not on the allow list (sandbox.network)" in note

        # Past the proxy there is no way: not even to the host the list names.
        direct = box.wrap(CONNECT.format(port=web), place.project)
        code, output = run(direct, place)
        assert code != 0 and "reached" not in output
    finally:
        box.close()


@real
def test_real_other_programs_are_out_of_reach(place: Place) -> None:
    if HOW == sandbox.MAC:
        code, output = inside(place, f"kill -0 {os.getpid()}")
        assert code != 0 and refused(output)
        # The programs macOS runs as root would have to leave the sandbox to start.
        for program in ("/usr/bin/top -l 1 -n 1", "/bin/ps -o comm= -p $$"):
            code, output = inside(place, program)
            assert code != 0 and refused(output), program
    else:
        if shutil.which("ps"):
            assert inside(place, "ps -o comm= -p $$")[0] == 0
        # On Linux the command sees its own processes and no others. A
        # program this test starts is told apart by what it was started
        # with, not by its number: a number means another process inside.
        mark = f"locus-code-test-{os.getpid()}-{time.time_ns()}"
        listed = f"cat /proc/[0-9]*/cmdline 2>/dev/null | tr '\\0' ' ' | grep -c '[l]{mark[1:]}'"
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)", mark])
        try:
            seen = subprocess.run(listed, shell=True, capture_output=True, text=True, check=False)
            assert seen.stdout.split() == ["1"], "outside the sandbox the program is listed"
            code, output = inside(place, f"ls -d /proc/[0-9]* | wc -l; {listed}")
        finally:
            other.kill()
            other.wait()
        assert output.split() == [output.split()[0], "0"], output
        assert int(output.split()[0]) < 10
    # Its own children it may stop.
    code, output = inside(place, "sleep 30 & kill $! && wait; echo stopped")
    assert "stopped" in output
    assert not refused(output)


@real
def test_real_this_machines_sandbox_is_tried_and_holds(home: Path, forget: None) -> None:
    result = sandbox.check(again=True)
    assert result == Found(HOW), result.reason
    assert json.loads((home / "sandbox" / "proven.json").read_text())["held"] is True
    did, said = sandbox.probe(HOW, scratch=home / "probe")
    assert said == ""
    assert did is not None
    # Every case was tried, and each came out as this machine's sandbox must have it.
    assert set(did) == set(HELD)
    assert {name: did[name] for name in sandbox.runtime.refused_by(HOW)} == dict.fromkeys(
        sandbox.runtime.refused_by(HOW), False
    )
    assert {name: did[name] for name in sandbox.runtime.ALLOWED} == dict.fromkeys(
        sandbox.runtime.ALLOWED, True
    )
    assert sandbox.available() == HOW
    assert sandbox.unavailable_reason() == ""


@real
def test_real_the_sessions_sandbox_from_settings_to_a_refused_command(
    place: Place, forget: None
) -> None:
    box = Sandbox(place.policy({"enabled": True, "excluded": ["docker"]}))
    assert box.on and box.how == HOW
    outside = place.base / "outside.txt"
    wrapped = box.wrap(f"echo x > {outside}; echo y > inside.txt", place.project)
    code, output = run(wrapped, place)
    assert wrapped is not None
    assert not outside.exists()
    assert (place.project / "inside.txt").exists()
    note = box.explain(output, wrapped, exit_code=code or 1)
    assert note is not None and str(outside) in note
    assert box.wrap("docker ps", place.project) is None
    assert box.switch(False) is None
    assert box.wrap("echo x", place.project) is None
