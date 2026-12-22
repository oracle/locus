# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The installers for PowerShell: ``install.ps1``, and the one inside the Windows download.

In PowerShell 7 on macOS and Linux ``install.ps1`` hands over to
``install.sh``. That half is run here against a made-up ``install.sh``, so
that no test downloads anything: what it passes on, and what it does to the
PATH of PowerShell.

The Windows half is installed for real, on Windows, by ``scripts/release.py
--standalone --check`` and ``scripts/try-install.ps1``. Here it is held to
what its text says, and on Windows to what it does before anything is
unpacked.
"""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import tempfile
import textwrap
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parent.parent
ONE_LINE = ROOT / "install.ps1"
INSIDE = ROOT / "scripts" / "standalone-install.ps1"
TRY = ROOT / "scripts" / "try-install.ps1"
SHELL_ONE_LINE = ROOT / "install.sh"

WINDOWS = os.name == "nt"
PWSH = shutil.which("pwsh")
PATH_MARK = "Locus Code: puts its command on the PATH. Written by its installer."

handover = pytest.mark.skipif(
    WINDOWS or PWSH is None, reason="needs PowerShell 7 on macOS or Linux"
)
on_windows = pytest.mark.skipif(not WINDOWS, reason="what install.ps1 does on Windows")

# In the place of install.sh: it says what it was started with, and whether
# the folder of the command was on the PATH it was given.
FAKE_INSTALL_SH = """#!/bin/sh
printf 'args=%s\\n' "$*" >> "$HOME/ran"
case ":$PATH:" in
  *":$HOME/.local/bin:"*) printf 'listed\\n' >> "$HOME/ran" ;;
esac
printf 'installed by install.sh\\n'
exit "${FAKE_STATUS:-0}"
"""


def plain(text: str) -> str:
    """``text`` without the colours a terminal is asked for."""
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


def as_block(script: Path) -> str:
    """The form of the install line that takes options."""
    return f"& ([scriptblock]::Create((Get-Content -Raw -LiteralPath '{script}')))"


def as_piped(script: Path) -> str:
    """What ``irm <address> | iex`` does, with the text read from a file."""
    return f"Get-Content -Raw -LiteralPath '{script}' | Invoke-Expression"


@pytest.fixture
def standalone() -> ModuleType:
    spec = importlib.util.spec_from_file_location("standalone", ROOT / "scripts" / "standalone.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ------------------------------------------------------------ what they say --


@pytest.mark.parametrize("script", [ONE_LINE, INSIDE, TRY], ids=lambda path: path.name)
def test_the_scripts_are_plain_ascii(script: Path) -> None:
    """Windows PowerShell 5.1 reads a script in the machine's own code page."""
    data = script.read_bytes()

    assert data.isascii()
    assert b"\r" not in data
    assert b"\t" not in data


def shared(script: Path, other: str) -> str:
    """The part of ``script`` it shares with ``other``, without its indentation."""
    lines = [line.strip() for line in script.read_text(encoding="ascii").splitlines()]
    first = next(
        at for at, line in enumerate(lines) if line.startswith(f"# --- shared with {other}:")
    )
    last = lines.index(f"# --- end of the part shared with {other} ---")
    lines = script.read_text(encoding="ascii").splitlines()
    return textwrap.dedent("\n".join(lines[first + 1 : last]))


def test_the_two_installers_share_one_text_for_what_both_do() -> None:
    """The download's installer and the one-line one take the PATH back the same way."""
    one = shared(ONE_LINE, "scripts/standalone-install.ps1")
    other = shared(INSIDE, "install.ps1")

    assert one == other
    for name in ("Uninstall-LocusCode", "Add-ToUserPath", "Remove-FromUserPath", "Assert-Fits"):
        assert f"function {name}" in one


def test_both_installers_allow_for_the_longest_path_the_build_allows(
    standalone: ModuleType,
) -> None:
    for script in (ONE_LINE, INSIDE):
        found = re.search(r"^\s*\$Longest = (\d+)$", script.read_text(encoding="ascii"), re.M)
        assert found is not None, script.name
        assert int(found.group(1)) == standalone.LONGEST_WINDOWS


