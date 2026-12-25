# Locus Code

A coding agent in your terminal, built on the Locus SDK.

```bash
npm install -g https://github.com/oracle/locus/releases/download/locus-code-v1.3.1/locus-code-1.3.1.tgz
cd your-project
locus
```

The first `locus` sets up the engine: a Python environment of its own in
`~/.locus/engine`, made with `uv` when it is installed and with your Python
otherwise. That is done once for each version and takes about a minute. Then
it asks you to connect a model, and the interface starts.

`locus upgrade` installs a newer release the same way, and Locus Code says
when one is out. The documentation is at <https://locusagents.ai/code/>.

## What it needs

- Node.js 22 or later
- Python 3.11 or later, or [uv](https://docs.astral.sh/uv/), which brings a
  Python of its own
- macOS, Linux or Windows

## Settings of the set-up

| Variable | Effect |
|---|---|
| `LOCUS_CODE_PYTHON` | the Python the engine's environment is made with |
| `LOCUS_CODE_ENGINE` | a Python that already has `locus-code` installed: nothing is set up |
| `LOCUS_CODE_HOME` | moves `~/.locus`, and the engine with it |

## Removing it

```bash
npm uninstall -g locus-code
rm -rf ~/.locus/engine
```

In PowerShell on Windows the second line is
`Remove-Item -Recurse -Force "$HOME\.locus\engine"`.

`~/.locus` also holds your sessions, settings and sign-ins: remove the whole
folder only when you want those gone too.
