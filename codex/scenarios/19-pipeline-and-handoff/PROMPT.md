Compose Locus agents two ways, offline: a pipeline whose steps feed each other, then an escalation
from one tier to the next.

1. Write `support_flow.py`:
   - `async def brief(task: str) -> PipelineResult`: a `SequentialPipeline` of a research agent
     whose `ScriptedModel` answers `Finding: deploy-77 doubled p99 latency.` and a writer agent
     whose `ScriptedModel` answers `Status: deploy-77 is the cause; rollback proposed.`
   - `build_manager()` returning `(manager, l1, l2)`: two handoff agents from
     `create_handoff_agent`, `L1 Support` and `L2 Billing`, each on a `ScriptedModel` (L2 answers
     `Duplicate charge refunded.`), L1 able to escalate to L2, and a manager from
     `create_handoff_manager`.
   - `async def escalate(task: str) -> HandoffResult`: builds the manager and hands the task from
     L1 to L2 with the reason `HandoffReason.ESCALATION` and the findings `{"order": "ord-4821"}`.
2. Write `test_support_flow.py`: `brief(...)` succeeds with two outputs and the writer's line as
   `final_output`; `escalate(...)` succeeds with L2's answer as `output`; on a manager from
   `build_manager()`, a handoff to an agent id that does not exist returns `success` false with an
   `error`, and a successful handoff leaves one entry in `manager.history`.
3. Run the tests; all must pass.
