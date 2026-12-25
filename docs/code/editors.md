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
  "authMethods": [], "agentInfo": {"name": "locus-code", "title": "Locus Code", "version": "1.3.0"}}}
```
