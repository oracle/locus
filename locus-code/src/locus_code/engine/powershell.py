# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""PowerShell as the shell a command runs in: which one, and how it is handed the command.

**Which one.** PowerShell 7 (``pwsh``) where it is installed, on any system.
On Windows, the Windows PowerShell 5.1 that every Windows has otherwise.
``LOCUS_CODE_POWERSHELL`` names another by its full path. A folder named
relative to the current directory is never searched: the current directory is
the project, and a project must not choose the shell.

**How the command travels.** As with Git Bash, the command line of the shell
is one fixed script and the command is in the environment: between this
process and the shell a command line is taken apart again, by rules that are
not PowerShell's. The script takes the variable out of the environment before
anything runs, so the command and the programs it starts do not inherit it.

**What the script settles.** No profile is read, so a command runs the same
on every machine. Output is UTF-8 and carries no colour codes. The exit code
is the last statement's: a program's own code, 1 for a PowerShell command
that failed, 0 otherwise, which is what ``sh -c`` gives. The execution policy
is left as the person has it: a script their own PowerShell refuses is
refused here too.
"""

from __future__ import annotations

import ntpath
import os
import posixpath
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass

from locus_code.engine.winpaths import on_windows

#: The variable that names the person's PowerShell when it is where nothing below looks.
POWERSHELL_VARIABLE = "LOCUS_CODE_POWERSHELL"

#: The variable the command is handed to the shell in.
COMMAND_VARIABLE = "LOCUS_CODE_COMMAND"

#: A variable of an environment holds this much on Windows, and no more.
MAX_COMMAND = 32_000

#: What PowerShell is started with. No double quote and no backslash in it:
#: it has to arrive as it is whatever takes the command line apart on the way.
RUN_FROM_ENVIRONMENT = (
    f"$__c = $env:{COMMAND_VARIABLE}; Remove-Item Env:{COMMAND_VARIABLE}; "
    "try { [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false) } catch { }; "
    "$OutputEncoding = [System.Text.UTF8Encoding]::new($false); "
    "$ProgressPreference = 'SilentlyContinue'; "
    "if ($PSStyle) { $PSStyle.OutputRendering = 'PlainText' }; "
    # The command is parsed alone first, so a mistake in it is reported as the
    # person's own text and not as the line added below it.
    "try { $null = [scriptblock]::Create($__c); "
    "$__s = [scriptblock]::Create($__c + [Environment]::NewLine + "
    "'$global:__locus_ok = $?') } "
    "catch { [Console]::Error.WriteLine($_.Exception.InnerException.Message); exit 1 }; "
    "$global:LASTEXITCODE = 0; $global:__locus_ok = $false; . $__s; "
    "if ($global:__locus_ok) { exit 0 }; "
    "if ($global:LASTEXITCODE) { exit $global:LASTEXITCODE }; exit 1"
)

ARGUMENTS = ("-NoLogo", "-NoProfile", "-NonInteractive", "-Command", RUN_FROM_ENVIRONMENT)

#: Set for the shell: PowerShell 7 writes its errors without colour codes.
QUIET = {"__SuppressAnsiEscapeSequences": "1"}

NOT_FOUND = (
    "No command was run. Commands are set to run in PowerShell, and no PowerShell was found "
    f"on this machine. Install PowerShell, or set {POWERSHELL_VARIABLE} to the full path of "
    "pwsh. The file tools work without it. Tell the user; do not try another way to run "
    "commands."
)

TOO_LONG = (
    f"No command was run: the command is longer than {MAX_COMMAND:,} characters, more than "
    "can be handed to PowerShell. Put the work in a script file and run that."
)


@dataclass(frozen=True)
class Found:
    """A PowerShell on this machine."""

    program: str
    #: PowerShell 7 or later. Windows PowerShell 5.1 has no ``&&`` and no ``||``.
    modern: bool

    @property
    def label(self) -> str:
        return "PowerShell 7" if self.modern else "Windows PowerShell 5.1"


def _folders(environ: Mapping[str, str], windows: bool) -> Iterator[str]:
    """The folders on ``PATH`` that are named in full."""
    path = ntpath if windows else posixpath
    for entry in environ.get("PATH", "").split(";" if windows else ":"):
        folder = entry.strip().strip('"')
        if folder and path.isabs(folder) and (not windows or ntpath.splitdrive(folder)[0]):
            yield folder


def _is_modern(program: str) -> bool:
    return ntpath.basename(program.replace("/", "\\")).lower().startswith("pwsh")


def find(environ: Mapping[str, str] | None = None, *, windows: bool | None = None) -> Found | None:
    """The PowerShell commands run in, or ``None`` when this machine has none."""
    environ = os.environ if environ is None else environ
    windows = on_windows() if windows is None else windows
    path = ntpath if windows else posixpath
    named = environ.get(POWERSHELL_VARIABLE, "").strip().strip('"')
    if named:
        if path.isabs(named) and os.path.isfile(named):
            return Found(named, _is_modern(named))
        return None
    for folder in _folders(environ, windows):
        candidate = path.join(folder, "pwsh.exe" if windows else "pwsh")
        if os.path.isfile(candidate):
            return Found(candidate, True)
    if windows:
        system = environ.get("SYSTEMROOT") or r"C:\Windows"
        candidate = ntpath.join(system, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
        if os.path.isfile(candidate):
            return Found(candidate, False)
    return None


def argv(found: Found) -> list[str]:
    """The command line that starts ``found`` on the command in its environment."""
    return [found.program, *ARGUMENTS]


def environment(env: Mapping[str, str], command: str, found: Found | None = None) -> dict[str, str]:
    """``env`` with ``command`` in it for the shell to take out."""
    merged = {**env, **QUIET, COMMAND_VARIABLE: command}
    if found is not None and not found.modern:
        _without_newer_modules(merged)
    return merged


#: A module folder of PowerShell 7: its own, the person's, or the machine's.
_NEWER_MODULES = re.compile(r"(^|[\\/])powershell[\\/](\d[^\\/]*[\\/])?modules[\\/]*$", re.I)


def _without_newer_modules(env: dict[str, str]) -> None:
    """Take the module folders of PowerShell 7 out of ``PSModulePath``.

    Locus Code started from PowerShell 7 inherits its module folders. Windows
    PowerShell 5.1 started with them finds the newer copies of its own modules
    first and cannot load them, so commands such as ``Get-ExecutionPolicy``
    and ``Expand-Archive`` fail. PowerShell 7 does the same clean-up when it
    starts Windows PowerShell itself.
    """
    for name in [name for name in env if name.upper() == "PSMODULEPATH"]:
        kept = [
            folder
            for folder in env[name].split(";")
            if folder.strip() and not _is_newer(folder.strip().strip('"'))
        ]
        if kept:
            env[name] = ";".join(kept)
        else:
            del env[name]  # Windows PowerShell then uses the folders it has by default


def _is_newer(folder: str) -> bool:
    if _NEWER_MODULES.search(folder):
        return True
    # The Modules folder beside a pwsh.exe, wherever that one was installed.
    return os.path.isfile(ntpath.join(ntpath.dirname(folder.rstrip("\\/")), "pwsh.exe"))
