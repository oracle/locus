---
description: "The sandbox in Locus Code: the system confines what a command reads, writes and reaches. What is closed, the settings, and how Linux differs."
---

# Sandbox

With the sandbox on, the system confines every command the agent runs: what
it reads, where it writes and which hosts it reaches. A permission question
depends on reading a command right; the sandbox holds whatever the command
does. It is tried on the machine before it is relied on.

## Where there is one

| System | What confines a command |
|---|---|
| macOS | the system sandbox (`sandbox-exec`) |
| Linux | bubblewrap (`bwrap`), which has to be installed |
| Windows | nothing: there is no sandbox for commands, in Git Bash or in PowerShell |

On Windows, and on a Linux machine without `bwrap`, turning the sandbox on
does not confine anything: no command runs until the setting is turned off.
An administrator's file with `"sandbox": true` has that effect on every such
machine.

The sandbox confines commands of this machine. A session that works
[somewhere else](remote.md), on another machine or in an OpenShell sandbox,
has it off, and `/sandbox on` is refused there: a command that runs
elsewhere is never taken for confined.

## Turn it on

```json
{"sandbox": true}
```

`/sandbox on` turns it on for one session. A block of
[settings](#settings) turns it on with options.

## What a command can do

| A command can | A command cannot |
|---|---|
| read the project and the system | read where credentials are kept (the list below) |
| write in the project folder and the temp folders | write anywhere else, change `.locus/settings.json`, or write in a [git folder](#git-folders) anything but git's own store |
| reach the hosts you list | reach any other host, or a service on this machine |

Closed for reading are the stored sign-ins of Locus Code and, under your
home folder, the places a tool keeps a sign-in:

| Kind | Closed |
|---|---|
| Keys and secret stores | `.ssh`, `.gnupg`, `.netrc`, `.vault-token`, `.password-store`, `.config/op`, `.1password`, `.config/sops`, `.local/share/keyrings`, `.local/share/kwalletd`, `Library/Keychains`, `Library/Application Support/sops` |
| Clouds and clusters | `.aws`, `.oci`, `.azure`, `.config/gcloud`, `.kube`, `.terraform.d`, `.pulumi/credentials.json`, `.boto`, `.s3cfg`, `.config/rclone`, `.config/doctl`, `.databrickscfg` |
| Source hosts | `.git-credentials`, `.config/git/credentials`, `.git-credential-cache`, `.cache/git/credential`, `.config/gh`, `.config/glab-cli`, `.config/hub`, `.subversion/auth` |
| Package and image registries | `.pypirc`, `.config/pypoetry/auth.toml`, `Library/Application Support/pypoetry/auth.toml`, `.local/share/uv/credentials`, `.cargo/credentials.toml`, `.cargo/credentials`, `.gem/credentials`, `.composer/auth.json`, `.config/composer/auth.json`, `.m2/settings-security.xml`, `.sbt/.credentials`, `.ivy2/.credentials`, `.docker/config.json`, `.config/containers/auth.json`, `.config/helm/registry/config.json` |
| Databases | `.pgpass`, `.mylogin.cnf` |
| Model providers and other assistants | `.config/anthropic`, `.claude`, `.claude.json`, `.codex`, `.gemini`, `.qwen`, `.config/github-copilot`, `.local/share/opencode`, `.huggingface`, `.cache/huggingface/token`, `.cache/huggingface/stored_tokens`, `.kaggle` |
| Browsers | `.mozilla`, `.config/google-chrome`, `.config/chromium`, `.config/microsoft-edge`, `.config/BraveSoftware`, `Library/Cookies`, `Library/Safari`, and under `Library/Application Support`: `Firefox`, `Google/Chrome`, `Chromium`, `Microsoft Edge`, `BraveSoftware` |

- Anything else is open until you name it in `denyRead`: a `.env` file in
  the project, your shell history, or a tool's settings file that holds a
  token next to its settings, such as `~/.npmrc`, `~/.m2/settings.xml` or
  `~/.gradle/gradle.properties`. A path without `~/` or a leading `/` is
  taken from the project folder.
- A command gets the environment `locus` was started in, inside the sandbox
  as outside it, without the key variable of any provider that can be
  connected: `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `OPENAI_API_KEY`
  and the others. A language server is started without them too, and `env`
  in the settings passes one on purpose. Start `locus` without other secrets
  in its environment that a command should not see.
- A command that runs inside is started without a question: the sandbox is
  the check. The never-run list, your `deny` and `ask` rules, plan mode and
  your hooks are heard first.
- A command the sandbox stopped says so in its result. The agent can ask to
  run it outside, and you are asked every time, in every mode.
- Your own `!` commands are not confined.
- A commit signed with a key under `~/.ssh` or `~/.gnupg` cannot be made
  inside, since those folders are closed. The result says so, and the agent
  asks to run the commit outside; `"excluded": ["git commit"]` runs every
  commit outside, under the ordinary rules.
- `/sandbox` shows what is allowed; `/sandbox on` and `/sandbox off` switch
  it for the session. `/status` shows whether it is on.
- When the sandbox is on in the settings and the machine has none, no
  command runs until that is fixed or the setting is turned off.

## Git folders

A git folder holds files that decide which programs git runs and where it
looks for them. A sandboxed command writes there only what git itself keeps.

| In a git folder | |
|---|---|
| Written | `objects`, `refs`, `logs`, the index, `HEAD` and the other state files, their lock files, `info/exclude` |
| Closed | `hooks`, `config`, `config.worktree`, `commondir`, `gitdir`, `info/attributes`, and everything else |

- The same holds in the git folder of a submodule (`.git/modules/...`) and
  of a worktree (`.git/worktrees/...`).
- Commit, fetch, merge, rebase, checkout and stash run inside. A command
  that changes the configuration does not: `git config`, `git remote add`,
  setting an upstream. The agent asks to run it outside.
- No `.git` is made, moved or removed further down in the project. So
  `git init`, `git clone` and `git submodule add` there run outside, and so
  does `git worktree add` to a folder in the project.
- A worktree added in a temp folder is made inside. Removing one runs
  outside.
- `.locus/settings.json` and `.locus/settings.local.json` are closed in the
  project and in each of its worktrees under `.locus/worktrees`. No folder
  is made, moved or removed directly under `.locus/worktrees`.
- A `.git` file that names a folder elsewhere opens that folder only when
  the folder names this checkout back, as the folders git makes for a
  worktree and a submodule do.
- `"allowWrite": [".git/lfs-cache"]` opens a folder in a git folder again,
  short of the closed names.

A folder that a command makes in a temp folder and then moves into the
project is not looked into. A repository made that way keeps its own hooks,
which run only if git is later used in that folder outside the sandbox.

## Settings

| Setting | Effect |
|---|---|
| `"network": {"allow": ["pypi.org", "files.pythonhosted.org", "github.com", "*.github.com"]}` | the hosts a command reaches, through a proxy the engine runs. `true` opens the network, `false` closes it; it is closed when nothing is set |
| `"local": [3000, 5432]` | the ports of this machine a command reaches. `true` for all |
| `"allowWrite": ["~/.cache/uv"]` | more folders a command may write |
| `"denyRead": ["~/notes"]`, `"allowRead": ["~/.ssh/known_hosts"]` | more that is not read, and exceptions |
| `"excluded": ["docker", "git push"]` | commands that run outside, under the ordinary rules |
| `"allowUnsandboxed": false` | no command may ask to run outside |
| `"autoAllow": false` | a command that runs inside is still asked for as the mode says |

- A name covers that host alone: `pypi.org` does not cover
  `files.pythonhosted.org`. `*.github.com` covers every name under
  `github.com` and not `github.com` itself, so list both.
- The proxy carries HTTP and HTTPS for programs that read `HTTPS_PROXY` and
  `HTTP_PROXY`. A program that connects another way, such as `ssh` for
  `git@github.com:...`, reaches nothing.

`{"sandbox": true}` turns the sandbox on with every option at its default,
which is no network. A block of options turns it on only when it holds
`"enabled": true`:

```json
{
  "sandbox": {
    "enabled": true,
    "network": {"allow": ["pypi.org", "files.pythonhosted.org"]},
    "allowWrite": ["~/.cache/uv"]
  }
}
```

A block without `"enabled": true` is read and reported as no problem, and the
sandbox stays off. `/status` has a `Sandbox` line when it is on, and
`/sandbox` says so either way. A folder's `sandbox` settings are held back
until the folder is trusted.

## On Linux

On Linux the sandbox is made of mounts. A mount holds what is there when a
command starts, so some things differ:

- A protected file or folder that does not exist yet is held by an empty one
  in its place while a command runs, and taken away afterwards. An empty
  `.locus`, `.locus/worktrees`, `.git`, `.git/config.worktree` or
  `.git/info/attributes` can therefore appear in the project for that time.
- A git folder stays open apart from the closed names in the table above:
  git makes its lock files next to them, which a closed folder would refuse.
- `commondir` and `gitdir` cannot be held by an empty file, because git
  stops on one. One that appears in a git folder while a command runs is
  taken away when the command ends.
- A `.git` that a command makes itself further down in the project is not
  stopped, and neither is a folder it makes under `.git/modules`. Its hooks
  run only if git is later used in that folder outside the sandbox.
- A protected name that is a link closes the folder the link is in.
- `bwrap` is started by its full path, from a folder of your `PATH` that a
  sandboxed command cannot write. A `bwrap` found only in the project or in
  a temp folder is not used, and no command runs.
- `"network": true` is the machine's whole network, its own services
  included, and `local` cannot open single ports.
- The mounts are handed to `bwrap` in a file under Locus Code's folder,
  which is removed when the command ends. `bwrap` takes a limited number of
  them: a project with more git folders and worktrees to hold in place than
  that is not run in the sandbox, and the result says so.

### Services of the machine

A service is reached through a socket, which on Linux is a file. The network
rules do not cover it, so the sandbox hides the places sockets are kept:

- `/run` is empty inside the sandbox, so the container runtime, the system
  bus and the service manager are not reached, whenever they start. Put back
  are mounted drives (`/run/media`, `/run/mount`), the file
  `/etc/resolv.conf` leads to, and the links at the top of `/run`.
- Your runtime folder (`XDG_RUNTIME_DIR`) is there and empty.
- In the temp folders, every socket found when a command starts is hidden.
  The search looks at a limited number of entries, nearest first. A folder
  it does not get to is empty and read-only inside the sandbox; the project
  and the folders in `allowWrite` never are.
- A temp folder with more than a few hundred places to hide is given to the
  command empty instead. The project and the folders in `allowWrite` are in
  it, nothing else of it is shown, and what the command writes there is gone
  when it ends. A command that misses a file there is told so in its result.
- A folder in `allowWrite` is searched two levels down. One that holds more
  sockets than are hidden one by one stops the sandbox, and the result says
  so.
- Under your home folder and under `/var`, the sockets of the container
  runtimes that keep theirs there are hidden.

A socket in the project is not hidden: a project's own servers keep theirs
there. Neither is one that a program outside puts in a temp folder after the
command started. `"excluded": ["docker"]` runs a command that needs a service
outside.

### The home folder as the project

With `locus` started in your home folder, a command writes there. The files a
shell runs by itself and the places credentials are kept stay closed:

- One that is not there is held by an empty file or folder while a command
  runs, like a protected file in the project.
- `.bash_profile` and `.bash_login` are the exception: an empty one would
  keep a login from reading your `.profile`. One that appears while a
  command runs is removed when the command ends.
- One that is a link is closed through the file it leads to. The link
  itself is held on macOS and not on Linux.
