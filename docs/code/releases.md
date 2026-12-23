---
description: "Release notes of Locus Code: what each release added and changed, newest first, with the files of each release and how to move to it."
---

# Release notes

What each release of Locus Code added, newest first. Every release is on
[GitHub](https://github.com/oracle/locus/releases) with its files and their
checksums.

The install line again moves an install to the newest release.
[Update, pin, uninstall](install.md#update-pin-uninstall) says how to stay on
one version.

## 0.1.1

Released 22 December 2026. A pre-release.

**New: `/mcp`.** MCP servers are added, signed in to and removed from inside
a session.

- `/mcp` lists the servers of a session and where each one stands.
  `/mcp add` asks for a name and then for a command line or an address,
  tries the server and stores it, and its tools join the session at once.
- A server that asks for a sign-in is signed in to in the browser, with a
  token or with a header. `/mcp login`, `/mcp logout`, `/mcp tools`,
  `/mcp reconnect` and `/mcp remove` do the rest.
- What a sign-in returns, and what you type for a server, is kept under
  `mcp-tokens` in the Locus Code home folder: readable by you alone, refused
  to the agent's file tools and closed to its commands in the sandbox.
- No session opens a browser by itself: a server with no usable sign-in is
  reported with the command that signs in.

[MCP servers](mcp.md) has the steps.

Not in this release: MCP servers that speak only the older SSE transport,
and servers whose sign-in needs a client registered beforehand.

[The release on GitHub](https://github.com/oracle/locus/releases/tag/locus-code-v0.1.1)

## 0.1.0

Released 22 December 2026. The first release, a pre-release.

- The coding agent in the terminal: it reads a codebase, edits files, runs
  commands and reports what it did, and it asks before it changes anything.
- One install line for macOS on Apple silicon and Intel, Linux on x64 and
  ARM, and Windows 10 and 11 on x64. The download carries its own Python and
  Node.js, and nothing needs an administrator.
- On Windows the agent's commands run in Git Bash where Git for Windows is
  installed, and in PowerShell where it is not.
- Every install writes a `locus-code` command beside `locus`, which starts
  the same thing.

Not in this release: a sandbox for shell commands on Windows, and packages
on PyPI and npm. The wheel and the npm package are files of the release.

[The release on GitHub](https://github.com/oracle/locus/releases/tag/locus-code-v0.1.0)
