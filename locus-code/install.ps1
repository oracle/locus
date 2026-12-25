# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
#
# Installs Locus Code with one command, in PowerShell. The machine needs no
# Python and no Node.js, and nothing needs an administrator: everything goes
# under the home folder.
#
#   irm https://raw.githubusercontent.com/oracle/locus/main/locus-code/install.ps1 | iex
#
# On Windows it runs in Windows PowerShell 5.1 and in PowerShell 7. In
# PowerShell 7 on macOS and Linux it installs what install.sh installs, and
# puts `locus` on the PATH of PowerShell.
#
# A line that ends in `| iex` takes no options. They go to the script as a
# block:
#
#   & ([scriptblock]::Create((irm https://raw.githubusercontent.com/oracle/locus/main/locus-code/install.ps1))) -Uninstall
#
#   -Version <number>           install that version, not the one this script names
#   -Force                      also over a `locus` this installer did not write
#   -Uninstall                  remove what was installed
#
#   LOCUS_CODE_VERSION          the same as -Version
#   LOCUS_CODE_PREFIX           where Locus Code goes   (default %LOCALAPPDATA%\Programs\locus-code)
#   LOCUS_CODE_BIN              where the command goes  (default the folder `bin` in there)
#   LOCUS_CODE_DOWNLOADS        where the releases are fetched from
#   LOCUS_CODE_NO_MODIFY_PATH   set to 1 to leave your PATH, and your PowerShell profile, as they are
#
# The whole script is one block that takes its options from the line before
# it: half a script that arrives is not a script, and does nothing. What the
# block defines is gone when it ends. It leaves $LASTEXITCODE at 0 when it
# did its work. When it cannot go on it says why in plain words and leaves
# $LASTEXITCODE at 1; it ends the PowerShell it runs in (with status 1) only
# when that PowerShell was started to run a command, as
# `powershell -Command "irm ... | iex"` is, and never a person's own window.
, @($args) | & {
    $ErrorActionPreference = "Stop"
    $ProgressPreference = "SilentlyContinue"
    $options = @($input)[0]

    # The release this script installs. It moves with each release of Locus Code.
    $LocusCodeVersion = "1.3.0"
    $Downloads = "https://github.com/oracle/locus/releases/download"
    $Releases = "https://github.com/oracle/locus/releases"
    $ShellInstaller = "https://raw.githubusercontent.com/oracle/locus/main/locus-code/install.sh"
    $Mark = "Locus Code launcher, written by its installer."
    $PathMark = "Locus Code: puts its command on the PATH. Written by its installer."
    # The longest path inside the download, in characters: its build holds it to this.
    $Longest = 160

    # --- shared with scripts/standalone-install.ps1: tests/test_powershell_install.py keeps the two the same ---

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

    # --- end of the part shared with scripts/standalone-install.ps1 ---

    function Usage {
        Say "Installs Locus Code: the command ``locus``, with its own Python and Node.js."
        Say ""
        Say "  irm https://raw.githubusercontent.com/oracle/locus/main/locus-code/install.ps1 | iex"
        Say ""
        Say "Options, when the script is run as a block:"
        Say "  & ([scriptblock]::Create((irm <the same address>))) -Uninstall"
        Say ""
        Say "  -Version <number>           install that version, not $LocusCodeVersion"
        Say "  -Force                      also over a ``locus`` this installer did not write"
        Say "  -Uninstall                  remove what was installed"
        Say ""
        Say "  LOCUS_CODE_VERSION          the same as -Version"
        Say "  LOCUS_CODE_PREFIX           where Locus Code goes"
        Say "  LOCUS_CODE_BIN              where the command goes"
        Say "  LOCUS_CODE_DOWNLOADS        where the releases are fetched from"
        Say "  LOCUS_CODE_NO_MODIFY_PATH   set to 1 to leave your PATH as it is"
    }

    # fetch <address> <file> <shown>: with a progress bar when a person watches.
    function Fetch([string]$Address, [string]$File, [bool]$Watched) {
        if ($Address -like "file://*") {
            Copy-Item -LiteralPath ([Uri]$Address).LocalPath -Destination $File
            return
        }
        $curl = Join-Path $env:SystemRoot "System32\curl.exe"
        if (Test-Path -LiteralPath $curl) {
            $bar = "-sS"
            if ($Watched -and [Environment]::UserInteractive -and -not [Console]::IsErrorRedirected) { $bar = "-#" }
            & $curl -fL $bar --proto "=https" --proto-redir "=https" --retry 2 -o $File $Address
            if ($LASTEXITCODE -ne 0) { throw "curl ended with status $LASTEXITCODE" }
            return
        }
        # An older Windows PowerShell offers the web only old protocols unless told otherwise.
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
        # Windows PowerShell goes wherever a server sends it on to, https or
        # not, and has no option for the rule curl is given above. So each
        # address is asked for by itself, and the next one is checked here.
        $next = $Address
        foreach ($hop in 0..10) {
            if ($next -notlike "https://*") { throw "an address that is not https was not fetched" }
            $sent = Fetch-Once $next $File
            if (-not $sent) { return }
            $next = (New-Object Uri ([Uri]$next), $sent).AbsoluteUri
        }
        throw "the download was sent on too many times"
    }

    # One request that follows nothing: the address the server sends on to,
    # or "" when what it sent is now in <file>.
    function Fetch-Once([string]$Address, [string]$File) {
        $request = [Net.HttpWebRequest]::Create($Address)
        $request.AllowAutoRedirect = $false
        $request.UserAgent = "locus-code-install"
        $response = $request.GetResponse()
        try {
            $status = [int]$response.StatusCode
            if ($status -ge 300 -and $status -lt 400) {
                $sent = [string]$response.Headers["Location"]
                if (-not $sent) { throw "the server sent the download on, and did not say where" }
                return $sent
            }
            $out = [IO.File]::Create($File)
            try { $response.GetResponseStream().CopyTo($out) }
            finally { $out.Dispose() }
            return ""
        } finally {
            $response.Close()
        }
    }

    # The checksum the release names for a file, or "" when it names none.
    function Named-Checksum([string]$Sums, [string]$File) {
        foreach ($line in (Get-Content -LiteralPath $Sums)) {
            $parts = $line.Trim() -split "\s+", 2
            if ($parts.Count -eq 2 -and $parts[1].TrimStart("*") -eq $File) { return $parts[0].ToLowerInvariant() }
        }
        return ""
    }

    # The SHA-256 of a file, in small letters. Worked out here, and not by
    # Get-FileHash: that one is not found in a Windows PowerShell that was
    # started from within PowerShell 7.
    function Get-Sha256([string]$File) {
        $sha = [Security.Cryptography.SHA256]::Create()
        $data = [IO.File]::OpenRead($File)
        try {
            return ([BitConverter]::ToString($sha.ComputeHash($data)) -replace "-", "").ToLowerInvariant()
        } finally {
            $data.Close()
            $sha.Dispose()
        }
    }

    function Unpack([string]$Archive, [string]$Into) {
        $tar = Join-Path $env:SystemRoot "System32\tar.exe"
        if (Test-Path -LiteralPath $tar) {
            & $tar -xf $Archive -C $Into
            if ($LASTEXITCODE -ne 0) { Fail "the download could not be unpacked. Nothing was installed." }
            return
        }
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        [IO.Compression.ZipFile]::ExtractToDirectory($Archive, $Into)
    }

    # ---------------------------------------------- macOS and Linux --
    # PowerShell is one of several shells there, and the installer for those
    # systems is install.sh. It is handed what was asked for here; what is
    # PowerShell's own is the PATH of PowerShell, kept in its profile.

    function Profile-Line([string]$Folder) {
        $named = "'" + $Folder.Replace("'", "''") + "'"
        return "if ((`$env:PATH -split [IO.Path]::PathSeparator) -notcontains $named) { `$env:PATH = $named + [IO.Path]::PathSeparator + `$env:PATH }  # $PathMark"
    }

    # True when the profile was changed.
    function Set-ProfileLine([string]$File, [string]$Line) {
        $lines = @()
        if (Test-Path -LiteralPath $File) { $lines = @(Get-Content -LiteralPath $File) }
        if ($lines -contains $Line) { return $false }
        $kept = @($lines | Where-Object { $_ -notlike "*$PathMark*" })
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $File) | Out-Null
        Set-Content -LiteralPath $File -Value (@($kept) + $Line)
        return $true
    }

    # True when a line of this installer was taken out of the profile.
    function Clear-ProfileLine([string]$File) {
        if (-not (Test-Path -LiteralPath $File)) { return $false }
        $lines = @(Get-Content -LiteralPath $File)
        $kept = @($lines | Where-Object { $_ -notlike "*$PathMark*" })
        if ($kept.Count -eq $lines.Count) { return $false }
        if (@($kept | Where-Object { $_.Trim() -ne "" }).Count -eq 0) { Remove-Item -LiteralPath $File -Force }
        else { Set-Content -LiteralPath $File -Value $kept }
        return $true
    }

    function Install-WithShell([string[]]$Told, [bool]$Removing) {
        $bin = $env:LOCUS_CODE_BIN
        if (-not $bin) { $bin = Join-Path $HOME ".local/bin" }
        $bin = Full $bin
        $keepPath = $env:LOCUS_CODE_NO_MODIFY_PATH -eq "1"
        $profileFile = $PROFILE.CurrentUserAllHosts
        $separator = [IO.Path]::PathSeparator

        $from = $env:LOCUS_CODE_INSTALL_SH
        if (-not $from) { $from = $ShellInstaller }
        if (Test-Path -LiteralPath $from -PathType Leaf) {
            $script = Get-Content -LiteralPath $from -Raw
        } elseif ($from -like "https://*") {
            try { $script = [string](Invoke-RestMethod -Uri $from) }
            catch { Fail "the installer for macOS and Linux did not arrive: $from" }
        } else {
            Fail "LOCUS_CODE_INSTALL_SH is not an https address or a file: $from"
        }

        $listed = ($env:PATH -split $separator) -contains $bin
        if (-not $Removing -and -not $keepPath -and -not $listed) {
            # Before it runs: it then finds the folder on the PATH, and does
            # not explain how to put it there in another shell's words.
            $env:PATH = $bin + $separator + $env:PATH
        }
        $script | & /bin/sh -s -- @Told
        if ($LASTEXITCODE -ne 0) { Fail "nothing more was done: the installer for macOS and Linux ended with status $LASTEXITCODE." }
        if ($keepPath) { return }

        if ($Removing) {
            if (Clear-ProfileLine $profileFile) {
                Say "Took the line for $(Shown $bin) out of your PowerShell profile, $(Shown $profileFile)."
            }
            return
        }
        if (Set-ProfileLine $profileFile (Profile-Line $bin)) {
            Say ""
            Say "$(Shown $bin) is on the PATH of PowerShell: in this one now, and in every new one"
            Say "(a line in your profile, $(Shown $profileFile))."
        }
    }

    # ------------------------------------------------------ Windows --

    function Install-OnWindows([string]$Version, [string]$Base, [bool]$Forced) {
        $kind = "windows-x64"
        $machine = $env:PROCESSOR_ARCHITEW6432
        if (-not $machine) { $machine = $env:PROCESSOR_ARCHITECTURE }
        if ($machine -ne "AMD64" -and $machine -ne "ARM64") {
            Fail "there is no download for this kind of machine ($machine).
  With Python 3.11 or later, the wheel on $Releases installs with pipx."
        }
        # Windows 11 on ARM runs programs built for x64; Windows 10 on ARM does not.
        if ($machine -eq "ARM64" -and [Environment]::OSVersion.Version.Build -lt 22000) {
            Fail "this Windows on ARM does not run programs built for x64, and the download is one.
  Windows 11 does. With Python 3.11 or later, the wheel on $Releases installs with pipx."
        }

        Assert-Fits
        $name = "locus-code-$Version-$kind"
        $from = $Base.TrimEnd("/") + "/locus-code-v$Version"
        # Unpacked beside its place, so that installing it is a rename and not
        # a second copy. A folder an interrupted run left behind goes first.
        New-Item -ItemType Directory -Force -Path $Prefix | Out-Null
        # Its name is short: with the download's own folder in it, it is as
        # deep as the folder the download's installer puts the copy together in.
        $work = Join-Path $Prefix ".dl"
        if (Test-Path -LiteralPath $work) { Remove-Folder $work }
        New-Item -ItemType Directory -Path $work | Out-Null
        try {
            Say "Locus Code $Version for $kind"
            $sums = Join-Path $work "SHA256SUMS"
            try { Fetch "$from/SHA256SUMS" $sums $false }
            catch {
                Fail "release $Version was not found.
  The releases are listed on $Releases"
            }
            $expected = Named-Checksum $sums "$name.zip"
            if ($expected -eq "") {
                Fail "release $Version has no download for $kind.
  With Python 3.11 or later, its wheel on $Releases installs with pipx."
            }

            Say "Downloading $name.zip"
            $archive = Join-Path $work "$name.zip"
            try { Fetch "$from/$name.zip" $archive $true }
            catch { Fail "the download did not arrive: $from/$name.zip" }
            if ((Get-Sha256 $archive) -ne $expected) {
                Fail "the download does not match the checksum its release names.
  Nothing was installed. Try again; if it happens twice, report it on
  https://github.com/oracle/locus/issues"
            }

            Unpack $archive $work
            Remove-Item -LiteralPath $archive -Force
            $root = Join-Path $work "locus-code"
            $script = Join-Path $root "install.ps1"
            if (-not (Test-Path -LiteralPath $script -PathType Leaf)) {
                Fail "the download holds no installer. Nothing was installed."
            }
            # Its text is run as a block of this PowerShell: a script file is
            # not, on a machine whose rule is that script files do not run.
            $inner = [scriptblock]::Create((Get-Content -LiteralPath $script -Raw))
            if ($Forced) { & $inner -Move -InSession -From $root -Force }
            else { & $inner -Move -InSession -From $root }
        } finally {
            if (Test-Path -LiteralPath $work) { Remove-Folder $work }
            Remove-IfEmpty $Prefix
        }
    }

    # ------------------------------------------------------ the work --

    # Whether this PowerShell was started to run a command and then end, as
    # `powershell -Command "..."` is. A person's own window was not.
    function Started-ForACommand {
        $given = @([Environment]::GetCommandLineArgs() | Select-Object -Skip 1)
        $runs = $false
        foreach ($one in $given) {
            if ($one -notmatch "^[-/](.+)$") { continue }
            $name = $Matches[1].ToLowerInvariant()
            if ($name.Length -ge 3 -and "noexit".StartsWith($name)) { return $false }
            if ($name -eq "ec" -or $name -eq "cwa") { $runs = $true }
            foreach ($full in "command", "commandwithargs", "file", "encodedcommand") {
                if ($full.StartsWith($name)) { $runs = $true }
            }
            if ($name.Length -ge 4 -and "noninteractive".StartsWith($name)) { $runs = $true }
        }
        return $runs
    }

    try {
        $version = $env:LOCUS_CODE_VERSION
        $named = $false
        $forced = $false
        $removing = $false
        for ($at = 0; $at -lt $options.Count; $at++) {
            $option = [string]$options[$at]
            if ($option -match "^--?version$") {
                if ($at + 1 -ge $options.Count) { Fail "-Version needs a number" }
                $at++
                $version = [string]$options[$at]
                $named = $true
            } elseif ($option -match "^--?version[=:](.*)$") {
                $version = $Matches[1]
                $named = $true
            } elseif ($option -match "^--?force$") {
                $forced = $true
            } elseif ($option -match "^--?uninstall$") {
                $removing = $true
            } elseif ($option -match "^(-h|-\?|--?help)$") {
                Usage
                $global:LASTEXITCODE = 0
                return
            } else {
                Fail "unknown option: $option (see -Help)"
            }
        }
        if (-not $version) { $version = $LocusCodeVersion }
        if ($version -notmatch "^[0-9A-Za-z.+-]+$") { Fail "not a version: $version" }
        $base = $env:LOCUS_CODE_DOWNLOADS
        if (-not $base) { $base = $Downloads }
        # Only https, or a folder on this machine: nothing arrives unencrypted.
        if ($base -notmatch "^(https|file)://") { Fail "LOCUS_CODE_DOWNLOADS is not an https address: $base" }

        if ($PSVersionTable.PSVersion.Major -ge 6 -and -not $IsWindows) {
            $told = @()
            if ($named) { $told += @("--version", $version) }
            if ($forced) { $told += "--force" }
            if ($removing) { $told += "--uninstall" }
            Install-WithShell $told $removing
            $global:LASTEXITCODE = 0
            return
        }

        if ($PSVersionTable.PSVersion.Major -lt 5) {
            Fail "this needs Windows PowerShell 5.1, which Windows 10 and 11 come with, or PowerShell 7."
        }
        if ($ExecutionContext.SessionState.LanguageMode -ne "FullLanguage") {
            Fail "a rule of this machine restricts what PowerShell may do (language mode $($ExecutionContext.SessionState.LanguageMode)),`n  and the installer cannot work within it. With Python 3.11 or later, the wheel`n  on $Releases installs with pipx."
        }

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
        $InSession = $true

        if ($removing) { Uninstall-LocusCode } else { Install-OnWindows $version $base $forced }
        $global:LASTEXITCODE = 0
    } catch {
        $said = [string]$_.Exception.Message
        if ($said -notlike "install:*") {
            $said = "install: it stopped on an error it did not expect. Nothing more was done.`n  $said`n  $($_.InvocationInfo.PositionMessage)"
        }
        Write-Host $said -ForegroundColor Red
        $global:LASTEXITCODE = 1
        $ends = $false
        try { $ends = Started-ForACommand } catch { }
        if ($ends) { exit 1 }
    }
}
