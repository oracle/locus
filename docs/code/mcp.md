---
description: "Connect Locus Code to MCP servers with /mcp add: a program on your machine or a server at an address, signed in to in the browser where the server asks."
---

# MCP servers

The Model Context Protocol (MCP) is the common way to give an agent more
tools: an issue tracker, a database, a search service. Locus Code connects to
the servers you add, and their tools become tools of the session.

## Add a server

Inside a session:

```text
/mcp add
```

It asks for what the server needs, and for nothing else:

1. **A name** of your choice. The server's tools are named after it.
2. **How the server is reached**: a program on this machine, or an address.
3. **For a program,** the command that starts it, written as in a terminal.
   Then the names of the environment variables it needs. Each value is asked
   for by itself and is not shown. A secret belongs in a variable, not in
   the command: the command is shown in the `/mcp` list.
4. **For an address,** the address, written in full. Locus Code asks the
   server how it is reached. One that answers is added as it is. One that
   asks for a sign-in is [signed in to](#servers-that-ask-for-a-sign-in).
5. **Where to keep it**: for you in every project, for you in this project,
   or for the project, shared with the team. A server you typed a token or
   a value for is yours, and is offered the first two.

The server is tried before it is stored. When it connects, its tools join
the session at once and `/mcp` lists it. When it does not, the reason is
shown, and the server is stored only if you say so.

A name and an address, or a name and a command, can go on the line. Only the
rest is asked:

```text
/mcp add search https://mcp.example.com/mcp
```

```text
/mcp add notes python3 notes_server.py
```

In a script, the same line goes through `-p`. Nothing is asked: the server
is kept in your own settings, and one that asks for a sign-in in the browser
waits for `/mcp login` in a session.

```bash
locus -p "/mcp add notes python3 notes_server.py"
```

The line prints what was done. `locus -p "/mcp list"` prints each server and
whether it is connected, and `locus -p "/mcp tools notes"` the tools of one.

## Servers that ask for a sign-in

A server at an address can ask who you are. `/mcp add` offers three ways to
answer:

| Way | What happens |
|---|---|
| In the browser | the browser opens on the server's sign-in page. When you finish there, the server sends its answer back to this machine, and Locus Code keeps it |
| With a token | you paste a token you were given. It is sent as `Authorization: Bearer <token>` |
| With a header | you name another header, as the server's documentation says, and paste its value |

The sign-in in the browser is the authorization that the Model Context
Protocol describes, OAuth 2.1:

- Locus Code reads from the server where to sign in, and registers itself
  there as "Locus Code".
- The address to sign in at is also shown in the session, in case the
  browser does not open. Locus Code waits up to five minutes. Esc stops the
  wait, and nothing is kept.
- The answer comes back to an address on this machine, `127.0.0.1`, that
  listens for that one request.
- What the sign-in returns is kept in the `mcp-tokens` folder of the Locus
  Code home folder, one file a server, which only you can read. It is
  renewed without you.

What to expect afterwards:

- A new session connects the server with the stored sign-in. No browser
  opens when a session starts, or in a run with `-p`.
- When the sign-in can no longer be renewed, the session says that the
  server needs a sign-in and goes on without its tools. `/mcp login <name>`
  signs in again.
- `/mcp logout <name>` forgets the sign-in.
- The agent's file tools are refused on the stored sign-ins, and with
  [the sandbox](permissions.md#sandbox-for-shell-commands) on, its commands
  cannot read them. Without the sandbox, a command that names them is asked
  for every time.
- A sign-in that turns up in what a tool returns is replaced before the
  model or the transcript sees it.

A server that takes only clients registered with it beforehand cannot be
signed in to this way, and Locus Code says so when it meets one. Give it a
token it accepts instead.

### Where a token is kept

What you type at a question that does not show it is never written into a
settings file. That holds for a token, the value of a header, and the value
of a variable a program needs.

- It is kept in the `mcp-tokens` folder of the Locus Code home folder, one
  file a server, which only you can read. A file that cannot be closed to
  the other accounts of the machine is not written, and Locus Code says so.
- The server's entry in the settings names what is kept, under `kept`, and
  holds no value.
- The agent's file tools are refused there, and with the sandbox on, its
  commands cannot read it. Without the sandbox, a command that names the
  folder is asked for every time. The agent can read a settings file.
- What you typed belongs to the address or the command it was typed for. An
  entry of the same name that leads elsewhere is not given it.
- `/mcp logout <name>` forgets a token, and `/mcp remove <name>` forgets
  everything that was typed for the server.
- An entry in the file the team shares can name a value under `kept`. A
  teammate who was not asked for it sees that it is not kept on their
  machine, runs `/mcp add <name> <address>`, and keeps the server for
  themselves in this project. The file the team shares is left as it is.
  Kept for themselves in every project instead, the team's entry stays the
  one in force in this project, and uses what they typed when it leads to
  the same address.
- A program has no sign-in to forget, so `/mcp logout` is not for one:
  `/mcp remove <name>` takes it out, with what was typed for it.

A value you write into a settings file by hand is used as it is written, and
is yours to guard: the agent can read that file, and a project's file can be
committed.

## The `/mcp` command

| Command | What it does |
|---|---|
| `/mcp` | lists the servers, each with where it stands; choose one to see its tools, sign in, reconnect or remove it |
| `/mcp list` | the same list, without the choice |
| `/mcp add [name] [address or command]` | adds a server |
| `/mcp login <name>` | signs in to a server in the browser |
| `/mcp logout <name>` | forgets that sign-in, or the token and header values you typed for a server at an address |
| `/mcp tools <name>` | lists the tools of a server |
| `/mcp reconnect` | reads the settings again and connects every server |
| `/mcp remove <name>` | takes a server out of the settings file it is in, and forgets its sign-in |

Each server in the list stands at one of these:

| It says | Meaning |
|---|---|
| `connected`, with a number of tools | the tools are the session's |
| `needs a sign-in in the browser` | `/mcp login <name>` |
| `could not connect`, with the reason | see [When a server does not connect](#when-a-server-does-not-connect) |
| `not connected` | the server was added without being tried, or written into a settings file during the session: `/mcp reconnect` |
| `the value of ... is not kept on this machine` | what was typed for the server is not here: `/mcp add <name>` asks for it again |
| `held back until this folder is trusted` | the server is the project's: `/trust` |

A server the administrator's settings name cannot be changed or removed
from a session.

## In a settings file

`/mcp add` writes an entry under `mcpServers` in a settings file. The same
entry can be written by hand. Each server has a name, and either a program
to start or an address to connect to.

```json
{
  "mcpServers": {
    "notes": {
      "command": "python3",
      "args": ["notes_server.py"],
      "env": {"NOTES_DIR": "./notes"}
    },
    "search": {
      "url": "https://mcp.example.com/mcp",
      "headers": {"Authorization": "Bearer <token>"}
    },
    "tracker": {
      "url": "https://tracker.example.com/mcp",
      "oauth": true
    }
  }
}
```

| Key | Meaning |
|---|---|
| `command` | the program to start; the session talks to it over its standard input and output |
| `args` | its arguments |
| `env` | environment variables for the program |
| `url` | the address of a server reached over HTTP, instead of `command` |
| `headers` | headers sent with every request to that address |
| `oauth` | `true` for a server at an address that is signed in to in the browser. `{"scopes": "read write"}` also names what to ask for |
| `kept` | written by `/mcp add`: the names of the headers and variables whose values are [kept apart](#where-a-token-is-kept), as in `{"headers": ["Authorization"]}` |

A server needs a `command` or a `url`. The servers are connected when the
session starts, and `/status` lists their tools.

- A relative path in `command` or `args` is read from the folder `locus` was
  started in. Start it in the project, or write the path in full.
- Keep a token out of a file the team shares: put the server with its header
  in `.locus/settings.local.json` or in `~/.locus/settings.json`. The first is
  held back until you trust the folder, like the shared file. The second
  never is. `/mcp add` keeps a token out of every settings file.
- A server at an address is reached over Streamable HTTP. A server that
  speaks only the older SSE transport is not connected.
- When `command` is `npx`, `bunx`, `pnpx` or `uvx`, the package's name, and
  its version when the arguments pin one, are first looked up in the public
  OSV database at `api.osv.dev` for known malware. A package with such an
  advisory is not started, and the server is reported with
  `MCP launch blocked`. A lookup that fails does not hold the server back.
  `LOCUS_MCP_SKIP_OSV=1` in the environment turns the lookup off.
- With `pipx`, the first word after the command is what is looked up. With
  `pipx run <package>` that word is `run`, so the package itself is not
  checked.

## Where servers are set

| File | Applies to |
|---|---|
| `~/.locus/settings.json` | you, in every project |
| `.locus/settings.json` | the project, shared with the team |
| `.locus/settings.local.json` | you, in this project |
| the administrator's settings file | everybody on the machine |

A server named in two files is taken from the later one in this list.

- The project is the folder `locus` is started in. Its `.locus/` folder is
  read from that folder only, not from the folders above it. In a repository,
  start `locus` at the top, where `.locus/` is.
- A project's servers, in either of its two files, are held back until the
  folder is trusted with `/trust`: a server is a program that runs on your
  machine. The session says so when it starts.
- `/mcp` does not write a project's file through a link, or into a `.locus`
  folder that is a link: a repository could lead it anywhere that way. Your
  own settings file can be a link, and `/mcp add` names the file it leads to.

## Tools

A server's tools are named `mcp__<server>__<tool>`: the tool `shout` of the
server `notes` is `mcp__notes__shout`.

- A tool of a server asks before it runs. The engine knows nothing about
  what such a tool does, so it does not judge it harmless.
- In automatic mode the [check on automatic mode](permissions.md#the-check-on-automatic-mode)
  looks at the call in your place. In bypass mode nothing asks.
- Answer "don't ask again" and the tool runs unasked for the rest of the
  session.
- A rule in the settings allows or refuses a tool for good, by its full name:

```json
{
  "permissions": {
    "allow": ["mcp__notes__whisper"],
    "deny": ["mcp__notes__shout"]
  }
}
```

### Many tools

A few servers can bring a hundred tools, and every tool's description is sent
with every request. Above 12 tools from MCP servers, the agent is given their
names only and loads a tool when a task needs it.

| Setting | Effect |
|---|---|
| `"toolSearch": true` | always load MCP tools on demand |
| `"toolSearch": false` | never; every tool is sent every time |
| `"toolSearch": {"above": 30}` | move the threshold |

A tool found this way is asked for like any other.

## Resources

A server can also publish resources: documents, records, files it lets a
client read by address.

| Tool | What it does | Asked for |
|---|---|---|
| `list_mcp_resources` | lists what the connected servers publish | no |
| `read_mcp_resource` | reads one, by server and address | like a tool of that server |

Text comes back as text. A picture is shown to a model that sees pictures.
Anything else is written to a file, and the agent gets its path, type and
size. The two tools are offered only when a connected server says it has
resources to read.

## When a server does not connect

A server that cannot be started or reached does not stop the session. It is
reported when the session starts, with the server's name and the reason, and
the session goes on without its tools.

| What you see | What to check |
|---|---|
| `mcpServers.<name>: could not connect` | run the `command` by hand in the same folder; the message ends with what the program printed |
| `mcpServers.<name>: needs a sign-in in the browser` | no sign-in is stored for the server, or the stored one can no longer be renewed: `/mcp login <name>` |
| `mcpServers.<name>: needs a "command" or a "url"` | the entry has neither key |
| `mcpServers.<name>: the value of ... is not kept on this machine` | the entry names a value that `/mcp add` kept on another machine, or its address or command was changed since: `/mcp add <name>` asks for it again |
| `mcpServers.<name>: its name cannot name a file` | the entry was written by hand with a name `/mcp add` would not take, and it asks for a sign-in in the browser or names a value under `kept`: rename it, with a letter first, then letters, digits, `-` and `_` |
| `... is a link, or is reached through one` at `/mcp add` or `/mcp remove` | the project's settings file, or its `.locus` folder, is a link: keep the server in your own settings, or put a file in the link's place |
| `This folder's settings are partly held back` when the session starts, and the server's tools are missing | the folder is not trusted, so the servers of the project's two files are held back; review the files, then `/trust` |
| `mcpServers.<name>: could not connect: MCP launch blocked` | the package the server is started from has a malware advisory in the OSV database; the message names it. Do not start it |
| A tool asks in every session | allow it by its full name in a settings file; "don't ask again" holds for one session |
