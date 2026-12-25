# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What the sandbox protects and what it lets through: the lists every part of it reads."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

MAC = "the macOS sandbox"


LINUX = "bubblewrap"


SANDBOX_EXEC = "/usr/bin/sandbox-exec"


PROBE_SECONDS = 30


#: Bumped when the way a profile is built changes, so a machine is probed again.
VERSION = 2


#: Where credentials are kept, under the person's home folder. Not readable
#: (and not writable) by a sandboxed command.
#:
#: Each entry is a place a tool keeps a sign-in and nothing else of its own.
#: A file that also holds the tool's ordinary settings (``.npmrc``,
#: ``.m2/settings.xml``) is not here: the tool stops when it cannot read it.
#: The settings close such a file with ``denyRead``.
DENY_READ = (
    # Keys, and the stores that hold other sign-ins.
    ".ssh",
    ".gnupg",
    "Library/Keychains",
    ".local/share/keyrings",
    ".local/share/kwalletd",
    ".password-store",
    ".config/op",
    ".1password",
    ".config/sops",
    "Library/Application Support/sops",
    ".vault-token",
    ".netrc",
    # Clouds and clusters.
    ".aws",
    ".oci",
    ".azure",
    ".config/gcloud",
    ".kube",
    ".terraform.d",
    ".pulumi/credentials.json",
    ".boto",
    ".s3cfg",
    ".config/rclone",
    ".config/doctl",
    ".databrickscfg",
    # Source hosts.
    ".git-credentials",
    ".config/git/credentials",
    ".git-credential-cache",
    ".cache/git/credential",
    ".config/gh",
    ".config/glab-cli",
    ".config/hub",
    ".subversion/auth",
    # Package and image registries.
    ".pypirc",
    ".config/pypoetry/auth.toml",
    "Library/Application Support/pypoetry/auth.toml",
    ".local/share/uv/credentials",
    ".cargo/credentials.toml",
    ".cargo/credentials",
    ".gem/credentials",
    ".composer/auth.json",
    ".config/composer/auth.json",
    ".m2/settings-security.xml",
    ".sbt/.credentials",
    ".ivy2/.credentials",
    ".docker/config.json",
    ".config/containers/auth.json",
    ".config/helm/registry/config.json",
    # Databases.
    ".pgpass",
    ".mylogin.cnf",
    # Model providers and other assistants.
    ".config/anthropic",
    ".claude",
    ".claude.json",
    ".codex",
    ".gemini",
    ".qwen",
    ".config/github-copilot",
    ".local/share/opencode",
    ".huggingface",
    ".cache/huggingface/token",
    ".cache/huggingface/stored_tokens",
    ".kaggle",
    # Browsers: the sessions a person is signed in with, and saved passwords.
    ".mozilla",
    ".config/google-chrome",
    ".config/chromium",
    ".config/microsoft-edge",
    ".config/BraveSoftware",
    "Library/Cookies",
    "Library/Safari",
    "Library/Application Support/Firefox",
    "Library/Application Support/Google/Chrome",
    "Library/Application Support/Chromium",
    "Library/Application Support/Microsoft Edge",
    "Library/Application Support/BraveSoftware",
)


#: The ones a description names, for all of them.
DENY_READ_NAMED = (".ssh", ".aws", ".oci", ".claude")


#: Files under the home folder that something runs by itself: a shell at
#: start, git on every command, the login session. Never written by a
#: sandboxed command, also when the project folder is the home folder.
RUN_BY_THEMSELVES = (
    ".zshenv",
    ".zshrc",
    ".zprofile",
    ".zlogin",
    ".bashrc",
    ".bash_profile",
    ".bash_login",
    ".profile",
    ".gitconfig",
    ".config/git",
    ".config/fish",
    ".config/systemd",
    ".config/autostart",
    "Library/LaunchAgents",
)


#: Inside the project, never written by a sandboxed command.
PROJECT_PROTECTED = (".locus/settings.json", ".locus/settings.local.json")


GIT_PROTECTED = ("hooks", "config", "config.worktree")


#: Which of those are files. Anything else that has to be held in place while
#: it does not exist is held as a folder.
PROTECTED_FILES = frozenset({"config", "config.worktree", "settings.json", "settings.local.json"})


#: The system services a command line tool needs on macOS. Everything else a
#: sandboxed command could ask the system for is refused: opening an
#: application, the keychain, the clipboard, the window server. The two
#: preference services answer questions only: the profile refuses a change.
MAC_SERVICES = (
    "com.apple.system.opendirectoryd.libinfo",
    "com.apple.system.opendirectoryd.membership",
    "com.apple.system.logger",
    "com.apple.logd",
    "com.apple.logd.events",
    "com.apple.diagnosticd",
    "com.apple.system.notification_center",
    "com.apple.bsd.dirhelper",
    "com.apple.cfprefsd.daemon",
    "com.apple.cfprefsd.agent",
    "com.apple.SystemConfiguration.configd",
    "com.apple.SystemConfiguration.DNSConfiguration",
    "com.apple.trustd",
    "com.apple.trustd.agent",
    "com.apple.FSEvents",
    "com.apple.sysmond",
)


#: The devices a command writes. ``/dev/tty`` is the command's own terminal
#: when it has one. No terminal is opened by its number: every terminal
#: window of the person has a device of that kind.
MAC_DEVICES = (
    "/dev/null",
    "/dev/zero",
    "/dev/random",
    "/dev/urandom",
    "/dev/tty",
    "/dev/ptmx",
    "/dev/dtracehelper",
    "/dev/stdout",
    "/dev/stderr",
)


MAC_NAME_SERVICE = "/private/var/run/mDNSResponder"


#: Sockets of services that hand out the whole machine. Hidden on Linux,
#: where a socket is a file and the network rules do not cover it.
LINUX_SOCKETS = (
    "/run/docker.sock",
    "/var/run/docker.sock",
    "/run/containerd/containerd.sock",
    "/run/podman/podman.sock",
    "/run/dbus/system_bus_socket",
    "/var/run/dbus/system_bus_socket",
    "/run/snapd.socket",
    "/run/systemd/private",
)


MAX_SOCKETS = 128


PROXY_VARIABLES = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "FTP_PROXY")


#: What the note says the agent can do about a refusal. ``{escape}`` is how
#: the tool call asks to run outside.
ESCAPE = "unsandboxed=true"


#: The argument of ``bash`` that asks for it.
ARGUMENT = "unsandboxed"


def asks_outside(arguments: Mapping[str, Any]) -> bool:
    """Whether a ``bash`` call asks to run outside the sandbox."""
    value = arguments.get(ARGUMENT)
    return value is True or (isinstance(value, str) and value.strip().lower() == "true")


class SandboxError(Exception):
    """The sandbox cannot do what was asked: said in words a person can read."""
