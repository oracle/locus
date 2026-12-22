---
description: "Connect Locus Code to MCP servers: a program on your machine or a server at an address. How their tools are named, asked for and allowed, and resources read."
---

# MCP servers

The Model Context Protocol (MCP) is the common way to give an agent more
tools: an issue tracker, a database, a search service. Locus Code connects to
the servers you name in the settings, and their tools become tools of the
session.

## Add a server

Servers are listed under `mcpServers` in a settings file. Each has a name of
your choice, and either a program to start or an address to connect to.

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

A server needs a `command` or a `url`. The servers are connected when the
session starts, and `/status` lists their tools.

- A relative path in `command` or `args` is read from the folder `locus` was
  started in. Start it in the project, or write the path in full.
- Keep a token out of a file the team shares: put the server with its header
  in `.locus/settings.local.json` or in `~/.locus/settings.json`.

## Where servers are set

| File | Applies to |
|---|---|
| `~/.locus/settings.json` | you, in every project |
| `.locus/settings.json` | the project, shared with the team |
| `.locus/settings.local.json` | you, in this project |
| the administrator's settings file | everybody on the machine |

A server named in two files is taken from the later one in this list. A
project's servers are held back until the folder is trusted with `/trust`:
a server is a program that runs on your machine.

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
| `mcpServers.<name>: needs a "command" or a "url"` | the entry has neither key |
| The server's tools are missing and nothing is reported | the folder is not trusted, so the project's servers are held back; `/trust` |
| A tool asks in every session | allow it by its full name in a settings file; "don't ask again" holds for one session |
