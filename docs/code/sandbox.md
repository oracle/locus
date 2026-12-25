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
| write in the project folder and the temp folders | write anywhere else, or change `.locus/settings.json`, `.git/hooks` and `.git/config` |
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

On Linux the sandbox is made of mounts, and three things differ:

- A protected file or folder that does not exist yet is held by an empty one
  in its place while a command runs, and taken away afterwards. An empty
  `.locus` or `.git` can therefore appear in the project for that time.
- A git repository that a command creates itself further down in the project
  can have hooks. They run only if git is later used in that folder outside
  the sandbox.
- `"network": true` is the machine's whole network, its own services
  included, and `local` cannot open single ports.
