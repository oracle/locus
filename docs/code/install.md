---
description: "Install Locus Code with one command on macOS, Linux and Windows. The download brings its own Python and Node.js, is checked, and needs no administrator."
---

# Install Locus Code

One command installs the `locus` command on macOS, on Linux and on Windows.
npm and pipx install the same program on a machine that already has Node.js
and Python:

=== "macOS"

    ```bash
    curl -fsSL https://raw.githubusercontent.com/oracle/locus/main/locus-code/install.sh | sh
    ```

=== "Linux"

    ```bash
    curl -fsSL https://raw.githubusercontent.com/oracle/locus/main/locus-code/install.sh | sh
    ```

=== "Windows"

    In PowerShell:

    ```powershell
    irm https://raw.githubusercontent.com/oracle/locus/main/locus-code/install.ps1 | iex
    ```

=== "npm"

    ```bash
    npm install -g https://github.com/oracle/locus/releases/download/locus-code-v1.3.0/locus-code-1.3.0.tgz
    ```

=== "pipx"

    ```bash
    pipx install https://github.com/oracle/locus/releases/download/locus-code-v1.3.0/locus_code-1.3.0-py3-none-any.whl
    ```

Then start it in a project:

```bash
cd your-project
locus
```

With the one command the machine needs no Python and no Node.js, and
nothing needs an administrator. The download brings both, for the kind of
machine it runs on. The requirements of npm and pipx, a Python version and
a Node.js version, are under [Other ways to install](#other-ways-to-install).

## Choose your system

| System | Machines | Install with |
|---|---|---|
| [macOS](#macos) | Apple silicon, Intel | the one command |
| [Linux](#linux) on glibc | x64, ARM | the one command |
| Linux on musl, such as Alpine | x64, ARM | [the Python package](#with-pipx) |
| [Windows](#windows) 10 and 11 | x64 | the one command, in PowerShell |
| Windows 11 on ARM | ARM, which runs the x64 download | the one command, in PowerShell |

On every system the installer does the same four things:

1. It finds the kind of machine.
2. It fetches the release's download for that machine.
3. It checks the download against the release's checksums before anything
   from it runs. A download that does not match is not installed.
4. It puts Locus Code and the command under your home folder.

## macOS

In Terminal, on Apple silicon or Intel:

```bash
curl -fsSL https://raw.githubusercontent.com/oracle/locus/main/locus-code/install.sh | sh
```

| | |
|---|---|
| Locus Code goes into | `~/.local/share/locus-code` |
| The command | `~/.local/bin/locus` |
| Shell the agent's commands run in | `sh` |
| [Sandbox for shell commands](sandbox.md) | the system sandbox of macOS |

When `~/.local/bin` is not on your `PATH`, the installer says so and prints
the line that adds it for your shell. Run that line, then open a new
terminal.

A download made with a browser can be held back by the system the first time
it runs. One fetched with `curl`, as above, is not.

The system's own sandbox and clipboard are used, and nothing else is
installed.

## Linux

On x64 or ARM, with glibc:

```bash
curl -fsSL https://raw.githubusercontent.com/oracle/locus/main/locus-code/install.sh | sh
```

| | |
|---|---|
| Locus Code goes into | `~/.local/share/locus-code` |
| The command | `~/.local/bin/locus` |
| Shell the agent's commands run in | `sh` |
| [Sandbox for shell commands](sandbox.md) | bubblewrap (`bwrap`), where it is installed |

When `~/.local/bin` is not on your `PATH`, the installer says so and prints
the line that adds it for your shell. Run that line, then open a new
terminal.

On a machine without `curl` the installer downloads with `wget`. It needs
GNU wget, one that knows `--max-redirect`, and it fetches from `https`
addresses only. With another `wget`, install `curl` first.

On a system built on musl, such as Alpine, install
[the Python package](#with-pipx): the download is built for glibc.

### What a Linux machine needs besides

Locus Code runs without these. Each one adds a feature:

| Package | For | Without it |
|---|---|---|
| `bubblewrap` (the `bwrap` program) | [the sandbox for commands](sandbox.md) and [programs that call tools](tools.md#programs-that-call-tools) | the sandbox cannot be turned on, and `run_code` is not offered |
| `wl-clipboard` on Wayland, `xclip` on X11 | pasting a picture from the clipboard with Ctrl+V | a picture is attached by its path: drag the file in, or mention it with `@` |

```bash
sudo apt install bubblewrap wl-clipboard     # Debian, Ubuntu
sudo dnf install bubblewrap wl-clipboard     # Fedora, RHEL
```

## Windows

In PowerShell, on Windows 10 or 11. Windows PowerShell 5.1, which Windows
comes with, and PowerShell 7 both run it:

```powershell
irm https://raw.githubusercontent.com/oracle/locus/main/locus-code/install.ps1 | iex
```

| | |
|---|---|
| Locus Code goes into | `%LOCALAPPDATA%\Programs\locus-code` |
| The command | `locus.cmd` in its `bin` folder |
| Shell the agent's commands run in | Git Bash with [Git for Windows](https://gitforwindows.org), otherwise PowerShell |
| Sandbox for shell commands | none on Windows |

The installer puts the `bin` folder on your `PATH`, for the window it ran in
and for every new one. `locus` then starts from PowerShell, from the Command
Prompt and from Windows Terminal.

What is particular to Windows:

- **The shell.** A Windows machine with nothing added still runs commands,
  in PowerShell. [The shell commands run in](permissions.md#the-shell-commands-run-in)
  has the rule and how to choose.
- **No sandbox.** The permission rules and the questions are what stand
  between a command and the machine. `run_code`, which runs inside a
  sandbox, is not offered by default.
- **Long paths.** Windows stops at paths of 260 characters. The installer
  checks that Locus Code fits in its folder and says so when it does not;
  `LOCUS_CODE_PREFIX` names a shorter one.
- **ARM.** The download is built for x64. Windows 11 on ARM runs it;
  Windows 10 on ARM does not, and takes [the Python package](#with-pipx).

In PowerShell 7 on macOS and Linux the same command installs what the `curl`
command installs, and puts `locus` on the `PATH` of PowerShell.

## Update, pin, uninstall

When a newer release is out, Locus Code says so in one line as a session
opens (and on standard error with `-p`). Upgrade with:

```bash
locus upgrade
```

It goes the way Locus Code was installed: the install line of the new
release, `npm install -g` of its package, or `pipx` or `pip` of its wheel.
`locus upgrade --check` only says whether a newer release is out, and
`locus upgrade --version <number>` installs that release. On Windows it prints
the PowerShell line to run. A copy run from a clone of the repository is
updated with git.

Locus Code reads the releases from GitHub at most once a day, in a process of
its own, so a session never waits for it. The check is off in CI, and
`LOCUS_NO_UPDATE_CHECK=1` turns it off everywhere.

Running the install again upgrades too, on every route:

=== "macOS, Linux"

    Options go after `sh -s --`:

    | You want to | Run |
    |---|---|
    | Upgrade to a newer release | the same command again |
    | Install one release by number | <code>... &#124; sh -s -- --version &lt;number&gt;</code> |
    | Replace a `locus` that this installer did not write | <code>... &#124; sh -s -- --force</code> |
    | Remove Locus Code | <code>... &#124; sh -s -- --uninstall</code> |
    | See every option | <code>... &#124; sh -s -- --help</code> |

=== "Windows"

    A line that ends in `| iex` takes no options. To upgrade to a newer
    release, run the same command again. For the rest, run the script as a
    block and put the option after it:

    ```powershell
    & ([scriptblock]::Create((irm https://raw.githubusercontent.com/oracle/locus/main/locus-code/install.ps1))) -Uninstall
    ```

    | You want to | Put after the block |
    |---|---|
    | Install one release by number | `-Version <number>` |
    | Replace a `locus` that this installer did not write | `-Force` |
    | Remove Locus Code | `-Uninstall` |
    | See every option | `-Help` |

    Close the sessions of Locus Code first: the installer does not replace
    or remove a copy that is running.

Uninstalling removes the program and the command. Your sessions, settings and
sign-ins in `~/.locus` stay.

| Variable | Effect |
|---|---|
| `LOCUS_CODE_VERSION` | the same as `--version` and `-Version` |
| `LOCUS_CODE_PREFIX` | where Locus Code goes, in place of the folder named for your system |
| `LOCUS_CODE_BIN` | where the command goes, in place of the folder named for your system |
| `LOCUS_CODE_DOWNLOADS` | where the releases are fetched from, for a mirror of the downloads |
| `LOCUS_CODE_NO_MODIFY_PATH` | in PowerShell, `1` leaves your `PATH` and your PowerShell profile as they are |
| `LOCUS_CODE_INSTALL_SH` | in PowerShell on macOS and Linux, where the installer for those systems is fetched from, for a mirror: an `https` address or a file |

## Check the install

```bash
locus --version
locus doctor
```

`locus doctor` lists what Locus Code runs on: its Python, the Locus SDK, its
Node.js, the terminal client, the settings files it read, the model and the
sign-ins. Each line starts with a mark:

| Mark | Meaning |
|---|---|
| `ok` | it is there |
| `--` | it is not there and is not needed, such as a settings file you have not written |
| `FAIL` | a session needs it; the line says what is missing |

Before a model is connected, the `model` line reads `FAIL` and the check ends
with `Something is missing`. That is expected at this point:
[Connect a model](connect.md) is the next step.

## Other ways to install

A release carries the same program in five kinds of file. The one command
installs the first, or the second on Windows. The others are for a machine that already has Python, or a team
that installs through npm or pipx.

| File of a release | Install it with | It needs |
|---|---|---|
| `locus-code-<version>-<platform>.tar.gz` | `sh install.sh`, after unpacking | nothing: it carries its own Python and Node.js |
| `locus-code-<version>-windows-x64.zip` | `install.cmd`, after unpacking | nothing: it carries its own Python and Node.js |
| `locus-code-<version>-installer.tar.gz` | `sh install.sh`, after unpacking | Python 3.11 or later, or [uv](https://docs.astral.sh/uv/) |
| `locus-code-<version>.tgz` | `npm install -g` | Node.js 22 or later, and Python 3.11 or later or uv |
| `locus_code-<version>-py3-none-any.whl` | `pipx install` | Python 3.11 or later |

The files, with their `SHA256SUMS`, are on the
[releases page](https://github.com/oracle/locus/releases) under the tag
`locus-code-v<version>`.

On the last three routes the interface needs Node.js 22 or later on the
machine. In a Windows console it needs 22.17 or later, or 24.2 or later: an
earlier one loses Shift+Tab and a paste there. Without it, one prompt at a
time still works: `locus -p "..."`.

### The download, by hand

```bash
tar -xzf locus-code-<version>-macos-arm64.tar.gz
sh locus-code-<version>-macos-arm64/install.sh
```

This is the file the one command fetches, for one kind of machine each:
`macos-arm64`, `macos-x64`, `linux-x64`, `linux-arm64`. On Windows it is
`locus-code-<version>-windows-x64.zip`: unpack it and run the `install.cmd`
inside.

- `LOCUS_CODE_PREFIX`, `LOCUS_CODE_BIN`, `--force` and `--uninstall` work as
  above.
- `LOCUS_CODE_NODE` names another Node.js to run the interface with.
- On macOS, a download made with a browser can be held back by the system the
  first time it runs. One fetched with `curl` is not.

### With npm

```bash
npm install -g https://github.com/oracle/locus/releases/download/locus-code-v1.3.0/locus-code-1.3.0.tgz
locus
```

npm installs the package straight from the release, or from a copy of the
file: `npm install -g ./locus-code-<version>.tgz`. It needs Node.js 22 or
later (on Windows 22.17 or later, or 24.2 or later), and Python 3.11 or
later or uv.

The first run sets the Python engine up in `~/.locus/engine/<version>`, once,
in about a minute. Later runs start at once.

| You want to | Run |
|---|---|
| Move to a newer release | `npm install -g` with the newer release's file; its first run sets up that version's engine |
| Remove Locus Code | `npm uninstall -g locus-code`, then remove the engine it set up: `rm -rf ~/.locus/engine`, or in PowerShell `Remove-Item -Recurse -Force "$HOME\.locus\engine"` |

The rest of `~/.locus` holds your sessions, settings and sign-ins: remove the
whole folder only when you want those gone too.

| Variable | Effect |
|---|---|
| `LOCUS_CODE_PYTHON` | the Python the engine's environment is made with |
| `LOCUS_CODE_ENGINE` | a Python that already has `locus-code`: nothing is set up |

### With pipx

```bash
pipx install https://github.com/oracle/locus/releases/download/locus-code-v1.3.0/locus_code-1.3.0-py3-none-any.whl
```

A copy of the file installs the same way:
`pipx install ./locus_code-<version>-py3-none-any.whl`.

The package installs two commands, `locus` and `locus-code`. The Locus SDK,
which it depends on, installs a `locus` of its own, and an installer keeps one
of the two. `locus-code` starts Locus Code on every route.

| You want to | Run |
|---|---|
| Move to a newer release | `pipx install --force` with the newer release's file |
| Remove Locus Code | `pipx uninstall locus-code` |

## One command, shared with the SDK

`locus` is also the command of the Locus SDK, and the two share it:

| You type | What runs |
|---|---|
| `locus`, `locus "a prompt"`, `locus -p ...`, any option | Locus Code |
| `locus login`, `locus logout`, `locus doctor`, `locus sessions`, `locus worktree`, `locus acp` | Locus Code |
| `locus run`, `locus serve`, `locus mcp` and the SDK's other commands | the Locus SDK |
| `locus eval` | the Locus SDK's evaluation command |
| `locus code eval` | Locus Code's own: [scoring it on a set of tasks](eval.md) |
| `locus-code ...` | Locus Code, whatever follows |

`locus code ...` always means Locus Code, whatever follows. `locus --help`
lists both sets.

Every way of installing Locus Code also installs `locus-code`: the same
program under a name that is only its own. It is what to type where `locus`
is somebody else's.

!!! note "Inside a Python environment that has the SDK"

    A project's virtual environment that installs `locus-sdk` puts the SDK's
    own `locus` first on the `PATH` while it is active.

    - **With `locus-sdk` 6.11.2 or later in it,** that `locus` passes every
      line that is not one of its subcommands to Locus Code, which it finds
      as the `locus-code` command on the `PATH`. `locus` goes on working as
      before.
    - **With an earlier `locus-sdk` in it,** `locus` answers with the SDK's
      usage. Type `locus-code`, or upgrade `locus-sdk` in that environment.
    - **With no `locus-code` on the `PATH`,** `locus` answers with the SDK's
      usage whatever the version. Put the folder that holds `locus-code` on
      the `PATH`: the one-line installer prints the line to add.

    `locus --version` is passed on as well. It prints Locus Code's version
    and, in brackets, the SDK that Locus Code's own engine runs on, which
    need not be the environment's. `pip show locus-sdk` prints the
    environment's.

## From a source checkout

```bash
git clone https://github.com/oracle/locus.git
cd locus/locus-code
python -m venv .venv
.venv/bin/pip install -e .

cd client
npm install
npm run bundle:py        # builds the client into the Python package
cd ..
.venv/bin/locus-code     # starts what was built
```

`python scripts/release.py --check` builds the release files into `dist/`,
installs each in a scratch folder and runs it.
