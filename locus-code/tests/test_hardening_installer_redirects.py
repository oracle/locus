# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The installers keep a download on https, whichever program fetches it.

With curl, the installers name the rule in its options: https only, also for
an address a server sends the download on to. Where there is no curl,
``install.sh`` falls back to wget and ``install.ps1`` to PowerShell's own
request, and neither of those has such an option. So each address is asked for
by itself, and the next one is checked by the installer before it is asked.

Nothing here downloads anything. The shell half runs ``install.sh`` with a
stand-in ``wget`` that answers from a table and keeps what it was asked. The
PowerShell half runs the fetching of ``install.ps1`` with stand-ins of the
same kind, and its one real request against a server on this machine.
"""

from __future__ import annotations

import hashlib
import http.server
import io
import json
import os
import re
import shutil
import subprocess
import tarfile
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SHELL = ROOT / "install.sh"
POWERSHELL = ROOT / "install.ps1"


def _version() -> str:
    """The release ``install.sh`` names: the made-up download is that one."""
    found = re.search(r'^VERSION="([^"]+)"', SHELL.read_text(encoding="utf-8"), re.M)
    assert found is not None
    return found.group(1)


VERSION = _version()

WINDOWS = os.name == "nt"
PWSH = shutil.which("pwsh")
SHELLS = [shell for shell in (shutil.which("powershell"), PWSH) if shell]

posix = pytest.mark.skipif(
    os.name != "posix", reason="install.sh is the installer for macOS and Linux"
)
pwsh_elsewhere = pytest.mark.skipif(
    WINDOWS or PWSH is None,
    reason=(
        "runs the Windows half of install.ps1 with no curl.exe to be found, which takes "
        "PowerShell 7 on macOS or Linux: on Windows the real curl.exe would be started"
    ),
)

DOWNLOADS = "https://downloads.invalid/releases"
STORE = "https://store.invalid"
PLAIN = "http://store.invalid"

# ------------------------------------------------------------- install.sh --

# What install.sh starts besides the program that fetches. Linked into a folder
# of their own, so that the PATH of a run holds them and no curl.
NEEDED = (
    "sh", "uname", "sysctl", "ldd", "ls", "mktemp", "mkdir", "rm", "rmdir", "awk", "tar", "gzip",
    "sha256sum", "shasum", "openssl", "cut", "grep", "tr", "cat", "sed", "head", "tail", "cp",
    "mv", "chmod", "perl",
)  # fmt: skip

# In the place of wget. It answers from a table of `<address> to <address>` and
# `<address> file <path>` lines, and writes down each address it asks for.
# Without --max-redirect=0 it goes where it is sent, as wget does; with it, it
# shows the answer's headers and ends as wget does when it may follow no more.
WGET = r"""#!/bin/sh
case " $* " in
  *" --help "*) cat "$WGET_HELP"; exit 0 ;;
esac
out="" follows=20 address=""
while [ $# -gt 0 ]; do
  case "$1" in
    -O) out=$2; shift 2 ;;
    --max-redirect=*) follows=${1#--max-redirect=}; shift ;;
    -*) shift ;;
    *) address=$1; shift ;;
  esac
done
while :; do
  printf '%s\n' "$address" >> "$WGET_ASKED"
  answer=$(awk -v address="$address" '$1 == address { print $2 " " $3; exit }' "$WGET_TABLE")
  case "$answer" in
    "to "*)
      printf '  HTTP/1.1 302 Found\n  Location: %s\n  Content-Length: 0\n' "${answer#to }" >&2
      if [ "$follows" -le 0 ]; then
        printf '0 redirections exceeded.\n' >&2
        exit 8
      fi
      follows=$((follows - 1))
      address=${answer#to }
      ;;
    "file "*)
      printf '  HTTP/1.1 200 OK\n' >&2
      cat "${answer#file }" > "$out"
      exit 0
      ;;
    *)
      printf '  HTTP/1.1 404 Not Found\n' >&2
      exit 8
      ;;
  esac
done
"""

GNU_HELP = """GNU Wget, a non-interactive network retriever.
  -S,  --server-response           print server response
       --max-redirect              maximum redirections allowed per page
