---
title: OCI tools
description: "describe_oci and use_oci: an agent discovers any OCI service, operation and parameter from the SDK, then runs it, read-only by default."
---

# OCI tools — `describe_oci` and `use_oci`

Two built-in tools put the whole Oracle Cloud Infrastructure control
plane in front of an agent without one wrapper per service.
`describe_oci` is the manual: it tells the model which services,
clients, operations and parameters exist. `use_oci` is the single
execution path: it builds the SDK client with your credentials, runs one
operation and returns the response as JSON.

Both tools read the installed OCI Python SDK at run time. That SDK is
generated from the OCI API specifications, so the services, operations
and parameters the model sees are the ones the REST API serves, and a
new OCI service shows up as soon as the `oci` package is upgraded.

{{ locus_diagram oci-tools }}

## Getting started

```bash
pip install "locus-sdk[oci]"
```

```python
from locus import Agent
from locus.tools import describe_oci, use_oci

agent = Agent(
    model="oci:openai.gpt-5.5",
    tools=[describe_oci, use_oci],
    system_prompt=(
        "Answer questions about the OCI tenancy. Call describe_oci when you "
        "are unsure of a service, client, operation or parameter, then "
        "use_oci to run it."
    ),
)

result = agent.run_sync("Which compartments are in my tenancy?")
print(result.message)
```

```bash
OCI_PROFILE=DEFAULT OCI_REGION=us-chicago-1 python oci_agent.py
```

`use_oci` signs with the profile named by `LOCUS_OCI_PROFILE` (or
`OCI_PROFILE`), else `DEFAULT`, and the auth type named by
`LOCUS_OCI_AUTH_TYPE`, else `api_key`. The model chooses the `region` of a
call. It does not choose the identity: that is yours to bind.

```python
from locus.tools import create_use_oci_tool, describe_oci

audit = create_use_oci_tool(profile="AUDIT", auth_type="security_token")
agent = Agent(model="oci:openai.gpt-5.5", tools=[describe_oci, audit])
```

`create_use_oci_tool` returns a tool with the same name and schema as
`use_oci`, signed with the profile and auth type you give it.

## `describe_oci` — discover

Each argument zooms one level further into the SDK:

| Call | Returns (`level`) |
|---|---|
| `describe_oci()` | every service module under `oci.*` (`services`) |
| `describe_oci(service="core")` | the client classes in that service (`clients`) |
| `describe_oci(service="core", client="ComputeClient")` | every operation, split into `read_only_operations` and `mutating_operations` (`operations`) |
| `describe_oci(service="identity", client="IdentityClient", operation="list_compartments")` | `signature`, `http_method`, `read_only`, `summary`, `parameters` (name, type, required, description) and `required_parameters` (`operation`) |

Nothing is fetched over the network and no credential is needed: the
tool imports the `oci` package and reads its modules, classes and method
docstrings. An unknown name returns `status: "error"` with the names
that do exist or close suggestions, so the model can correct itself.

## `use_oci` — execute

```python
use_oci(
    service="identity",
    client="IdentityClient",
    operation="list_compartments",
    parameters={"compartment_id_in_subtree": True},
    compartment_id="ocid1.tenancy.oc1..xxx",
    region="us-chicago-1",
    label="Find every compartment in the tenancy",
)
```

| Argument | Meaning |
|---|---|
| `service`, `client`, `operation` | `oci.<service>.<Client>.<operation>`, in the SDK's names |
| `parameters` | keyword arguments for the operation |
| `compartment_id` | merged into `parameters` when they do not already carry one |
| `region` | the region the call goes to; the profile's home region when omitted |
| `label` | the intent, echoed in the result for logs and traces; not sent to OCI |

Those are all the arguments a call has. The profile, the auth type and
whether the tool may write are set by `create_use_oci_tool`, not by a call.
`auth_type` is `api_key` (default), `security_token`, `instance_principal`,
`resource_principal` or `oke_workload_identity`.

The result is a dict: `status` (`"ok"` or `"error"`), `service`,
`client`, `operation`, and on success `region`, `data` (the response
mapped to its wire names), `http_status` and `opc_request_id`. A failure
from OCI, such as a `ServiceError`, comes back as `status: "error"` with
its message and the `parameters_sent`; the agent does not crash.

## Read-only by default

`use_oci` decides by the HTTP verb the SDK declares for the operation, not by
how its name starts. It runs:

- operations sent as `GET` or `HEAD`;
- a short explicit list of queries the services take as `POST`, such as
  `search_resources`, `search_logs` and `summarize_metrics_data`.

It refuses everything else with `status: "error"`, before a credential is
read: any other verb, an operation whose verb cannot be established, and a
`GET` that can return secret material (a secret's content, an initial
password, a Terraform state) or that changes what the next reader sees.

The model cannot lift the guard, and the refusal does not say how. You can,
when you build the tool:

```python
from locus.tools import create_use_oci_tool

# Admit the operations you name, and nothing else beyond the reads.
operator = create_use_oci_tool(
    allow_operations=["core.instance_action", "secrets.get_secret_bundle"],
)

# Admit every operation.
admin = create_use_oci_tool(allow_mutations=True)
```

An operator can also set `LOCUS_USE_OCI_ALLOW_MUTATIONS=1` in the process
environment, which admits every operation for every `use_oci` tool in it.

The check is a safety net, not a policy. When an agent may mutate, wrap the
tool with [`gate_tool()`](control-layer.md) so each call is weighed against a
`ControlPolicy` and recorded on an `AuditTrail`, and give the profile an IAM
policy that grants only the verbs the agent needs.

## Common gotchas

| Symptom | Likely cause |
|---|---|
| `The 'oci' SDK is not installed` | install `locus-sdk[oci]` (or `oci`) into the environment the agent runs in |
| `Operation '…' is refused: it is a mutating operation …` | the operation is not a read; build the tool with `allow_operations=[...]` where that write is intended |
| `Operation '…' is refused: it can return secret material …` | the operation reads a secret or a credential; admit it by name with `allow_operations=[...]` if the agent must read it |
| `use_oci was called with the wrong arguments` | the model passed `profile`, `auth_type` or `allow_mutations`; they are not call arguments, bind them with `create_use_oci_tool` |
| `Profile '…' is not present in ~/.oci/config` | the bound profile (or `LOCUS_OCI_PROFILE` / `OCI_PROFILE`) names a profile that does not exist |
| `NotAuthenticated` or `401` in `error` | the key, fingerprint or session token is wrong or expired; for `security_token` run `oci session authenticate` |
| `404 … NotAuthorizedOrNotFound` in `error` | the resource is in another region or compartment, or the profile lacks the IAM policy |

## Source

- [`use_oci`, `create_use_oci_tool` and `describe_oci`](https://github.com/oracle/locus/blob/main/src/locus/tools/oci.py)

## See also

- [Notebook 36 · OCI tools](../notebooks/notebook_36_oci_tools.md) — both tools step by step, then an agent that chains them.
- [OCI cloud posture](../api/integrations.md#oci-cloud-posture-read-only) — a read-only analyst built on them.
- [API: OCI tools](../api/tools.md#oci-tools) — the full signatures.
- [Tools](tools.md) — how any tool is built and run.
- [Control layer](control-layer.md) — gate a tool that changes the tenancy.
