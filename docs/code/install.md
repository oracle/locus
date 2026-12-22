---
description: "Install Locus Code with one command on macOS and Linux. The download brings its own Python and Node.js, checks its checksum, and needs no administrator."
---

# Install Locus Code

One command installs the `locus` command on macOS and Linux. npm and pipx
install the same program on a machine that already has Node.js and Python:

=== "Native install (recommended)"

    ```bash
    curl -fsSL https://raw.githubusercontent.com/oracle/locus/main/locus-code/install.sh | sh
    ```

=== "npm"

    ```bash
    npm install -g https://github.com/oracle/locus/releases/download/locus-code-v0.1.0/locus-code-0.1.0.tgz
    ```

=== "pipx"

    ```bash
    pipx install https://github.com/oracle/locus/releases/download/locus-code-v0.1.0/locus_code-0.1.0-py3-none-any.whl
    ```

Then start it in a project:

```bash
cd your-project
locus
```

With the native install the machine needs no Python and no Node.js, and
nothing needs an administrator. The download brings both, for the kind of
machine it runs on. The rest of this page takes each route in turn.

## What the native install does

1. It finds the kind of machine: macOS or Linux, on Apple silicon, Intel or ARM.
2. It fetches the release's download for that machine, about 90 MB.
3. It checks the download against the release's checksums before anything
   from it runs. A download that does not match is not installed.
4. It puts Locus Code into `~/.local/share/locus-code`, about 350 MB, and the
   command into `~/.local/bin/locus`.

When `~/.local/bin` is not on your `PATH`, the installer says so and prints
the line that adds it.

## Update, pin, uninstall

Options go after `sh -s --`:

| You want to | Run |
|---|---|
| Move to a newer release | the same command again |
| Install one release by number | <code>... &#124; sh -s -- --version &lt;number&gt;</code> |
| Replace a `locus` that this installer did not write | <code>... &#124; sh -s -- --force</code> |
| Remove Locus Code | <code>... &#124; sh -s -- --uninstall</code> |
| See every option | <code>... &#124; sh -s -- --help</code> |

Uninstalling removes the program and the command. Your sessions, settings and
sign-ins in `~/.locus` stay.

| Variable | Effect |
|---|---|
| `LOCUS_CODE_VERSION` | the same as `--version` |
| `LOCUS_CODE_PREFIX` | where Locus Code goes, in place of `~/.local/share/locus-code` |
| `LOCUS_CODE_BIN` | where the command goes, in place of `~/.local/bin` |
| `LOCUS_CODE_DOWNLOADS` | where the releases are fetched from, for a mirror of the downloads |

## Check the install

```bash
locus --version
locus doctor
```

`locus doctor` lists what Locus Code runs on: its Python, the Locus SDK, its
Node.js, the terminal client, the settings files it read, the model and the
sign-ins. A line that is not `ok` says what is missing.

## Where it runs

| System | Machines | Install with |
|---|---|---|
| macOS | Apple silicon, Intel | the one command |
| Linux (glibc) | x64, ARM | the one command |
| Linux on musl, such as Alpine | x64, ARM | the Python package, below |
| Windows | | not supported in this version |

Locus Code does not look for a newer release by itself: on every route, a
newer one is installed when you run the install again.

### What a Linux machine needs besides

Locus Code runs without these. Each one adds a feature:

