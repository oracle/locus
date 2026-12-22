# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
#
# Installs Locus Code on Windows from the download that carries its own Python
# and Node.js. The machine needs neither, and nothing needs an administrator:
# everything goes under the home folder.
#
#   install.cmd                  install what lies next to this script
#   install.cmd -Force           also over a `locus` this installer did not write
#   install.cmd -Uninstall       remove what this script installed
#
#   LOCUS_CODE_PREFIX            where Locus Code goes   (default %LOCALAPPDATA%\Programs\locus-code)
#   LOCUS_CODE_BIN               where the command goes  (default the folder `bin` in there)
#   LOCUS_CODE_NO_MODIFY_PATH    set to 1 to leave your PATH as it is
#
# install.cmd starts this script whatever the machine's rule on script files
# is. The one-line installer (install.ps1 in the repository) runs it as well,
# and tells it where the download lies.
param(
    [switch]$Force,
    [switch]$Uninstall,
    # Take the files out of the download, not a copy of them.
    [switch]$Move,
    [switch]$Help,
    # Where the download lies: the folder of this script, when it is run as a file.
    [string]$From = "",
    # This PowerShell is the person's own window, not one started to run this script.
    [switch]$InSession
)

$ErrorActionPreference = "Stop"
$Mark = "Locus Code launcher, written by its installer."
# The longest path a file has inside the download: LONGEST_WINDOWS in standalone.py.
$Longest = 160

# --- shared with install.ps1: tests/test_powershell_install.py keeps the two the same ---

function Say([string]$Text = "") { Write-Host $Text }
function Fail([string]$Text) { throw "install: $Text" }

# A folder named in full, whether or not it exists yet.
function Full([string]$Path) {
    return $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Path).TrimEnd("\")
}

# A path the way a person reads it: under the home folder it starts with "~".
function Shown([string]$Path) {
    $homeFolder = $env:USERPROFILE
    if (-not $homeFolder) { $homeFolder = $HOME }
    $slash = [string][IO.Path]::DirectorySeparatorChar
    $homeFolder = ([string]$homeFolder).TrimEnd($slash)
    if ($homeFolder -and $Path.StartsWith($homeFolder + $slash, [StringComparison]::OrdinalIgnoreCase)) {
        return "~" + $Path.Substring($homeFolder.Length)
    }
    return $Path
}

function Test-Ours([string]$File) {
    if (-not (Test-Path -LiteralPath $File -PathType Leaf)) { return $false }
    return [bool](Select-String -LiteralPath $File -SimpleMatch -Pattern $Mark -Quiet)
}

