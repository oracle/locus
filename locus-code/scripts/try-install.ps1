# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
#
# Installs Locus Code on a Windows machine the way a person does, tries it,
# and takes it off again. It is run by the PowerShell that is being tried:
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\try-install.ps1 -Downloads <address>
#   pwsh -NoProfile -File scripts\try-install.ps1 -Downloads <address>
#
#   -Downloads <address>   where the releases are: an https address, or file:///... for a
#                          release laid out in a folder as locus-code-v<version>\<its files>
#   -Version <number>      the release to install, when not the one install.ps1 names
#
# It takes Python, Node.js and Git off the PATH, runs install.ps1 as
# `irm ... | iex` runs it, starts `locus` here and in a new cmd, Windows
# PowerShell and PowerShell 7, installs a second time over the first, and
# uninstalls. It stops at the first thing that is not as it should be.
#
# Unlike the check in scripts/release.py, it installs where a person's install
# goes and changes the PATH of the person, to see both done and undone. It is
# therefore for a machine that is thrown away afterwards, and runs only on a
# runner of GitHub Actions unless -OnThisMachine is passed.
param(
    [Parameter(Mandatory = $true)][string]$Downloads,
    [string]$Version = "",
    [switch]$OnThisMachine
)

$ErrorActionPreference = "Stop"

function Say([string]$Text = "") { Write-Host $Text }
function Stop([string]$Text) { throw "try-install: $Text" }

