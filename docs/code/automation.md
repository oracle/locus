---
description: "Run Locus Code without the interface: one prompt in a script or a pipeline, piped input, an answer in a JSON shape you name, and what a pipeline needs."
---

# Scripts and pipelines

`locus -p` runs one prompt without the interface and ends. Use it in a
script, a git hook or a pipeline such as GitHub Actions. The same engine
does the work, under the same permission rules, with nobody to ask.

## Without the interface

```bash
locus -p "summarize what this package does"
git diff | locus -p "review this diff"
locus -p "fix the failing test" --mode auto --output-format json
```

- A run without the interface cannot ask. A call that would need approval is
  refused and the agent is told so. Choose `--mode accept-edits` or
  `--mode auto`, or add `allow` rules, for work that changes things.
- In a checkout that was never trusted, which is where a pipeline starts, the
  project's own `allow` rules, model, hooks and MCP servers are held back,
  and a run with `-p` does not say so. Put the rules in
  `~/.locus/settings.json` on the runner, or set `LOCUS_CODE_TRUST=1` for a
  checkout whose settings you have reviewed. See
  [Trust](security.md#trust).
- Piped input is added after the prompt argument when it starts to arrive
  within three seconds. A producer that takes longer is not waited for, and
  the run goes on with the prompt alone. For slow input, redirect a file
  (`locus -p "review this" < diff.txt`), or leave the argument out and put
  the whole prompt on standard input, which is read to its end.
- The answer goes to standard output. In the text format, each tool call is
  noted on standard error as it ends; `--quiet` leaves the notes out.
- A command that only reports, such as `/mcp list` or `/skills`, prints what
  it reported as the answer. See
  [Commands](commands.md#in-a-script).
- `-c` takes up the most recent session of the folder and `-r <id>` a named
  one, so a script can ask a second question in the same conversation.
- `--budget 5` holds the run to five dollars, and `--budget "500k tokens"` to
  that many tokens. A run that reaches the limit before its work is done ends
  with exit status `1`. See [A spending limit](models.md#a-spending-limit).

The [exit status](output.md#exit-status) is `0` when the run ended without
an error, and that includes a run in which calls were refused.

A script that needs the work done, and not only an answer, checks more than
the exit status:

- `stopReason` in the result object is `end_turn`.
- In the `stream-json` format, no `tool` event ended with the `status`
  `failed` and a `summary` of `Needs approval`, `Denied`, `Plan mode` or
  `Refused`.
- No `tool` event has a `summary` that starts with
  `Refused by a PreToolUse hook`: a call a hook refused ends as `completed`.

## An answer in a shape you name

A script that reads the answer needs it in a known shape. `--json-schema`
takes a JSON Schema, written out or as a file, and the answer is a JSON value
that matches it:

```bash
locus -p "run the tests and report" --mode auto \
  --json-schema '{"type": "object",
                  "properties": {"passed": {"type": "boolean"},
                                 "failures": {"type": "array", "items": {"type": "string"}}},
                  "required": ["passed", "failures"]}'
# {"passed": false, "failures": ["tests/test_calc.py::test_add"]}

locus -p "list the public functions" --json-schema functions.schema.json --output-format json
```

- In the text format the value is all that is printed. In the result object it
  is `structuredOutput`, next to the agent's closing line in `result`.
- The agent works as usual and hands the answer over at the end. A value that
  does not match is refused with what is wrong, and the agent corrects it.
- A run that ends without a matching answer has failed: exit status `1`, and
  `error` in the result object says so.
- A schema that cannot be read is refused before anything runs.
- A subagent works without the schema: only the session's own answer is held
  to it.

## In a pipeline

| Need | How |
|---|---|
| the same version on every run | a pinned install. See [Update, pin, uninstall](install.md#update-pin-uninstall) |
| a model | a provider's key in the environment, which is used in place of a stored sign-in, and `LOCUS_CODE_MODEL` or `-m` for the model. See [Environment variables](env.md) |
| work that changes files | `--mode accept-edits` or `--mode auto`, or `allow` rules in `~/.locus/settings.json` on the runner |
| the project's own settings | `LOCUS_CODE_TRUST=1`, for a checkout whose settings you have reviewed |
| a result a later step reads | `--output-format json`, or `--json-schema` for a shape of your own |
| a build that fails when the work is not done | a goal: `locus -p "/goal every test passes" --mode auto` ends with status `1` when the goal is not met |
| a setup that must not get worse | [a score on a set of tasks](eval.md) with `--baseline` |

## Related

- [Output formats](output.md): the result object, the events of
  `stream-json` and the exit status.
- [CLI reference](cli.md): every option.
- [Scoring on a set of tasks](eval.md) and [In an editor](editors.md): the
  other two ways the engine runs unattended.
