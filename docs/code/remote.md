---
description: "Remote workspaces in Locus Code: work on another machine over SSH or in an NVIDIA OpenShell sandbox, under the same permission rules."
---

# A workspace somewhere else

A session's tools act on a workspace: files are read and changed there, and
commands run there. It is the folder you start `locus` in, unless you name
another place:

```bash
locus --workspace ssh://deploy@build-box/srv/app
locus --workspace "openshell:///dev?create"
```

The first works on a folder of another machine, over SSH. The second works in
an [NVIDIA OpenShell](https://github.com/NVIDIA/OpenShell) sandbox. From then
on `read`, `write`, `edit`, the searches and `bash` act there, and nothing is
written in the folder of this machine.

The session itself stays here. Its settings, sign-ins, skills, memory and
saved conversation are those of the folder you started in. The model is
called from this machine: the other place needs no key and no network of its
own.

The project's instructions are read where the project is: `AGENTS.md` and
`LOCUS.md` of the remote folder, beside your own in `~/.locus`. The
instruction files of the folder you started in are not used, since that
folder may be another project's.

## What holds, and what is left off

| | In a remote workspace |
|---|---|
| [Permissions](permissions.md) | the same modes and the same rules, in front of every tool. A rule with a path is read against paths there: `Read(.env)` is the `.env` of the remote folder |
| File tools | stay inside the folder the session was started for. A path that leads out of it is refused, and so is one that is a symbolic link or leads through one: the rules weigh the name a call gives, and the file behind a link is another one. A command can follow a link, and is asked about as a command is |
| Commands | run there, as the user you sign in as, or as the sandbox's user. A command can reach whatever that user can |
| [The sandbox](sandbox.md) of this machine | off, and `/sandbox on` is refused. It confines commands of this machine, and a command that runs somewhere else is never taken for confined |
| Esc | stops the command the agent is waiting on, where it runs. A server it started in the background goes on |
| `!` commands | run there too |
| Language servers, worktrees, `/rewind` | not offered: they work on files of this machine |
| Tools that make or cut pictures, speech and video | not offered: they write their files on this machine |
| `@` mentions | no file names are offered. Name a file of the remote folder in words and the agent reads it |

The session says this once when it opens, and `/status` shows the workspace.

## Over SSH

```text
ssh://[user@]host[:port]/absolute/folder
```

| Part | Meaning |
|---|---|
| `user` | the user to sign in as; yours when left out |
| `port` | the SSH port; 22 when left out |
| `/absolute/folder` | the folder to work in. It is made when it is not there |
| `?identity=<file>` | a private key file on this machine. Left out, the SSH agent and the keys in `~/.ssh` are tried |
| `?hostkey=<type> <base64>` | the host's public key, to pin it |

The host is a Linux system with `sshd`: the tools any Linux image has are
enough, GNU or busybox. A macOS or BSD host is refused when the session
starts, because its `stat` cannot list files for the file tools. This
machine needs the SSH client, which is not part of every install:

| Installed with | Add it |
|---|---|
| pip | `pip install 'locus-code[ssh]'` |
| pipx | `pipx inject locus-code paramiko` |
| npm, or a source checkout | `<python> -m pip install paramiko`, where `<python>` is the one `locus doctor` names on its `python` line |
| The one command | not available: the download brings a Python of its own, with no package installer. Install with pipx or npm |

A session that lacks it says the line for your install.

- **Signing in is with a key.** No password is taken, in the address or
  anywhere else.
- **The host's key has to be known.** It is one this machine already has in
  `known_hosts`, or the one pinned with `?hostkey=`. A host nobody vouches
  for is refused before anything is sent to it, and `known_hosts` is never
  written. Connect once with `ssh <host>` and accept the key, then start the
  session.

## In an OpenShell sandbox

```text
openshell://[gateway]/[workspace/]sandbox
```

| Part | Meaning |
|---|---|
| `gateway` | a gateway by the name the `openshell` program knows it by; its active gateway when left out. Written `host:port`, a gateway reached at that address with no sign-in, as one on this machine is |
| `workspace/` | the OpenShell workspace of the sandbox; `default` when left out |
| `sandbox` | the sandbox's name |
| `?create` | make the sandbox when there is none of that name |
| `?image=<image>` | with `?create`: the container image a new sandbox runs |
| `?root=<folder>` | the folder inside the sandbox; `/sandbox` when left out |

The OpenShell client is added the same way as the SSH client above, with
`openshell` for the package and `locus-code[openshell]` for pip. The sign-in
to a gateway is the `openshell` program's: `openshell gateway list` shows the
gateways this machine knows, and `openshell gateway login` signs in to one.

- Without `?create`, a sandbox that is not there is not made, and the session
  says so.
- A sandbox made with `?create` is kept when the session ends, so that the
  session can be resumed. The session names the command that removes it:
  `openshell sandbox delete <name>`.
- A sandbox that could not be made is not left behind. The session says what
  the gateway said about it.

## A session and its workspace

A conversation is about the files of one place, so a session keeps its
workspace:

- `-c` and `-r` go on where the session worked, without `--workspace`.
- A run that names another place for a saved session is refused. Start a new
  session there.
- A session that worked on this machine is not moved to another place either.
- `/fork` makes a copy that works in the same place.

`LOCUS_CODE_WORKSPACE` names the workspace when `--workspace` is not given.
Only the run names it: no settings file does, a project's included.

## When it does not start

| What you see | What to do |
|---|---|
| `The key of <host> is not one this machine knows` | `ssh <host>` once and accept its key, or pin it with `?hostkey=` |
| `<host> did not accept a key of this machine` | load a key into the SSH agent with `ssh-add`, or name its file with `?identity=` |
| `needs the SSH client` or `needs the openshell client` | install the extra the message names |
| `There is no sandbox <name>` | add `?create` to the address, or make it with `openshell sandbox create --name <name>` |
| `The gateway could not make the sandbox` | the reason follows, in the gateway's words; `openshell gateway info` shows the gateway's state |
| `does not run commands` | the place is there and runs nothing: a sandbox that is stopped, or a login without a shell |
| `not with the tools of a Linux system` | the host is macOS or BSD. Work on a Linux host, or in an OpenShell sandbox |
| `path escapes the workspace` for a file that is there | the path is a symbolic link or leads through one. Name the file it points to, inside the folder, or read it with a command |
| `This session works on ...` | the saved session belongs to another place: leave `--workspace` out, or start a new session |
| `Your administrator holds the sandbox on` | a workspace somewhere else is not offered on this machine: the sandbox would not confine its commands |
| `not offered on Windows` | start the session from macOS, Linux or WSL |

## Related

- [Sandbox](sandbox.md): confining commands on this machine.
- [Security](security.md): what stands between the agent and your machine.
- [Worktrees](worktrees.md): a folder of its own on this machine.