# The PATH of the person as the registry holds it: its text, and its kind.
function Get-StoredPath {
    $key = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey("Environment")
    try {
        if ($null -eq $key -or -not ($key.GetValueNames() -contains "Path")) { return @("", "none") }
        $kept = [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames
        return @([string]$key.GetValue("Path", "", $kept), [string]$key.GetValueKind("Path"))
    } finally {
        if ($null -ne $key) { $key.Close() }
    }
}

# What a line said and how it ended, in a program started with the PATH a new
# terminal gets.
function In-NewTerminal([string]$Program, [string[]]$Arguments) {
    $kept = $env:Path
    $env:Path = "$Bare;" + [Environment]::ExpandEnvironmentVariables((Get-StoredPath)[0])
    try {
        $said = (& $Program @Arguments | Out-String)
        return @($LASTEXITCODE, $said)
    } finally {
        $env:Path = $kept
    }
}

if ($env:GITHUB_ACTIONS -ne "true" -and -not $OnThisMachine) {
    Stop "this changes the PATH of the person and installs under %LOCALAPPDATA%. It is for a machine that is thrown away afterwards; pass -OnThisMachine to run it here."
}
if ([Environment]::OSVersion.Platform -ne "Win32NT") { Stop "this is for Windows." }

$Installer = Join-Path (Split-Path -Parent $PSScriptRoot) "install.ps1"
$Prefix = Join-Path $env:LOCALAPPDATA "Programs\locus-code"
$Bin = Join-Path $Prefix "bin"
$Command = Join-Path $Bin "locus.cmd"
$Bare = "$env:SystemRoot\System32;$env:SystemRoot;$env:SystemRoot\System32\Wbem;$env:SystemRoot\System32\WindowsPowerShell\v1.0"
$Seven = (Get-Command pwsh -ErrorAction SilentlyContinue).Source
$Name = "PowerShell $($PSVersionTable.PSVersion)"

if (Test-Path -LiteralPath $Prefix) { Stop "$Prefix exists already: Locus Code is installed here." }
$before = Get-StoredPath

# A session of its own, and nothing of the machine's own Python or Node.js.
$scratch = Join-Path ([IO.Path]::GetTempPath()) ("lc-try-" + [IO.Path]::GetRandomFileName().Substring(0, 6))
$project = Join-Path $scratch "project"
New-Item -ItemType Directory -Force -Path $project | Out-Null
Set-Content -LiteralPath (Join-Path $project "README.md") -Value "# Project", "", "A small calculator."
foreach ($variable in "LOCUS_CODE_PREFIX", "LOCUS_CODE_BIN", "LOCUS_CODE_NO_MODIFY_PATH", "LOCUS_CODE_VERSION",
    "LOCUS_CODE_NODE", "PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV", "NODE_PATH") {
    Remove-Item -LiteralPath "Env:\$variable" -ErrorAction SilentlyContinue
}
$env:LOCUS_CODE_HOME = Join-Path $scratch "locus-home"
$env:LOCUS_CODE_OFFLINE = "1"
$env:LOCUS_CODE_DEMO_DELAY = "0"
$env:LOCUS_CODE_DOWNLOADS = $Downloads
if ($Version -ne "") { $env:LOCUS_CODE_VERSION = $Version }
$env:Path = $Bare
foreach ($program in "python", "node", "git") {
    if (Get-Command $program -ErrorAction SilentlyContinue) { Stop "$program is still on the PATH." }
}

Say "Trying install.ps1 in $Name, with no Python, Node.js or Git on the PATH"
$text = Get-Content -Raw -LiteralPath $Installer
$global:LASTEXITCODE = 99
$text | Invoke-Expression
if ($LASTEXITCODE -ne 0) { Stop "the one-line installer ended with status $LASTEXITCODE." }
if (-not (Test-Path -LiteralPath $Command -PathType Leaf)) { Stop "$Command was not written." }
$found = (Get-Command locus -ErrorAction SilentlyContinue).Source
if ($found -ine $Command) { Stop "``locus`` is not found in this PowerShell after the install: $found" }
$stored = Get-StoredPath
if (($stored[0] -split ";")[0] -ine $Bin) { Stop "the PATH of the person does not start with $Bin`: $($stored[0])" }
if ($before[1] -ne "none" -and $stored[1] -ne $before[1]) { Stop "the PATH changed its kind: $($before[1]) to $($stored[1])" }
Say "  irm ... | iex          installed; ``locus`` is found here, and the PATH of the person names $Bin"

Push-Location -LiteralPath $project
try {
    $said = (locus --version | Out-String)
    if ($LASTEXITCODE -ne 0 -or $said -notmatch "Locus Code \d") { Stop "``locus --version`` said ($LASTEXITCODE): $said" }
    Say "  locus --version        $($said.Trim())"
    $said = (locus -p "read README.md" -m demo:coder | Out-String)
    if ($LASTEXITCODE -ne 0 -or $said -notmatch "README\.md") { Stop "a session failed ($LASTEXITCODE): $said" }
    Say "  locus -p ...           a session ran, with the built-in demo model"
    $said = (locus doctor | Out-String)
    foreach ($part in "python", "node") {
        $line = @($said -split "`n" | Where-Object { " $_ " -cmatch " $part " })[0]
        if (-not $line -or $line.IndexOf($Prefix, [StringComparison]::OrdinalIgnoreCase) -lt 0) {
            Stop "``locus doctor`` does not run on the download's own $part`: $line"
        }
    }
    Say "  locus doctor           Python and Node.js are the download's own"
    # The second name: the Locus SDK's `locus` starts Locus Code through it.
    $also = (Get-Command locus-code -ErrorAction SilentlyContinue).Source
    if ($also -ine (Join-Path $Bin "locus-code.cmd")) { Stop "``locus-code`` is not found in this PowerShell after the install: $also" }
    $said = (locus-code --version | Out-String)
    if ($LASTEXITCODE -ne 0 -or $said -notmatch "Locus Code \d") { Stop "``locus-code --version`` said ($LASTEXITCODE): $said" }
    $said = (locus-code -p "read README.md" -m demo:coder | Out-String)
    if ($LASTEXITCODE -ne 0 -or $said -notmatch "README\.md") { Stop "a session through ``locus-code`` failed ($LASTEXITCODE): $said" }
    Say "  locus-code             the same program, under the name that is only its own"
    # What it says about the option it does not know is not shown.
    $ErrorActionPreference = "SilentlyContinue"
    locus --no-such-option 2>$null | Out-Null
    $ErrorActionPreference = "Stop"
    if ($LASTEXITCODE -ne 2) { Stop "the exit status of ``locus`` did not come back: $LASTEXITCODE" }
    Say "  exit status            comes back"

    $terminals = @(
        @("cmd", (Join-Path $env:SystemRoot "System32\cmd.exe"), @("/d", "/c", "locus --version")),
        @("Windows PowerShell", (Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"),
            @("-NoLogo", "-NoProfile", "-Command", "locus --version"))
    )
    if ($Seven) { $terminals += , @("PowerShell 7", $Seven, @("-NoLogo", "-NoProfile", "-Command", "locus --version")) }
    foreach ($terminal in $terminals) {
        $done = In-NewTerminal $terminal[1] $terminal[2]
        if ($done[0] -ne 0 -or $done[1] -notmatch "Locus Code \d") {
            Stop "``locus --version`` in a new $($terminal[0]) said ($($done[0])): $($done[1])"
        }
        Say (("  a new $($terminal[0])").PadRight(27) + "finds ``locus`` on the PATH")
    }
} finally {
    Pop-Location
}

# A second time over the first, in the form that takes options.
$block = [scriptblock]::Create($text)
$global:LASTEXITCODE = 99
& $block
if ($LASTEXITCODE -ne 0) { Stop "installing over the first install ended with status $LASTEXITCODE." }
$again = Get-StoredPath
if ($again[0] -ne $stored[0]) { Stop "the second install changed the PATH again: $($again[0])" }
$said = (locus --version | Out-String)
if ($LASTEXITCODE -ne 0) { Stop "after the second install ``locus --version`` said: $said" }
Say "  installed again        over the first; the PATH was not changed a second time"

$global:LASTEXITCODE = 99
& $block -Uninstall
if ($LASTEXITCODE -ne 0) { Stop "-Uninstall ended with status $LASTEXITCODE." }
if (Test-Path -LiteralPath $Prefix) { Stop "-Uninstall left $Prefix behind." }
$after = Get-StoredPath
if ($after[0] -cne $before[0] -or $after[1] -ne $before[1]) {
    Stop "the PATH of the person is not as it was.`n  before ($($before[1])): $($before[0])`n  after  ($($after[1])): $($after[0])"
}
if (($env:Path -split ";") -contains $Bin) { Stop "the PATH of this PowerShell still names $Bin." }
if (Get-Command locus -ErrorAction SilentlyContinue) { Stop "``locus`` is still found after -Uninstall." }
if (Get-Command locus-code -ErrorAction SilentlyContinue) { Stop "``locus-code`` is still found after -Uninstall." }
Say "  -Uninstall             nothing left behind, and the PATH of the person is as it was"

Remove-Item -LiteralPath $scratch -Recurse -Force -ErrorAction SilentlyContinue
Say "Locus Code installs, runs and uninstalls in $Name."