# Whether a program of this copy is running: Windows does not let go of its file.
function Test-InUse([string]$Folder) {
    foreach ($program in "python\python.exe", "node\node.exe") {
        $file = Join-Path $Folder $program
        if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { continue }
        try {
            $held = [IO.File]::Open($file, [IO.FileMode]::Open, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
            $held.Close()
        } catch {
            return $true
        }
    }
    return $false
}

function Remove-Folder([string]$Folder) {
    try {
        [IO.Directory]::Delete($Folder, $true)
    } catch {
        Remove-Item -LiteralPath $Folder -Recurse -Force
    }
}

# A folder goes only when nothing else is in it.
function Remove-IfEmpty([string]$Folder) {
    if (-not (Test-Path -LiteralPath $Folder -PathType Container)) { return }
    if (@(Get-ChildItem -LiteralPath $Folder -Force).Count -eq 0) {
        Remove-Item -LiteralPath $Folder -Force
    }
}

# ------------------------------------------------------------ the PATH --
# The PATH of the person is kept in the registry. It is read and written as it
# is stored, so that a %NAME% in it stays a %NAME%.

function Same-Folder([string]$One, [string]$Other) {
    $first = [Environment]::ExpandEnvironmentVariables($One).Trim('"').TrimEnd("\")
    $second = [Environment]::ExpandEnvironmentVariables($Other).Trim('"').TrimEnd("\")
    return $first -ieq $second
}

function Test-Listed([string]$Folder, [string]$List) {
    foreach ($entry in ($List -split ";")) {
        if ($entry -ne "" -and (Same-Folder $entry $Folder)) { return $true }
    }
    return $false
}

function Get-UserPath {
    $key = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey("Environment")
    if ($null -eq $key) { return "" }
    try {
        $kept = [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames
        return [string]$key.GetValue("Path", "", $kept)
    } finally {
        $key.Close()
    }
}

function Set-UserPath([string]$Value) {
    $key = [Microsoft.Win32.Registry]::CurrentUser.CreateSubKey("Environment")
    try {
        if ($Value -eq "") {
            $key.DeleteValue("Path", $false)
        } else {
            $kind = [Microsoft.Win32.RegistryValueKind]::ExpandString
            if ($key.GetValueNames() -contains "Path") { $kind = $key.GetValueKind("Path") }
            $key.SetValue("Path", $Value, $kind)
        }
    } finally {
        $key.Close()
    }
    # Programs that are running (the desktop, which starts new terminals) are
    # told that the environment changed. Removing a name that is not there
    # changes nothing and sends that notice.
    [Environment]::SetEnvironmentVariable("LOCUS_CODE_PATH_NOTICE", $null, "User")
}

# True when the folder was put on the person's PATH, false when it was there.
function Add-ToUserPath([string]$Folder) {
    $current = Get-UserPath
    if (Test-Listed $Folder $current) { return $false }
    if ($current -eq "") { Set-UserPath $Folder } else { Set-UserPath "$Folder;$current" }
    return $true
}

# True when the folder was taken off the person's PATH. The rest stays letter
# for letter as it was, an empty entry included.
function Remove-FromUserPath([string]$Folder) {
    $current = Get-UserPath
    if (-not (Test-Listed $Folder $current)) { return $false }
    $kept = @($current -split ";" | Where-Object { $_ -eq "" -or -not (Same-Folder $_ $Folder) })
    Set-UserPath ($kept -join ";")
    return $true
}

function Test-LongPaths {
    try {
        $set = Get-ItemProperty -LiteralPath "HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem" -Name LongPathsEnabled
        return $set.LongPathsEnabled -eq 1
    } catch {
        return $false
    }
}

# Windows stops at paths of 260 characters unless the system is set otherwise.
# The copy is put together in a folder beside its place whose name is a little
# longer, so that one is counted.
function Assert-Fits {
    if (("$Place.new".Length + 1 + $Longest) -ge 260 -and -not (Test-LongPaths)) {
        Fail "$Place is too deep a folder.`n  Windows stops at paths of 260 characters, and Locus Code needs $Longest of them inside`n  its own folder. Choose a shorter one with LOCUS_CODE_PREFIX, for example C:\locus-code."
    }
}

function Uninstall-LocusCode {
    if ((Test-Path -LiteralPath $Place) -and (Test-InUse $Place)) {
        Fail "Locus Code is running from $(Shown $Place).`n  Close its sessions, then run this again. Nothing was removed."
    }
    foreach ($file in $Command, $Also) {
        if (-not (Test-Path -LiteralPath $file)) { continue }
        if (Test-Ours $file) {
            Remove-Item -LiteralPath $file -Force
            Say "Removed $(Shown $file)"
        } else {
            Say "Left $(Shown $file) alone: this installer did not write it."
        }
    }
    if (Test-Path -LiteralPath $Place) {
        Remove-Folder $Place
        Say "Removed $(Shown $Place)"
    }
    Remove-IfEmpty $Bin
    Remove-IfEmpty $Prefix
    # The PATH loses the folder only when the folder itself is gone.
    if (-not $KeepPath -and -not (Test-Path -LiteralPath $Bin)) {
        if (Remove-FromUserPath $Bin) { Say "Took $(Shown $Bin) off your PATH." }
        if ($InSession) {
            $env:Path = (@($env:Path -split ";" | Where-Object { $_ -ne "" -and -not (Same-Folder $_ $Bin) }) -join ";")
        }
    }
    Say "Your sessions, settings and sign-ins in ~\.locus were not touched."
}

# --- end of the part shared with install.ps1 ---

function Usage {
    Say "Installs Locus Code from the download that carries its own Python and Node.js."
    Say ""
    Say "  install.cmd                  install what lies next to this script"
    Say "  install.cmd -Force           also over a ``locus`` this installer did not write"
    Say "  install.cmd -Uninstall       remove what this script installed"
    Say ""
    Say "  LOCUS_CODE_PREFIX            where Locus Code goes   (default %LOCALAPPDATA%\Programs\locus-code)"
    Say "  LOCUS_CODE_BIN               where the command goes  (default the folder ``bin`` in there)"
    Say "  LOCUS_CODE_NO_MODIFY_PATH    set to 1 to leave your PATH as it is"
}

# ------------------------------------------------------------ the parts --

# The way from the folder of the command to the launcher, written so that the
# command holds no folder name of its own where that can be avoided: cmd reads
# such a file in the code page of the console, not in the letters it was
# written in.
function Launcher-From([string]$Folder, [string]$File) {
    $from = $Folder.TrimEnd("\").Split("\")
    $to = $File.Split("\")
    if ($from[0] -ine $to[0] -or $from[0] -eq "") { return $File }
    $same = 0
    while ($same -lt $from.Length -and $same -lt $to.Length -and $from[$same] -ieq $to[$same]) { $same++ }
    $steps = @()
    for ($up = $same; $up -lt $from.Length; $up++) { $steps += ".." }
    $steps += $to[$same..($to.Length - 1)]
    return "%~dp0" + ($steps -join "\")
}

function Write-Command([string]$File, [string]$Folder, [string]$Launcher, [string]$First = "") {
    $target = (Launcher-From $Folder $Launcher).Replace("%", "%%").Replace("%%~dp0", "%~dp0")
    if ($target -match "[^\x20-\x7E]") {
        Fail "the command cannot name $Launcher from $Folder.
  Put both on one drive, or choose folders whose names are plain letters, with
  LOCUS_CODE_PREFIX and LOCUS_CODE_BIN."
    }
    $words = ""
    if ($First -ne "") { $words = " $First" }
    $text = "@echo off`r`nrem $Mark`r`n`"$target`"$words %*`r`n"
    [IO.File]::WriteAllText($File, $text, (New-Object Text.ASCIIEncoding))
}

# Moving a folder that was written a moment ago can be refused for as long
# as an antivirus program reads it: it is tried a few times.
function Move-Folder([string]$From, [string]$To) {
    for ($tried = 1; ; $tried++) {
        try {
            Move-Item -LiteralPath $From -Destination $To
            return
        } catch {
            if ($tried -ge 5) { throw }
            Start-Sleep -Seconds 2
        }
    }
}

function Install-LocusCode {
    $here = $From
    if ($here -eq "") { $here = $PSScriptRoot }
    if (-not $here) { Fail "say where the download lies with -From" }
    $here = Full $here
    foreach ($part in "bin\locus.cmd", "python\python.exe", "node\node.exe") {
        if (-not (Test-Path -LiteralPath (Join-Path $here $part))) {
            Fail "$part is missing next to this script: unpack the whole download"
        }
    }

    # The download is built for one kind of machine, named in the file beside this script.
    $want = ""
    $named = Join-Path $here "PLATFORM"
    if (Test-Path -LiteralPath $named) { $want = (Get-Content -LiteralPath $named -Raw).Trim() }
    if ($want -ne "" -and $want -ne "windows-x64") {
        Fail "this download is for $want, and this machine runs Windows.
  Take the download for windows-x64."
    }
    $machine = $env:PROCESSOR_ARCHITEW6432
    if (-not $machine) { $machine = $env:PROCESSOR_ARCHITECTURE }
    if ($machine -eq "x86") { Fail "this is a 32-bit Windows, and Locus Code needs a 64-bit one." }

    if ((Test-Path -LiteralPath $Command) -and -not (Test-Ours $Command) -and -not $Force) {
        Fail "$Command exists and was not written by this installer.
  Move it away, choose another folder with LOCUS_CODE_BIN, or pass -Force to replace it."
    }
    Assert-Fits
    if ((Test-Path -LiteralPath $Place) -and (Test-InUse $Place)) {
        Fail "Locus Code is running from $(Shown $Place).
  Close its sessions, then run this again. Nothing was changed."
    }

    Say "Installing Locus Code into $(Shown $Place)"
    New-Item -ItemType Directory -Force -Path $Prefix, $Bin | Out-Null
    $new = "$Place.new"
    if (Test-Path -LiteralPath $new) { Remove-Folder $new }
    New-Item -ItemType Directory -Path $new | Out-Null
    # Moved when asked to: the one-line installer unpacks the download beside
    # its place, and a move is then a rename. Copied otherwise.
    foreach ($part in "bin", "python", "node", "licenses", "PLATFORM") {
        $source = Join-Path $here $part
        if (-not (Test-Path -LiteralPath $source)) { continue }
        if ($Move) { Move-Item -LiteralPath $source -Destination $new }
        else { Copy-Item -LiteralPath $source -Destination $new -Recurse }
    }
    if (Test-Path -LiteralPath $Place) { Remove-Folder $Place }
    Move-Folder $new $Place

    Write-Command $Command $Bin (Join-Path $Place "bin\locus.cmd")
    # The same program under a name that is only its own: the Locus SDK's
    # `locus`, found first in a project's environment, starts Locus Code
    # through it. One that somebody else put there stays, unless -Force.
    if ((Test-Path -LiteralPath $Also) -and -not (Test-Ours $Also) -and -not $Force) {
        Say "Left $(Shown $Also) alone: this installer did not write it."
    } else {
        Write-Command $Also $Bin (Join-Path $Place "bin\locus.cmd") "code"
    }

    Say ""
    & $Command --version
    if ($LASTEXITCODE -ne 0) {
        Fail "the installed command did not start.
  An antivirus program can hold back a program it has not seen before: allow
  it there, then run this again."
    }
    Say "Installed: $(Shown $Command)"

    $listed = Test-Listed $Bin $env:Path
    if ($KeepPath) {
        if (-not $listed) {
            Say ""
            Say "$(Shown $Bin) is not on your PATH. Add it there to start Locus Code as ``locus``."
        }
    } else {
        $added = Add-ToUserPath $Bin
        if ($InSession -and -not $listed) { $env:Path = "$Bin;$env:Path" }
        if ($added -or -not $listed) {
            Say ""
            if ($InSession) {
                Say "$(Shown $Bin) is on your PATH: in this window now, and in every new one."
            } else {
                Say "$(Shown $Bin) is on your PATH. Open a new terminal for it to take effect."
            }
        }
    }

    Say ""
    Say "Start it in a project:"
    Say "    cd your-project"
    Say "    locus"
}

if ($Help) { Usage; return }

$local = $env:LOCALAPPDATA
if (-not $local) { $local = Join-Path $env:USERPROFILE "AppData\Local" }
$Prefix = $env:LOCUS_CODE_PREFIX
if (-not $Prefix) { $Prefix = Join-Path $local "Programs\locus-code" }
$Prefix = Full $Prefix
$Bin = $env:LOCUS_CODE_BIN
if (-not $Bin) { $Bin = Join-Path $Prefix "bin" }
$Bin = Full $Bin
$Command = Join-Path $Bin "locus.cmd"
$Also = Join-Path $Bin "locus-code.cmd"
$Place = Join-Path $Prefix "standalone"
$KeepPath = $env:LOCUS_CODE_NO_MODIFY_PATH -eq "1"

try {
    if ($Uninstall) { Uninstall-LocusCode } else { Install-LocusCode }
} catch {
    # Run by the one-line installer in a person's own PowerShell: that one
    # says what went wrong, and does not end the PowerShell.
    if ($InSession) { throw }
    Write-Host ([string]$_.Exception.Message) -ForegroundColor Red
    exit 1
}
