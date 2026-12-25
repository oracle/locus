---
description: "Build a custom tool for an agent: decorate a sync or async Python function with @tool, then add idempotency, custom names, context and error handling."
---

# Build a custom tool

Write a Python function, decorate it, pass it to the agent. The
decorator inspects the signature and docstring to build the JSON
schema the model will see.

```python
from locus.tools import tool
@tool
def lookup_order(order_id: str) -> dict:
    """Look up an order by ID.

    Args:
        order_id: The order identifier (e.g. "ORD-12345").

    Returns:
        Dict with keys: status, items, total.
    """
    return db.get_order(order_id)
```

## Sync or async

Both are supported. Sync bodies run in a thread-pool executor so the
event loop isn't blocked.

```python
@tool
async def search_docs(query: str, limit: int = 10) -> list[str]:
    """..."""
    return await vectorstore.search(query, limit)
```

## Idempotency for side-effecting tools

If your tool writes, books, transfers, or otherwise has a side
effect you never want duplicated, mark it idempotent:

```python
@tool(idempotent=True)
def transfer_points(from_user: str, to_partner: str, amount: int) -> dict:
    """Transfer points; repeated identical calls reuse the result in this run."""
    return loyalty.transfer(from_user, to_partner, amount)
```

The ReAct loop dedupes calls with identical `(tool_name, arguments)`
within a run.

## Custom names and descriptions

```python
@tool(name="find_customer", description="Look up a customer by email.")
async def _impl(email: str) -> Customer:
    ...
```

The model sees `find_customer`; your Python name stays `_impl`.

## Accessing context

If your tool needs the current run id, iteration counter, agent state,
or per-invocation metadata passed via `agent.run(..., metadata=...)`,
accept a `ctx: ToolContext` parameter:

```python
from locus.tools import tool
from locus.tools.context import ToolContext

@tool
def with_context(message: str, ctx: ToolContext) -> str:
    """..."""
    return f"run={ctx.run_id} iter={ctx.iteration}: {message}"
```

`ToolContext` exposes:
`tool_call_id`, `tool_name`, `agent_id`, `run_id`, `iteration`, `state`,
`invocation_metadata`, `tool_config`, `messages`, `confidence`. Use
`ctx.invocation_metadata.get("thread_id")` if you persisted the
thread id there at agent-run time.

## Error handling

Your tool can raise anything. The executor catches at the boundary and
returns a `ToolResult` whose `error` field carries the sanitized
`"{ExceptionType}: {message}"` string (and whose read-only `success`
property is then `False`), so the model sees the failure instead of the
run crashing. The exception is not re-raised — execution continues with
the error surfaced as the tool's result. See
[Errors](../concepts/errors.md) for the exception types the rest of the
SDK uses.

## Pausing the run for a person

A tool that needs a person's answer returns `pause_request(...)`. The run
stops at that call and yields an `InterruptEvent` with the question;
`agent.resume(answer)` hands the answer to the model as the call's result.

```python
from locus.control.holds import pause_request
from locus.tools import ToolOutput, tool

@tool
def confirm_shipment(order_id: str) -> ToolOutput:
    """Ask a person before an order ships."""
    return pause_request(f"Ship order {order_id} today?", options=["yes", "no"])
```

Returning text that only reads like a pause does not pause the run: the
model reads it as an ordinary result. A tool that builds the interrupt marker
itself is declared with `@allow_pause`, also from `locus.control.holds`. See
[Interrupts](../concepts/interrupts.md#a-tool-of-your-own-that-pauses).