"""
OTHER_HELP = """Usage: wget [-cqS] [-O FILE] URL...
Retrieve files via HTTP or FTP
"""

# The installer inside a made-up download: it says that it ran.
INNER = """#!/bin/sh
printf 'ran\\n' > "$LOCUS_CODE_PREFIX.ran"
"""


def here() -> str:
    system = {"Darwin": "macos", "Linux": "linux"}[os.uname().sysname]
    machine = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x64", "amd64": "x64"}
    return f"{system}-{machine[os.uname().machine.lower()]}"


class Machine:
    """A machine without curl: a home folder, a made-up release, and the stand-in wget."""

    def __init__(self, tmp: Path, *, help_text: str = GNU_HELP) -> None:
        self.tmp = tmp
        self.name = f"locus-code-{VERSION}-{here()}"
        self.tools = tmp / "tools"
        self.tools.mkdir()
        for name in NEEDED:
            found = shutil.which(name)
            if found is not None:
                (self.tools / name).symlink_to(found)
        (self.tools / "wget").write_text(WGET, encoding="utf-8")
        (self.tools / "wget").chmod(0o755)
        (tmp / "help").write_text(help_text, encoding="utf-8")
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode="w:gz") as tar:
            body = INNER.encode()
            info = tarfile.TarInfo(f"{self.name}/install.sh")
            info.size, info.mode = len(body), 0o755
            tar.addfile(info, io.BytesIO(body))
        self.archive = tmp / "archive"
        self.archive.write_bytes(data.getvalue())
        self.sums = tmp / "sums"
        digest = hashlib.sha256(data.getvalue()).hexdigest()
        self.sums.write_text(f"{digest}  {self.name}.tar.gz\n", encoding="utf-8")
        self.table: list[str] = []

    @property
    def sums_address(self) -> str:
        return f"{DOWNLOADS}/locus-code-v{VERSION}/SHA256SUMS"

    @property
    def archive_address(self) -> str:
        return f"{DOWNLOADS}/locus-code-v{VERSION}/{self.name}.tar.gz"

    def sends(self, address: str, to: str) -> None:
        self.table.append(f"{address} to {to}")

    def holds(self, address: str, file: Path) -> None:
        self.table.append(f"{address} file {file}")

    def install(self, *, path: str | None = None, **more: str) -> subprocess.CompletedProcess[str]:
        (self.tmp / "table").write_text("\n".join(self.table) + "\n", encoding="utf-8")
        for folder in ("home", "tmp"):
            (self.tmp / folder).mkdir(exist_ok=True)
        return subprocess.run(
            ["/bin/sh", "-s", "--"],
            input=SHELL.read_text(encoding="utf-8"),
            env={
                "HOME": str(self.tmp / "home"),
                "PATH": path or str(self.tools),
                "TMPDIR": str(self.tmp / "tmp"),
                "LOCUS_CODE_DOWNLOADS": DOWNLOADS,
                "LOCUS_CODE_PREFIX": str(self.tmp / "app"),
                "LOCUS_CODE_BIN": str(self.tmp / "bin"),
                "WGET_TABLE": str(self.tmp / "table"),
                "WGET_ASKED": str(self.tmp / "asked"),
                "WGET_HELP": str(self.tmp / "help"),
                **more,
            },
            cwd=self.tmp,
            check=False,
            capture_output=True,
            text=True,
            timeout=120,
        )

    def asked(self) -> list[str]:
        """Each address the stand-in wget asked for, in order."""
        log = self.tmp / "asked"
        return log.read_text(encoding="utf-8").splitlines() if log.exists() else []

    def ran(self) -> bool:
        """Whether the installer inside the download was started."""
        return Path(f"{self.tmp / 'app'}.ran").exists()


@pytest.fixture
def machine(tmp_path: Path) -> Machine:
    return Machine(tmp_path)


@posix
def test_with_wget_a_download_sent_on_to_another_https_address_arrives(machine: Machine) -> None:
    machine.sends(machine.sums_address, f"{STORE}/sums")
    machine.holds(f"{STORE}/sums", machine.sums)
    machine.sends(machine.archive_address, f"{STORE}/archive")
    machine.holds(f"{STORE}/archive", machine.archive)

    done = machine.install()

    assert done.returncode == 0, done.stderr
    assert machine.ran()
    assert machine.asked() == [
        machine.sums_address,
        f"{STORE}/sums",
        machine.archive_address,
        f"{STORE}/archive",
    ]


@posix
def test_with_wget_the_checksums_are_not_fetched_from_an_address_that_is_not_https(
    machine: Machine,
) -> None:
    machine.sends(machine.sums_address, f"{PLAIN}/sums")
    machine.holds(f"{PLAIN}/sums", machine.sums)
    machine.holds(machine.archive_address, machine.archive)

    done = machine.install()

    assert machine.asked() == [machine.sums_address]
    assert done.returncode == 1
    assert not machine.ran()


@posix
def test_with_wget_the_download_is_not_fetched_from_an_address_that_is_not_https(
    machine: Machine,
) -> None:
    machine.holds(machine.sums_address, machine.sums)
    machine.sends(machine.archive_address, f"{STORE}/archive")
    machine.sends(f"{STORE}/archive", f"{PLAIN}/archive")
    machine.holds(f"{PLAIN}/archive", machine.archive)

    done = machine.install()

    assert machine.asked() == [machine.sums_address, machine.archive_address, f"{STORE}/archive"]
    assert done.returncode == 1
    assert "not https" in done.stderr
    assert "the download did not arrive" in done.stderr
    assert not machine.ran()
    assert not (machine.tmp / "app").exists()


@posix
def test_with_wget_an_address_on_the_same_server_is_followed_there(machine: Machine) -> None:
    machine.sends(machine.sums_address, "/kept/sums")
    machine.holds("https://downloads.invalid/kept/sums", machine.sums)
    machine.holds(machine.archive_address, machine.archive)

    done = machine.install()

    assert done.returncode == 0, done.stderr
    assert machine.asked()[:2] == [machine.sums_address, "https://downloads.invalid/kept/sums"]


@posix
def test_with_wget_a_server_that_sends_on_without_end_is_given_up_on(machine: Machine) -> None:
    machine.sends(machine.sums_address, f"{STORE}/round")
    machine.sends(f"{STORE}/round", machine.sums_address)

    done = machine.install()

    assert done.returncode == 1
    assert len(machine.asked()) <= 12
    assert not machine.ran()


@posix
def test_a_wget_that_cannot_be_told_to_follow_nothing_is_not_used(tmp_path: Path) -> None:
    machine = Machine(tmp_path, help_text=OTHER_HELP)
    machine.holds(machine.sums_address, machine.sums)
    machine.holds(machine.archive_address, machine.archive)

    done = machine.install()

    assert machine.asked() == []
    assert done.returncode == 1
    assert "curl" in done.stderr
    assert not machine.ran()


@posix
@pytest.mark.skipif(shutil.which("curl") is None, reason="needs curl")
def test_where_there_is_curl_it_is_curl_that_fetches(machine: Machine) -> None:
    curl = shutil.which("curl")
    assert curl is not None
    release = machine.tmp / "releases" / f"locus-code-v{VERSION}"
    release.mkdir(parents=True)
    shutil.copy(machine.sums, release / "SHA256SUMS")
    shutil.copy(machine.archive, release / f"{machine.name}.tar.gz")

    done = machine.install(
        path=f"{machine.tools}{os.pathsep}{Path(curl).parent}",
        LOCUS_CODE_DOWNLOADS=(machine.tmp / "releases").as_uri(),
    )

    assert done.returncode == 0, done.stderr
    assert machine.ran()
    assert machine.asked() == []


# ------------------------------------------------------------ install.ps1 --

# Reads the named functions out of install.ps1 and defines them here: the
# script itself is one block that installs, and these are tried by themselves.
LOAD = """
$ErrorActionPreference = "Stop"
$tokens = $null
$errors = $null
$tree = [System.Management.Automation.Language.Parser]::ParseFile(
    $env:INSTALLER, [ref]$tokens, [ref]$errors)
