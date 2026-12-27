---
description: "Locus Code in an editor: the acp command runs the engine for a client that speaks the Agent Client Protocol. What to enter, and a check by hand."
---

# In an editor

`locus acp` runs the engine on standard input and output for a client
that speaks the Agent Client Protocol. [The protocol](protocol.md) is the
contract.

## What to enter in the editor

An editor that takes an agent by its command line is given these:

| Setting of the editor | Value |
|---|---|
| Command | `locus` (or the full path, such as `~/.local/bin/locus`) |
| Arguments | `acp` |
| Working directory | the project folder |
| Environment | none needed; `LOCUS_CODE_MODEL` names a model, and the other [variables](env.md) apply |

## What is the same as in the terminal

- The engine signs in as `locus` does in a terminal: with what `locus login`
  stored, the settings and the environment.
- A call that needs approval is put to the editor, which shows it in its
  own dialog. The modes, the rules and the audit log are the same.
- What the editor is sent to show is whole: a character a screen would hide
  in a command or an argument arrives as a visible mark.
- The engine expects a pipe on both sides, as an editor gives it, and ends
  when its input closes.

## An engine that is already running

An editor that starts `locus acp` gets an engine of its own, which ends with
the editor's window. `locus acp --port 8765` runs an engine that listens
instead, so that a client which did not start it can reach it: a desktop
app, a second window, a client that comes back after a reload.

```bash
locus acp --port 8765
```

It speaks the same protocol over a WebSocket at `ws://127.0.0.1:8765/acp`,
one JSON-RPC message in each text frame. `--port 0` takes any free port.

| Who may connect | How it is held |
|---|---|
| Only this machine | the socket is bound to `127.0.0.1`. To reach an engine on another machine, forward a port over SSH |
| Only with the token | a connection carries `Authorization: Bearer <token>`. The token is made when the engine starts and written, with the address, to `~/.locus/serve/<port>.json`, which only you can read. It is printed nowhere. `LOCUS_CODE_SERVE_TOKEN` names a token of your choice instead |
| Not a web page | a connection that carries an `Origin`, as every WebSocket a browser opens does, is refused, token or not |

A client reads the file, connects with the token, and goes on as an editor
does on standard input and output:

- Each connection is a client of its own, with its own sessions. Several can
  be connected at once, each in a folder of its own.
- A call that needs approval is put to the client that owns the session.
- A session is open in one client at a time. A second client that asks for
  it is refused; `/fork` gives a second line of work.
- When a connection closes, its sessions are closed and saved, and a client
  that comes back takes one up with `session/load`.
- `Ctrl+C`, or the signal that ends a process, stops the commands that are
  running, closes every session and removes the file.

### A client that goes and comes back

A window is reloaded, a laptop sleeps for a moment. A turn that was at work
when its client went is not cut off for that:

- The turn goes on for two minutes without a client.
- A call that needs approval, and a question the agent asks, wait for a
  client. Nothing is approved while nobody is there.
- A client that connects and loads the session finds it as it is: the
  conversation so far, the calls still running, the question that waits. It
  is told when the turn ends.
- After two minutes without a client the turn is stopped and the session is
  closed, saved like any other.

`LOCUS_CODE_SERVE_LINGER` sets the time in seconds; `0` ends a turn with its
connection.

### An engine a client starts for itself

`locus acp --port 0 --idle-exit 600` ends by itself once no client has been
connected, and no turn has been at work, for ten minutes. A client that
starts an engine this way need not stop it, and the next window finds it
running: the engines that are listening are the files in `~/.locus/serve`.

The WebSocket package is not part of every install:

| Installed with | Add it |
|---|---|
| pip | `pip install 'locus-code[serve]'` |
| pipx | `pipx inject locus-code websockets` |
| npm, or a source checkout | `<python> -m pip install websockets`, where `<python>` is the one `locus doctor` names on its `python` line |
| The one command | not available: the download brings a Python of its own, with no package installer. Install with pipx or npm |

## Check it by hand

To see the engine answer by hand, send it the first message of the protocol
and keep the input open for a moment:

```bash
(printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":1,"clientCapabilities":{}}}'; sleep 2) \
  | locus acp | head -n 1
```

The answer names the agent and what it can do:

```json
{"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": 1,
  "agentCapabilities": {"loadSession": true, "promptCapabilities": {"image": true, "embeddedContext": true}, ...},
  "authMethods": [], "agentInfo": {"name": "locus-code", "title": "Locus Code", "version": "1.5.0"}}}
```
