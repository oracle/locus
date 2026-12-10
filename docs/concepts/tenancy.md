---
title: "Multi-tenancy on OCI: one agent across tenancies"
description: "Run multi-tenant AI agents on Oracle Cloud: name each OCI tenancy once, build models and clients signed for it, run the same work across tenancies in parallel, and stop work in one tenancy from using another's resources."
---

# Multi-tenancy on OCI

A multi-tenant agent serves several customers, regions or business units from one process, and each of them lives in its own OCI tenancy: its own identity, its own compartment, its own Generative AI endpoint.

`locus.tenancy` makes that tenancy a first-class object. You name it once, and everything built from it is signed for it and bound to it.

| You need | Use |
| --- | --- |
| One tenancy and how to sign for it | `Tenancy` |
| The tenancies a process may work in | `TenancyRegistry` |
| A model, embedder or OCI client of a tenancy | `tenancy.model()`, `tenancy.embedder()`, `tenancy.client()` |
| The same work once per tenancy | `across_tenancies()` |
| The tenancy the current work runs in | `current_tenancy()` |

{{ locus_diagram tenancy-execution }}

## Tenancy or tenant

The two words mean different things in the SDK.

- A **tenancy** is the OCI account: the identity that signs a request, the region and the compartment. It is what this page is about.
- A **tenant** is a customer inside one database, as in `PgCheckpointer(tenant=...)`, `PgMemory` and `TenantDecisionRouter`.

{{ locus_diagram tenancy-or-tenant }}

A tenancy may hold many tenants. Use a tenancy when customers must not share an account, and a tenant when they share one and are kept apart by a key.

## Name a tenancy

A `Tenancy` takes a name and an identity. The name is the handle used in code, events and audit.

```python
from locus.tenancy import ProfileAuth, Tenancy, TenancyRegistry

registry = TenancyRegistry(
    [
        Tenancy(
            "americas",
            ProfileAuth("AMERICAS"),
            genai_region="us-chicago-1",
            labels={"residency": "us"},
        ),
        Tenancy(
            "europe",
            ProfileAuth("EUROPE"),
            genai_region="eu-frankfurt-1",
            labels={"residency": "eu"},
        ),
    ]
)

europe = registry["europe"]
```

{{ locus_diagram tenancy-anatomy }}

Four identities are supported.

| Identity | Signs with |
| --- | --- |
| `ProfileAuth` | A section of an OCI config file: its session token when it has one, else its API key |
| `ApiKeyAuth` | An API key given by file or by the name of an environment variable |
| `InstancePrincipalAuth` | The compute instance the process runs on |
| `ResourcePrincipalAuth` | The function, container instance or OKE workload the process runs as |

Resolution is strict. A region, a compartment or a credential comes from the tenancy or from its identity, and never from the process environment.

That is what lets two tenancies live in one process: neither can pick up the other's `OCI_REGION` or default profile. A value that is missing raises `TenancyConfigError` instead of falling back.

## Keep the registry in a file

A registry can be read from a TOML file, so the list of tenancies is configuration and not code.

```toml
[tenancies.americas]
genai_region = "us-chicago-1"
labels = { residency = "us" }
auth = { kind = "profile", profile = "AMERICAS" }

[tenancies.europe]
genai_region = "eu-frankfurt-1"
labels = { residency = "eu" }
auth = { kind = "api_key", tenancy = "ocid1.tenancy.oc1..example", user = "ocid1.user.oc1..example", fingerprint = "aa:bb:cc", key_env = "EUROPE_API_KEY" }
```

```python
from locus.tenancy import TenancyRegistry

registry = TenancyRegistry.from_file("tenancies.toml")
```

The file references secrets and never holds them. A key is named by `key_file` or `key_env`; a file that carries `key_content`, `pass_phrase` or a password is refused.

## Build an agent of a tenancy

`tenancy.model()` returns an OCI Generative AI model whose identity, compartment and region are the tenancy's. Pass it to `Agent` like any other model.

```python
from locus import Agent
from locus.tenancy import ProfileAuth, Tenancy

europe = Tenancy("europe", ProfileAuth("EUROPE"), genai_region="eu-frankfurt-1")

agent = Agent(
    model=europe.model("openai.gpt-4.1"),
    system_prompt="Answer in one short sentence.",
)
print(agent.run_sync("What is 20 plus 22?").message)
```

- `tenancy.model(name, api="responses")` uses the OCI Responses API.
- `tenancy.embedder()` returns OCI embeddings of the tenancy for RAG.
- `tenancy.client(SomeOciClient)` returns any OCI SDK client signed for it.

