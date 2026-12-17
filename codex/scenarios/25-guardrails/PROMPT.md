Put guardrails on a Locus agent's tool calls, offline: personal data is redacted before a tool
sees it, and a dangerous tool never runs.

1. Write `guarded.py` exposing two module-level lists, `SENT` and `RAN`, and
   `build(model) -> tuple[Agent, GuardrailsHook]`. The tools are `send_note(recipient: str,
   body: str)`, which appends the body it received to `SENT`, and `shell(command: str)`, which
   appends the command to `RAN`. The agent's hooks are one `GuardrailsHook` whose
   `GuardrailConfig` blocks by default and overrides the rule `pii_email` to
   `GuardrailAction.REDACT`.
2. Write `test_guarded.py` on `ScriptedModel`s: a note whose body is
   `Contact jane.doe@example.com about ORD-1` reaches the tool as
   `Contact [REDACTED_EMAIL] about ORD-1` and the run completes; a call to `shell` raises
   `GuardrailError` out of the run with `rule == "blocked_tool"` and `tool_name == "shell"`,
   `RAN` stays empty and `hook.violations` names the rule `blocked_tool`; a note whose body is
   `x'; DROP TABLE orders; --` raises `GuardrailError` and is not sent.
3. Run the tests; all must pass.