| Package | For | Without it |
|---|---|---|
| `bubblewrap` (the `bwrap` program) | [the sandbox for commands](permissions.md#sandbox-for-shell-commands) and [programs that call tools](working.md#programs-that-call-tools) | the sandbox cannot be turned on, and `run_code` is not offered |
| `wl-clipboard` on Wayland, `xclip` on X11 | pasting a picture from the clipboard with Ctrl+V | a picture is attached by its path: drag the file in, or mention it with `@` |

```bash
sudo apt install bubblewrap wl-clipboard     # Debian, Ubuntu
sudo dnf install bubblewrap wl-clipboard     # Fedora, RHEL
```

On macOS the system's own sandbox and clipboard are used, and nothing is
installed.

## Other ways to install

A release carries the same program in four files. The one command installs
the first. The others are for a machine that already has Python, or a team
that installs through npm or pipx.

| File of a release | Install it with | It needs |
|---|---|---|
| `locus-code-<version>-<platform>.tar.gz` | `sh install.sh`, after unpacking | nothing: it carries its own Python and Node.js |
| `locus-code-<version>-installer.tar.gz` | `sh install.sh`, after unpacking | Python 3.11 or later, or [uv](https://docs.astral.sh/uv/) |
| `locus-code-<version>.tgz` | `npm install -g` | Node.js 22 or later, and Python 3.11 or later or uv |
| `locus_code-<version>-py3-none-any.whl` | `pipx install` | Python 3.11 or later |

The files, with their `SHA256SUMS`, are on the
[releases page](https://github.com/oracle/locus/releases) under the tag
`locus-code-v<version>`.

On the last three routes the interface needs Node.js 22 or later on the
machine. Without it, one prompt at a time still works: `locus -p "..."`.

### The download, by hand

```bash
tar -xzf locus-code-<version>-macos-arm64.tar.gz
sh locus-code-<version>-macos-arm64/install.sh
```

This is the file the one command fetches, for one kind of machine each:
`macos-arm64`, `macos-x64`, `linux-x64`, `linux-arm64`.

- `LOCUS_CODE_PREFIX`, `LOCUS_CODE_BIN`, `--force` and `--uninstall` work as
  above.
- `LOCUS_CODE_NODE` names another Node.js to run the interface with.
- On macOS, a download made with a browser can be held back by the system the
  first time it runs. One fetched with `curl` is not.

### With npm

```bash
npm install -g https://github.com/oracle/locus/releases/download/locus-code-v0.1.0/locus-code-0.1.0.tgz
locus
```

npm installs the package straight from the release, or from a copy of the
file: `npm install -g ./locus-code-<version>.tgz`. It needs Node.js 22 or
later, and Python 3.11 or later or uv.

The first run sets the Python engine up in `~/.locus/engine/<version>`, once,
in about a minute. Later runs start at once.

| You want to | Run |
|---|---|
| Move to a newer release | `npm install -g` with the newer release's file; its first run sets up that version's engine |
| Remove Locus Code | `npm uninstall -g locus-code`, then `rm -rf ~/.locus/engine` for the engine it set up |

The rest of `~/.locus` holds your sessions, settings and sign-ins: remove the
whole folder only when you want those gone too.

| Variable | Effect |
|---|---|
| `LOCUS_CODE_PYTHON` | the Python the engine's environment is made with |
| `LOCUS_CODE_ENGINE` | a Python that already has `locus-code`: nothing is set up |

### With pipx

```bash
pipx install https://github.com/oracle/locus/releases/download/locus-code-v0.1.0/locus_code-0.1.0-py3-none-any.whl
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
| `locus code eval` | Locus Code's own: [scoring it on a set of tasks](automation.md#scoring-it-on-a-set-of-tasks) |

`locus code ...` always means Locus Code, whatever follows. `locus --help`
lists both sets.

!!! note "Inside a Python environment that has the SDK"

    A project's virtual environment that installs `locus-sdk` puts the SDK's
    own `locus` first on the `PATH` while it is active. An SDK release that
    has the hand-over passes every line that is not one of its subcommands
    to Locus Code. With an earlier release, call the installed command by
    its path: `~/.local/bin/locus`.

## From a source checkout

```bash
git clone https://github.com/oracle/locus.git
cd locus/locus-code
python -m venv .venv
.venv/bin/pip install -e .

cd client
npm install
npm run bundle:py        # builds the client into the Python package
```

`python scripts/release.py --check` builds the release files into `dist/`,
installs each in a scratch folder and runs it.
