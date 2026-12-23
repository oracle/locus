# Codex scenarios

A series of tasks that Codex builds with Locus from the skill alone, each with
an automatic check. Together they exercise the SDK the way an application
does:

- **The agent and its tools:** a typed answer with a termination rule, a
  checkpointed conversation, a playbook with a custom hook, guardrails on
  tool calls, a hook that pauses the run for a person, a retrieval tool, tools published and consumed over MCP, a
  long run compacted to fit a small context window, a second model that
  takes over when the first is unwell.
- **The control layer:** a gated tool and its audit trail, a hold a person
  approves and a run that resumes, a policy kept in a linted file and reloaded
  without a deploy, a tool-call judge, a signed audit export verified from
  the command line, the permission rules of a coding agent, the coding
  harness behind the gate.
- **Agents together:** a `StateGraph` fan-out, an orchestrator with
  specialists, a pipeline and an escalation, a peer served over A2A.
- **Running it:** an agent served over HTTP, background runs a client leaves
  and rejoins, an evaluation suite that gates a build, work across OCI
  tenancies, a deployment to OCI prepared as a dry run, an agent on OCI
  Generative AI.

| Directory | What Codex builds | Live |
|---|---|---|
| `01-gated-refund-agent` | `gate_tool` with an argument-derived `Action`, allow / hold / deny on the trail, tests on `AgentTestClient` | |
| `02-hold-and-resume` | `on_refusal="interrupt"`, `FileApprovals`, `FileCheckpointer`, `agent.resume(..., perform_dangling=True)`; the refund runs once | |
| `03-stategraph-fanout` | `StateGraph` with `Send` fan-out and a merge node, `get_mermaid()` | |
| `04-rag-grounded-tool` | `RAGRetriever` over `InMemoryVectorStore` with an embedding double, `create_rag_tool` | |
| `05-harness-gated-workspace` | `build_harness(MemoryBackend, wrap=gate_tool)`: reads pass, writes held, `preview` | |
| `06-checkpointed-conversation` | `FileCheckpointer` and `thread_id` across agent instances | |
| `07-serve-and-invoke` | `AgentServer` with an API key, tested with FastAPI's test client | |
| `08-orchestrator-specialists` | `create_orchestrator` with two `Specialist`s on doubles | |
| `09-typed-answer-eval` | `output_schema`, `MaxIterations \| ToolCalled`, `EvalRunner` | |
| `10-oci-live-agent` | an agent on `oci:openai.gpt-5.5` with one tool, one live call | yes |
| `11-permission-rules` | `PermissionRules`, `verdict_action`, `VERDICT_POLICY`, `parse_command` | |
| `12-playbook-and-hooks` | `Playbook` with `PlaybookEnforcerHook` and a custom `HookProvider` | |
| `13-policy-file-and-lint` | `policy.yaml` with a `governs:` block, `locus policy lint` and `locus policy explain`, `PolicyWatcher` as the gate's policy, a reload without rebuilding the tools | |
| `14-tool-call-judge` | `gate_tool(judge=ToolCallJudge(...))` on a model double: the judge tightens an allow, fails closed, skips a read-only tool, and is on the trail | |
| `15-eval-suite-ci-gate` | a `cases.json` suite with `require_receipts`, `EvalRunner`, `EvalGate` against a baseline, `diff_reports`, `locus eval run` | |
| `16-oci-tenancies` | `TenancyRegistry.from_file`, `across_tenancies` with `current_tenancy()`, `select()` by label, one tenancy's failure collected | |
| `17-a2a-peer-agent` | `A2AServer` with an `AgentSkill`, the agent card, `A2AClient.send_message` in process | |
| `18-resumable-server-runs` | `AgentServer` threads and runs: `POST /threads/{id}/runs`, the event stream, a rejoin with `Last-Event-ID` | |
| `19-pipeline-and-handoff` | `SequentialPipeline`, then `create_handoff_manager` and `execute_handoff` with `HandoffReason.ESCALATION` | |
| `20-mcp-tool-server` | `LocusMCPServer` over stdio, `MCPClient(allowed_tools=...)`, the listed tools as Locus tools on a second agent | |
| `21-deploy-oci-dry-run` | `locus deploy init` for OCI Container Instances, the generated agent server with a tool, `locus deploy plan` and `locus deploy apply` as dry runs | |
| `22-signed-audit-export` | an `AuditTrail` signed with `Ed25519Signer`, `export_jsonl`, `verify_jsonl` and `check_jsonl` against an anchored head, `locus audit verify` | |
| `23-model-fallback` | `FallbackChain` over two models on doubles: failover on a rate limit, the circuit breaker, `FallbackEvent` and `chain.metrics` | |
| `24-context-compaction` | `TieredCompaction` with `ClearToolResults` on a small window, `CompactionEvent`s from the stream, old tool results as stubs | |
| `25-guardrails` | `GuardrailsHook` with a `GuardrailConfig`: an address redacted in a tool argument, a blocked tool and an injection pattern refused with a `GuardrailError` | |
| `26-approval-pause` | `SteeringHook` with `interrupt_tools`: the run pauses before the tool runs, `resume("approve")` performs the held call, any other answer declines it | |

## Run them

```bash
pip install "locus-sdk[oci]"                         # the locus command, with the skill
python codex/scenarios/run.py --skip-live            # the offline series
python codex/scenarios/run.py                        # with the live scenario; OCI_PROFILE and OCI_REGION set
python codex/scenarios/run.py --codex-profile oci    # Codex itself on OCI Generative AI (examples/codex-on-oci)
python codex/scenarios/run.py --only 02-hold-and-resume
```

For each scenario the runner makes an empty project directory under
`out/scenarios/<name>`, starts `locus codex run --exec` there with a short
preamble (create `.venv`, install Locus and pytest, work offline unless told
otherwise, never print a credential, report at the end) followed by the
scenario's `PROMPT.md`, and when Codex returns runs the scenario's `check.sh`
in that directory: the tests Codex wrote must pass, and the behaviour the task
asked for is exercised once more from outside. Transcripts, Codex's report and
the check output are kept under `out/scenarios/_runs/<name>`; the summary
table is printed and written to `out/scenarios/_runs/summary.md`. The exit
status is the number of scenarios that did not pass.

`--locus-install "/path/to/checkout[oci]"` makes Codex install Locus from a
checkout instead of PyPI, which is how a change to the SDK or to the skill is
tried before a release. `--parallel 3` runs three at a time; each Codex run
takes a few minutes.

## Add one

Make a directory `NN-slug/` with a `PROMPT.md` that names the files to write
and the behaviour the tests must prove, and a `check.sh` that runs from the
project root with `.venv/bin/python`, exits non-zero on failure, and prints a
line beginning `ok:` and a space for each thing it confirmed. Add a `live` file when
the task makes a model call. Keep the task buildable from the skill: it should
name Locus concepts, not file paths inside the SDK.