The arguments that say whose the model is cannot be overridden. Passing `profile`, `compartment_id` or `region` to `tenancy.model()` raises `TenancyConfigError`.

## Run the same work across tenancies

`across_tenancies()` runs an async function once per tenancy, each call inside its own tenancy.

```python
import asyncio

from locus import Agent
from locus.tenancy import ProfileAuth, Tenancy, TenancyRegistry, across_tenancies

registry = TenancyRegistry(
    [
        Tenancy("americas", ProfileAuth("AMERICAS"), genai_region="us-chicago-1"),
        Tenancy("europe", ProfileAuth("EUROPE"), genai_region="eu-frankfurt-1"),
    ]
)


async def greet(tenancy: Tenancy) -> str:
    agent = Agent(model=tenancy.model("openai.gpt-4.1"))
    result = await asyncio.to_thread(agent.run_sync, f"Say hello from {tenancy.name}.")
    return result.message


results = asyncio.run(across_tenancies(greet, registry))
for result in results:
    print(result.tenancy.name, result.status, result.value or result.error)
```

Each tenancy gets a `TenancyResult`: `ok` with the value, `failed` with the error, or `skipped`.

One tenancy's failure never raises from `across_tenancies()` and never stops the others. Call `results.raise_for_failures()` when a failure anywhere should be an error.

| Option | What it does |
| --- | --- |
| `mode="parallel"` | Runs the tenancies at once. The default |
| `mode="sequential"` | Runs them one after another, in the order given |
| `max_concurrency=4` | Caps how many run at once in parallel mode |
| `on_error="collect"` | Runs every tenancy and records failures. The default |
| `on_error="stop"` | Ends at the first failure; the rest are recorded as skipped |

Select the tenancies by label when the work is for some of them only.

```python
import asyncio

from locus.tenancy import ProfileAuth, Tenancy, TenancyRegistry, across_tenancies

registry = TenancyRegistry(
    [
        Tenancy("americas", ProfileAuth("AMERICAS"), labels={"residency": "us"}),
        Tenancy("europe", ProfileAuth("EUROPE"), labels={"residency": "eu"}),
    ]
)


async def name_of(tenancy: Tenancy) -> str:
    return tenancy.name


results = asyncio.run(across_tenancies(name_of, registry.select(residency="eu")))
print(results.values())
```

## Tenant isolation: the guard

A model or embedder built from a tenancy is bound to it. Inside `across_tenancies()`, or inside `with tenancy.active():`, a resource of another tenancy refuses to run.

```python
import asyncio

from locus.tenancy import ProfileAuth, Tenancy, TenancyMismatchError

americas = Tenancy("americas", ProfileAuth("AMERICAS"), genai_region="us-chicago-1")
europe = Tenancy("europe", ProfileAuth("EUROPE"), genai_region="eu-frankfurt-1")
european_model = europe.model("openai.gpt-4.1")

with americas.active():
    try:
        asyncio.run(european_model.complete([]))
    except TenancyMismatchError as refused:
        print(refused)
```

The check runs before the call does any work, so a mismatch never reaches the network.

Three rules follow from it.

- Work does not move between tenancies mid-run. Entering a second tenancy while one is active raises `TenancyMismatchError`.
- The caller that works across tenancies stands outside all of them. Calling `across_tenancies()` inside an active tenancy is refused.
- Only what the work returns crosses back to the caller.

Code that works in one tenancy and never activates it is unaffected: with no active tenancy the check passes.

## When to use it

- **A SaaS agent with a tenancy per customer.** One deployment, one agent definition, each customer's data and model calls in the customer's own account.
- **Data residency.** The same agent runs for the European and the American business unit, each on the Generative AI endpoint of its own region.
- **Fleet operations.** A nightly job runs the same check in every tenancy and reports per tenancy, with one failure not hiding the others.

## Questions

**Does each tenancy need its own process?** No. Tenancies resolve their own region, compartment and credentials, so any number of them work side by side in one process.

**Is `across_tenancies()` a security boundary?** It is a guard against mistakes in your own code: the wrong model in the wrong run. The boundary itself is OCI's, where each tenancy's identity can only reach what its policies allow.

**Can I use it with instance or resource principals?** Yes. Give the tenancy a `compartment_id`, because a principal's own tenancy is not necessarily the one being called.

**Does it replace `PgCheckpointer(tenant=...)`?** No. That keeps customers apart inside one database. The two combine: a tenancy per account, tenants within it.

## See also

- [OCI Generative AI](providers/oci.md) for the models a tenancy serves.
- [OCI Responses API](oci-responses.md) for `tenancy.model(..., api="responses")`.
- [Tenancy API reference](../api/tenancy.md).