$wanted = $env:WANTED -split ","
$kind = [System.Management.Automation.Language.FunctionDefinitionAst]
$found = $tree.FindAll({ param($node) $node -is $kind -and $wanted -contains $node.Name }, $true)
foreach ($function in $found) { Invoke-Expression $function.Extent.Text }
"""

# In the place of what reaches the web. Both answer from a table and write down
# each address they ask for. The cmdlet goes where it is sent, as the one in
# Windows PowerShell does; the single request of the installer follows nothing.
STAND_INS = """
$table = Get-Content -Raw -LiteralPath $env:TABLE | ConvertFrom-Json -AsHashtable
function Invoke-WebRequest {
    param([string]$Uri, [string]$OutFile, [switch]$UseBasicParsing, [int]$MaximumRedirection = 5)
    $address = $Uri
    for ($hop = 0; $hop -le $MaximumRedirection; $hop++) {
        Add-Content -LiteralPath $env:ASKED -Value $address
        $answer = $table[$address]
        if ($null -eq $answer) { throw "404" }
        if (-not $answer.to) { Set-Content -LiteralPath $OutFile -Value $answer.body; return }
        $address = $answer.to
    }
    throw "sent on too often"
}
function Fetch-Once([string]$Address, [string]$File) {
    Add-Content -LiteralPath $env:ASKED -Value $Address
    $answer = $table[$Address]
    if ($null -eq $answer) { throw "404" }
    if ($answer.to) { return $answer.to }
    Set-Content -LiteralPath $File -Value $answer.body
    return ""
}
# No curl.exe is found under here, so the installer fetches by itself.
$env:SystemRoot = $env:EMPTY
try { Fetch $env:ADDRESS $env:OUT $false; Write-Output "arrived" }
catch { Write-Output "refused: $($_.Exception.Message)" }
"""

ONE_REQUEST = """
if (-not (Get-Command Fetch-Once -ErrorAction SilentlyContinue)) {
    Write-Output "install.ps1 has no request of its own that follows nothing"
    exit 1
}
$next = Fetch-Once $env:ADDRESS $env:OUT
Write-Output "next=[$next]"
"""


def powershell(shell: str, text: str, tmp: Path, **more: str) -> subprocess.CompletedProcess[str]:
    """``text`` run in ``shell`` after the functions named in ``WANTED`` were read."""
    script = tmp / "harness.ps1"
    script.write_text(LOAD + text, encoding="ascii")
    env = dict(os.environ) if WINDOWS else {"PATH": os.environ.get("PATH", ""), "HOME": str(tmp)}
    # Each PowerShell finds its own modules, and asks the server here directly.
    for name in [name for name in env if name.upper().endswith("_PROXY")]:
        del env[name]
    env.pop("PSModulePath", None)
    env.update(
        INSTALLER=str(POWERSHELL),
        NO_COLOR="1",
        POWERSHELL_TELEMETRY_OPTOUT="1",
        POWERSHELL_UPDATECHECK="Off",
        **more,
    )
    block = f"& ([scriptblock]::Create((Get-Content -Raw -LiteralPath '{script}')))"
    return subprocess.run(
        [shell, "-NoLogo", "-NoProfile", "-Command", block],
        env=env,
        cwd=tmp,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
        check=False,
    )


class Fallback:
    """The fetching of install.ps1 on a Windows without curl.exe, with the web stood in for."""

    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.table: dict[str, dict[str, str]] = {}
        (tmp / "empty").mkdir()

    def sends(self, address: str, to: str) -> None:
        self.table[address] = {"to": to}

    def holds(self, address: str, body: str) -> None:
        self.table[address] = {"body": body}

    def fetch(self, address: str) -> str:
        assert PWSH is not None
        (self.tmp / "table.json").write_text(json.dumps(self.table), encoding="utf-8")
        done = powershell(
            PWSH,
            STAND_INS,
            self.tmp,
            WANTED="Fetch",
            TABLE=str(self.tmp / "table.json"),
            ASKED=str(self.tmp / "asked"),
            EMPTY=str(self.tmp / "empty"),
            ADDRESS=address,
            OUT=str(self.tmp / "out"),
        )
        assert done.returncode == 0, done.stdout + done.stderr
        return done.stdout.strip()

    def asked(self) -> list[str]:
        log = self.tmp / "asked"
        return log.read_text(encoding="utf-8").splitlines() if log.exists() else []

    def arrived(self) -> str | None:
        out = self.tmp / "out"
        return out.read_text(encoding="utf-8").strip() if out.exists() else None


@pytest.fixture
def fallback(tmp_path: Path) -> Fallback:
    return Fallback(tmp_path)


@pwsh_elsewhere
def test_without_curl_exe_a_download_sent_on_to_another_https_address_arrives(
    fallback: Fallback,
) -> None:
    fallback.sends(f"{DOWNLOADS}/file", f"{STORE}/file")
    fallback.holds(f"{STORE}/file", "the download")

    said = fallback.fetch(f"{DOWNLOADS}/file")

    assert said == "arrived"
    assert fallback.asked() == [f"{DOWNLOADS}/file", f"{STORE}/file"]
    assert fallback.arrived() == "the download"


@pwsh_elsewhere
def test_without_curl_exe_nothing_is_fetched_from_an_address_that_is_not_https(
    fallback: Fallback,
) -> None:
    fallback.sends(f"{DOWNLOADS}/file", f"{PLAIN}/file")
    fallback.holds(f"{PLAIN}/file", "from somewhere else")

    said = fallback.fetch(f"{DOWNLOADS}/file")

    assert fallback.asked() == [f"{DOWNLOADS}/file"]
    assert said.startswith("refused:")
    assert "not https" in said
    assert fallback.arrived() is None


@pwsh_elsewhere
def test_without_curl_exe_a_first_address_that_is_not_https_is_not_asked(
    fallback: Fallback,
) -> None:
    fallback.holds(f"{PLAIN}/file", "from somewhere else")

    said = fallback.fetch(f"{PLAIN}/file")

    assert fallback.asked() == []
    assert said.startswith("refused:")


@pwsh_elsewhere
def test_without_curl_exe_an_address_on_the_same_server_is_followed_there(
    fallback: Fallback,
) -> None:
    fallback.sends(f"{DOWNLOADS}/file", "/kept/file")
    fallback.holds("https://downloads.invalid/kept/file", "the download")

    said = fallback.fetch(f"{DOWNLOADS}/file")

    assert said == "arrived"
    assert fallback.asked() == [f"{DOWNLOADS}/file", "https://downloads.invalid/kept/file"]


@pwsh_elsewhere
def test_without_curl_exe_a_server_that_sends_on_without_end_is_given_up_on(
    fallback: Fallback,
) -> None:
    fallback.sends(f"{DOWNLOADS}/file", f"{STORE}/round")
    fallback.sends(f"{STORE}/round", f"{DOWNLOADS}/file")

    said = fallback.fetch(f"{DOWNLOADS}/file")

    assert said.startswith("refused:")
    assert len(fallback.asked()) <= 12
    assert fallback.arrived() is None


class _Server(http.server.BaseHTTPRequestHandler):
    """``/sent-on`` sends on to ``/landed``; every path asked for is written down."""

    asked: list[str]

    def do_GET(self) -> None:
        self.asked.append(self.path)
        if self.path == "/sent-on":
            self.send_response(302)
            self.send_header("Location", "/landed")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        body = b"the download" if self.path == "/landed" else b""
        self.send_response(200 if body else 404)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        """Nothing is printed."""


@pytest.fixture
def server() -> Iterator[tuple[str, list[str]]]:
    """A server on this machine: its address, and the paths it was asked for."""
    asked: list[str] = []
    handler = type("Handler", (_Server,), {"asked": asked})
    listening = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=listening.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{listening.server_address[1]}", asked
    finally:
        listening.shutdown()
        listening.server_close()
        thread.join(timeout=10)


@pytest.mark.skipif(not SHELLS, reason="needs PowerShell")
@pytest.mark.parametrize("shell", SHELLS, ids=lambda shell: Path(shell).stem)
def test_the_one_request_of_the_installer_follows_nothing_by_itself(
    shell: str, tmp_path: Path, server: tuple[str, list[str]]
) -> None:
    """The loop that checks each next address rests on this: one request asks one address."""
    address, asked = server
    out = tmp_path / "out"
    file = str(out)

    sent_on = powershell(
        shell, ONE_REQUEST, tmp_path, WANTED="Fetch-Once", ADDRESS=f"{address}/sent-on", OUT=file
    )

    assert sent_on.returncode == 0, sent_on.stdout + sent_on.stderr
    assert sent_on.stdout.strip() == "next=[/landed]"
    assert asked == ["/sent-on"]

    landed = powershell(
        shell, ONE_REQUEST, tmp_path, WANTED="Fetch-Once", ADDRESS=f"{address}/landed", OUT=file
    )

    assert landed.returncode == 0, landed.stdout + landed.stderr
    assert landed.stdout.strip() == "next=[]"
    assert asked == ["/sent-on", "/landed"]
    assert out.read_bytes() == b"the download"


def test_the_windows_half_hands_no_address_to_a_cmdlet_that_goes_where_it_is_sent() -> None:
    """Held to its text, for the machines these tests do not run on."""
    text = POWERSHELL.read_text(encoding="utf-8")
    start = text.index("function Fetch(")
    fetch = text[start : text.index("\n    }\n", start)]

    assert "Invoke-WebRequest" not in fetch
    assert "Invoke-RestMethod" not in fetch
    assert "AllowAutoRedirect = $false" in text