def test_the_one_line_installer_asks_for_the_download_the_build_makes(
    standalone: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    text = ONE_LINE.read_text(encoding="ascii")
    tag = standalone.platform_tag("Windows", "AMD64")[0]
    monkeypatch.setattr(standalone, "WINDOWS", True)
    monkeypatch.setattr(standalone, "platform_tag", lambda: (tag, "win-x64"))

    assert f'$kind = "{tag}"' in text
    assert standalone.found("0.1.0").name == f"locus-code-0.1.0-{tag}.zip"
    assert '$name = "locus-code-$Version-$kind"' in text
    assert f'Join-Path $work "{standalone.TOP_WINDOWS}"' in text
    assert f'$want -ne "{tag}"' in INSIDE.read_text(encoding="ascii")


def test_it_fetches_from_where_install_sh_fetches_and_marks_its_command_alike() -> None:
    posix = SHELL_ONE_LINE.read_text(encoding="utf-8")
    text = ONE_LINE.read_text(encoding="ascii")
    downloads = re.search(r'^DOWNLOADS="([^"]+)"', posix, re.M)
    mark = re.search(r'^MARK="# ([^"]+)"', posix, re.M)
    assert downloads is not None
    assert mark is not None

    assert f'$Downloads = "{downloads.group(1)}"' in text
    for script in (ONE_LINE, INSIDE):
        assert f'$Mark = "{mark.group(1)}"' in script.read_text(encoding="ascii")
    for name in ("VERSION", "PREFIX", "BIN", "DOWNLOADS"):
        assert f"LOCUS_CODE_{name}" in posix
        assert f"LOCUS_CODE_{name}" in text


def test_it_ends_only_a_powershell_that_was_started_to_run_it() -> None:
    """``exit`` in a line a person pasted would close the window they pasted it into."""
    lines = [
        line.strip()
        for line in ONE_LINE.read_text(encoding="ascii").splitlines()
        if re.search(r"\bexit\b", line) and not line.strip().startswith("#")
    ]

    assert lines == ["if ($ends) { exit 1 }"]


# ---------------------------------------- PowerShell 7 on macOS and Linux --


class Person:
    """A home folder of its own, and PowerShell 7 started in it."""

    def __init__(self, tmp: Path) -> None:
        self.home = tmp / "person"
        self.home.mkdir()
        self.bin = self.home / ".local" / "bin"
        self.profile = self.home / ".config" / "powershell" / "profile.ps1"
        self.installer = tmp / "install.sh"
        self.installer.write_text(FAKE_INSTALL_SH, encoding="utf-8")

    def run(
        self, command: str, *, profile: bool = False, **more: str
    ) -> subprocess.CompletedProcess:
        assert PWSH is not None
        start = [PWSH, "-NoLogo"] if profile else [PWSH, "-NoLogo", "-NoProfile"]
        return subprocess.run(
            [*start, "-Command", command],
            env={
                "HOME": str(self.home),
                "PATH": "/usr/bin:/bin",
                "LANG": "en_US.UTF-8",
                "NO_COLOR": "1",
                "POWERSHELL_TELEMETRY_OPTOUT": "1",
                "POWERSHELL_UPDATECHECK": "Off",
                "LOCUS_CODE_INSTALL_SH": str(self.installer),
                **more,
            },
            cwd=self.home,
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )

    def piped(self, **more: str) -> subprocess.CompletedProcess:
        return self.run(as_piped(ONE_LINE), **more)

    def block(self, options: str, **more: str) -> subprocess.CompletedProcess:
        return self.run(f"{as_block(ONE_LINE)} {options}", **more)

    def asked(self) -> list[str]:
        """What the made-up install.sh was started with, run by run."""
        ran = self.home / "ran"
        return ran.read_text(encoding="utf-8").splitlines() if ran.exists() else []

    def lines(self) -> list[str]:
        if not self.profile.exists():
            return []
        return self.profile.read_text(encoding="utf-8").splitlines()


@pytest.fixture
def person(tmp_path: Path) -> Person:
    return Person(tmp_path)


@handover
def test_in_powershell_on_macos_and_linux_it_hands_over_to_install_sh(person: Person) -> None:
    done = person.piped()

    assert done.returncode == 0, done.stdout + done.stderr
    assert "installed by install.sh" in done.stdout
    # Nothing was asked for, so nothing is passed on: install.sh installs the
    # version it names itself. The folder of the command was on the PATH it
    # ran with, so it had no advice to give in another shell's words.
    assert person.asked() == ["args=", "listed"]
    assert "~/.local/bin is on the PATH of PowerShell" in plain(done.stdout)
    assert "~/.config/powershell/profile.ps1" in plain(done.stdout)


@handover
def test_a_new_powershell_finds_the_command_and_the_profile_gets_one_line(person: Person) -> None:
    person.piped()
    again = person.piped()

    assert again.returncode == 0, again.stdout + again.stderr
    assert [line for line in person.lines() if PATH_MARK in line] == person.lines()
    assert len(person.lines()) == 1
    assert "is on the PATH of PowerShell" not in again.stdout, "said once, when it was done"
    new = person.run("$env:PATH", profile=True)
    folders = new.stdout.strip().split(":")
    assert folders[0] == str(person.bin)
    assert folders.count(str(person.bin)) == 1


@handover
def test_what_the_profile_held_stays_and_uninstall_takes_back_its_own_line(
    person: Person,
) -> None:
    person.profile.parent.mkdir(parents=True)
    person.profile.write_text("$mine = 1\n", encoding="utf-8")

    person.piped()

    assert person.lines()[0] == "$mine = 1"
    assert len(person.lines()) == 2

    gone = person.block("-Uninstall")

    assert gone.returncode == 0, gone.stdout + gone.stderr
    assert person.asked()[-1] == "args=--uninstall"
    assert person.lines() == ["$mine = 1"]
    assert "out of your PowerShell profile, ~/.config/powershell/profile.ps1" in plain(gone.stdout)


@handover
def test_a_profile_that_held_nothing_else_goes_with_the_uninstall(person: Person) -> None:
    person.piped()
    assert person.profile.is_file()

    person.block("-Uninstall")

    assert not person.profile.exists()


@handover
def test_options_are_passed_on_in_the_words_install_sh_knows(person: Person) -> None:
    done = person.block("-Version 9.9.9 -Force")

    assert done.returncode == 0, done.stdout + done.stderr
    assert person.asked()[0] == "args=--version 9.9.9 --force"

    # The way install.sh itself is told is understood too.
    person.block("--version 9.9.8")

    assert "args=--version 9.9.8" in person.asked()


@handover
def test_the_path_of_powershell_is_left_alone_when_asked(person: Person) -> None:
    done = person.piped(LOCUS_CODE_NO_MODIFY_PATH="1")

    assert done.returncode == 0, done.stdout + done.stderr
    assert person.asked() == ["args="]
    assert not person.profile.exists()


@handover
@pytest.mark.parametrize(
    ("options", "setting", "said"),
    [
        ("-Version '1.0 rm'", {}, "install: not a version: 1.0 rm"),
        ("-Nope", {}, "install: unknown option: -Nope"),
        ("-Version", {}, "install: -Version needs a number"),
        (
            "",
            {"LOCUS_CODE_DOWNLOADS": "http://example.com/releases"},
            "install: LOCUS_CODE_DOWNLOADS is not an https address",
        ),
        (
            "",
            {"LOCUS_CODE_INSTALL_SH": "http://example.com/install.sh"},
            "install: LOCUS_CODE_INSTALL_SH is not an https address or a file",
        ),
    ],
)
def test_what_it_cannot_do_is_said_in_plain_words_and_nothing_runs(
    person: Person, options: str, setting: dict[str, str], said: str
) -> None:
    done = person.block(options, **setting)
    told = plain(done.stdout + done.stderr)

    assert done.returncode == 1, "a line run by a script has to see that it failed"
    assert said in told
    # Not PowerShell's own account of an error, with the line of the script it came from.
    assert "Line |" not in told
    assert "At line" not in told
    assert person.asked() == []
    assert not person.profile.exists()


@handover
def test_an_install_sh_that_fails_fails_the_line_and_leaves_the_profile(person: Person) -> None:
    done = person.piped(FAKE_STATUS="3")

    assert done.returncode == 1
    assert "ended with status 3" in plain(done.stdout)
    assert not person.profile.exists()


@handover
def test_a_failure_does_not_end_a_powershell_that_goes_on(person: Person) -> None:
    """A person's own window stays open: it is told the status, and goes on."""
    assert PWSH is not None
    typed = f'{as_block(ONE_LINE)} -Nope\n"still here, status $LASTEXITCODE"\n'
    done = subprocess.run(
        [PWSH, "-NoLogo", "-NoProfile", "-NoExit", "-Command", "-"],
        input=typed,
        env={"HOME": str(person.home), "PATH": "/usr/bin:/bin", "NO_COLOR": "1"},
        cwd=person.home,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )

    assert "install: unknown option: -Nope" in plain(done.stdout)
    assert "still here, status 1" in done.stdout


@handover
def test_half_a_script_does_nothing(person: Person, tmp_path: Path) -> None:
    """A download that breaks off must not run the part that arrived."""
    text = ONE_LINE.read_text(encoding="ascii")
    start = text.index(", @($args) | & {")
    half = tmp_path / "half.ps1"
    for cut in (*range(start + 20, len(text) - 2, (len(text) - start) // 5), len(text) - 2):
        half.write_text(text[:cut], encoding="ascii")

        person.run(as_piped(half))

        assert person.asked() == [], f"the first {cut} characters ran"
        assert not person.profile.exists()


@handover
def test_help_explains_it_and_installs_nothing(person: Person) -> None:
    done = person.block("-Help")

    assert done.returncode == 0, done.stdout + done.stderr
    line = "irm https://raw.githubusercontent.com/oracle/locus/main/locus-code/install.ps1 | iex"
    assert line in done.stdout
    assert "-Uninstall" in done.stdout
    assert person.asked() == []


# ----------------------------------------------------------------- Windows --

SHELLS = [shell for shell in (shutil.which("powershell"), shutil.which("pwsh")) if shell]
each_shell = pytest.mark.parametrize(
    "shell", SHELLS if WINDOWS else [], ids=lambda shell: Path(shell).stem
)


@pytest.fixture
def place() -> Iterator[Path]:
    """A folder with a short name: a path ends at 260 characters on Windows."""
    folder = Path(tempfile.mkdtemp(prefix="lc")).resolve()
    yield folder
    shutil.rmtree(folder, ignore_errors=True)


def windows(shell: str, options: str, place: Path, **more: str) -> subprocess.CompletedProcess:
    """``install.ps1`` in ``shell``, with its folders under ``place`` and the PATH left alone."""
    env = {name: value for name, value in os.environ.items() if not name.startswith("LOCUS_")}
    # Each PowerShell finds its own modules, as it does in a new terminal.
    env.pop("PSModulePath", None)
    env.update(
        LOCUS_CODE_PREFIX=str(place / "app"),
        LOCUS_CODE_BIN=str(place / "bin"),
        LOCUS_CODE_NO_MODIFY_PATH="1",
        **more,
    )
    return subprocess.run(
        [shell, "-NoLogo", "-NoProfile", "-Command", f"{as_block(ONE_LINE)} {options}"],
        env=env,
        cwd=place,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
        check=False,
    )


def release(place: Path, version: str, files: dict[str, bytes], sums: str) -> str:
    """A release laid out in a folder; the address ``LOCUS_CODE_DOWNLOADS`` takes for it."""
    folder = place / "rel" / f"locus-code-v{version}"
    folder.mkdir(parents=True)
    for name, content in files.items():
        (folder / name).write_bytes(content)
    (folder / "SHA256SUMS").write_bytes(sums.encode("ascii"))
    return (place / "rel").as_uri()


@on_windows
@each_shell
def test_on_windows_it_explains_itself_and_refuses_what_it_does_not_know(
    shell: str, place: Path
) -> None:
    helped = windows(shell, "-Help", place)

    assert helped.returncode == 0, helped.stdout + helped.stderr
    assert "| iex" in helped.stdout

    unknown = windows(shell, "-Nope", place)

    assert unknown.returncode == 1
    assert "install: unknown option: -Nope" in plain(unknown.stdout)
    assert not (place / "app").exists()


@on_windows
@each_shell
def test_on_windows_a_download_that_does_not_match_its_checksum_is_not_unpacked(
    shell: str, place: Path
) -> None:
    name = "locus-code-9.9.9-windows-x64.zip"
    downloads = release(place, "9.9.9", {name: b"not what was published"}, f"{'0' * 64}  {name}\n")

    done = windows(shell, "-Version 9.9.9", place, LOCUS_CODE_DOWNLOADS=downloads)

    assert done.returncode == 1
    assert "does not match the checksum" in plain(done.stdout)
    assert not (place / "app").exists(), "nothing was left where the install would go"
    assert not (place / "bin").exists()


@on_windows
@each_shell
def test_on_windows_a_release_without_its_download_says_so(shell: str, place: Path) -> None:
    downloads = release(place, "9.9.9", {}, f"{'0' * 64}  locus-code-9.9.9-linux-x64.tar.gz\n")

    done = windows(shell, "-Version 9.9.9", place, LOCUS_CODE_DOWNLOADS=downloads)

    assert done.returncode == 1
    assert "release 9.9.9 has no download for windows-x64" in plain(done.stdout)

    missing = windows(shell, "-Version 9.9.8", place, LOCUS_CODE_DOWNLOADS=downloads)

    assert missing.returncode == 1
    assert "release 9.9.8 was not found" in plain(missing.stdout)
    assert not (place / "app").exists()


@on_windows
@each_shell
def test_on_windows_uninstall_with_nothing_installed_changes_nothing(
    shell: str, place: Path
) -> None:
    done = windows(shell, "-Uninstall", place)

    assert done.returncode == 0, done.stdout + done.stderr
    assert "were not touched" in done.stdout
    assert sorted(path.name for path in place.iterdir()) == []
