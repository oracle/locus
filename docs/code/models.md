---
description: "Locus Code signs in to OCI Generative AI, a hosted provider or an endpoint of your own: choosing a model, how hard it thinks, and what a session costs."
---

# Signing in, models and cost

Connecting a model provider, choosing a model and how hard it thinks, and what
a session costs.

## Sign in

```bash
locus login
```

Choose a provider, then connect it the way that provider works. Several
sign-ins are kept side by side, and `/model` moves a session between them.

Each question is a dialog: the arrow keys move, Enter chooses and Esc
leaves without storing anything. [The keys](cli.md#locus-login) are the ones
of a question inside a session.

| Provider | How it is connected |
|---|---|
| OCI Generative AI | an Oracle Cloud profile; a profile with a session signs in through the browser |
| OCI Dedicated AI Cluster | the same Oracle Cloud profile, and an endpoint chosen from the ones it can see. See [Dedicated AI Clusters](#dedicated-ai-clusters) |
| Anthropic, OpenAI, OpenRouter and the other hosted providers | an API key |
| Any other endpoint | its URL and a key: a gateway, a proxy or a local server that speaks the OpenAI or the Anthropic API |

| Command | Action |
|---|---|
| `locus login` | choose from a menu |
| `locus login anthropic` | connect a provider by name |
| `locus login dedicated` | connect an endpoint of a Dedicated AI Cluster; its models are written `oci-dedicated:<endpoint>` |
| `locus login --url https://gateway.example.com/v1 --name gateway` | connect an endpoint; its models are written `gateway:<model>` |
| `locus login --all` | the menu with every provider the SDK reaches |
| `locus login --status` | what is signed in, and how |
| `locus logout [name]` | remove a stored sign-in |

Inside a session `/login` and `/logout` do the same. `/login` then offers to
move the session to the provider just connected.

A key is tried against the provider before it is stored. One the provider
rejects is not stored. One that could not be tried, because the network or
the endpoint's model list was out of reach, is stored only when you say so.

What happens to a stored key:

- It is kept in `credentials.json` in the Locus Code home folder, a file only
  you can read.
- It is used to reach the provider and for nothing else. The commands the
  agent runs do not get it, and the agent's file tools are refused on the
  file.
- A provider key that turns up in what a tool returns is replaced before the
  model or the transcript sees it.
- A key in the environment is used in place of the stored one for the same
  provider: it was set for this shell.

In a script the key comes on standard input:

```bash
printf '%s' "$KEY" | locus login --url https://gateway.example.com/v1 \
    --name gateway --model my-model --key-stdin
```

## Models

A model is named `provider:model`. The first of these that is set decides:

1. `--model`
2. the `LOCUS_CODE_MODEL` environment variable
3. `model` in the settings
4. the provider signed in to last with `locus login`
5. what the environment offers: an OCI configuration file, then
   `OPENAI_API_KEY`, then `ANTHROPIC_API_KEY`

The prefix is a provider of the SDK, or the name you gave an endpoint when
you connected it.

For OCI Generative AI the engine reads the standard OCI configuration.

| Variable | Meaning |
|---|---|
| `OCI_PROFILE` | the profile in `~/.oci/config` |
| `OCI_REGION` | the region that serves the model |
| `OCI_COMPARTMENT_ID` | the compartment the calls are made in |

Some OCI models are served on the responses endpoint only: the Codex family,
the `-pro` models and the GPT-5.6 and GPT-6 families. The engine reaches them
there without a setting.

Claude models need a sign-in (`locus login anthropic`) or a key in the
environment:

```bash
export ANTHROPIC_API_KEY=...
locus --model anthropic:claude-opus-5-5
```

A Claude session caches its prompt: each step pays in full only for what it
added to the conversation. `"providers": {"anthropic": {"prompt_cache": false}}`
turns that off.

The model credentials the engine reads from the environment
(`ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `OPENAI_API_KEY`) are not passed
to the commands the agent runs. `env` in the settings passes one on purpose.

The same values can live in the settings, with a list of models for the
`/model` menu:

```json
{
  "model": "oci:openai.gpt-4.1",
  "models": ["oci:openai.gpt-4.1", "oci:meta.llama-3.3-70b-instruct"],
  "providers": {
    "oci": {"profile": "DEFAULT", "region": "us-chicago-1", "compartment_id": "ocid1.compartment..."}
  }
}
```

## Dedicated AI Clusters

A Dedicated AI Cluster of OCI Generative AI hosts a model for your tenancy,
and the model is reached through an endpoint. One sign-in connects the
endpoints your Oracle Cloud profile can see:

```bash
locus login dedicated
```

It is also the second row of the `locus login` menu and of `/login`.

What the sign-in asks:

1. The Oracle Cloud profile, as for OCI Generative AI. A profile with a
   session signs in through the browser when the session has expired.
2. The region the cluster is in.
3. The endpoint sessions start on, from a list of the active endpoints of
   that region with the model each serves.

What it reads for you:

- The list holds the endpoints of every compartment the profile may look at,
  so no compartment is asked for.
- An endpoint that is not listed is pasted by its OCID. Its region is read
  from the OCID, and its compartment from the endpoint.
- An endpoint the profile may use and not look at is kept as pasted, and its
  compartment is asked for.

Every endpoint that was listed is kept with the sign-in, and `/model` offers
them. Signing in again reads the list again. `locus logout oci-dedicated`
removes the sign-in; nothing in Oracle Cloud is changed by either.

| Model string | What it names |
|---|---|
| `oci-dedicated:<name>` | an endpoint by the name it was listed under |
| `oci-dedicated:<endpoint OCID>` | an endpoint by its OCID; one that was not listed is asked in the compartment of the endpoint chosen at the sign-in |
| `oci:<endpoint OCID>` | an endpoint through the OCI Generative AI sign-in, in that sign-in's compartment |

`<name>` and `<endpoint OCID>` stand for your own: the name is the
endpoint's name in Oracle Cloud, in lower case, with `-` for what a model
string cannot hold. The same strings work with `--model`, `/model`,
`LOCUS_CODE_MODEL` and `model` in the settings.

A session on an endpoint differs from one on the shared models:

| What | On an endpoint |
|---|---|
| Effort | no level is sent, and `/effort` says the model has no such setting |
| Pictures | not sent: the session treats the model as one that cannot see |
| Cost | none is shown, because a cluster is billed by the hour; `prices` in the settings states one |
| Context window | the hosted model's, where it is known; otherwise 128,000 tokens are assumed |
| [The check on automatic mode](permissions.md#the-check-on-automatic-mode) and [the check of the answer](working.md#a-check-of-the-answer) | asked of the model the session is on |
| Web search | off, unless `webSearch` names the model that searches |

Nothing a session on a cluster sends goes to another model unless the
settings name one: `autoMode.model`, `answerCheck.model` or `webSearch.model`.

## Reasoning

A model that reasons before it answers shows it: a "Thought" row with the
first lines, and all of it with Ctrl+O. What is shown is the summary the
provider returns, not the model's raw reasoning.

| What | How |
|---|---|
| Do not ask for reasoning | `"reasoning": {"show": false}` |
| Do not send a step's reasoning back with the next step | `"reasoning": {"carry": false}` |

Reasoning is carried from one step to the next within a task, on Anthropic's
own endpoint only. Other providers get the conversation without it.

### How hard the model thinks

One scale, `low`, `medium`, `high`, `xhigh` and `max`, sets how much a model
thinks before it acts. Higher levels are slower and cost more.

| What | How |
|---|---|
| Choose from a list | `/effort` |
| Set a level | `/effort high` |
| Go back to what the model runs at by itself | `/effort default` |
| See what holds, and why | `/effort status`, or the Effort row of `/status` |
| Start a run at a level | `locus --effort high`, or `LOCUS_CODE_EFFORT=high` |
| A level for every model without a choice of its own | `"reasoning": {"effort": "medium"}` in the settings |

The level in force is shown beside the model, under the prompt.

Which models have the setting:

- Claude models from 4.6 on. Opus 4.6 and Sonnet 4.6 have no `xhigh`.
- OpenAI's reasoning models: the GPT-5 family, the GPT-6 family and the
  o-series, reached directly, through OCI Generative AI, through OpenRouter or
  through a compatible endpoint. The older ones stop at `high` or `xhigh`.
- Other models have none, and `/effort` says so.

What to expect:

- A level above what the model takes runs at the highest level it does take,
  and the answer to `/effort` says which.
- A choice is kept for the model it was made on, in `preferences.json`, and
  holds in later sessions on that model. `max` is the exception: it holds for
  the session it was chosen in.
- Without a choice, a Claude model runs at its usual level: `medium` on Opus
  5.5, Sonnet 5.5 and Haiku 5.5, `xhigh` on Opus 4.7, `high` on the others.
  An OpenAI model is sent no level, so its provider's default holds.
- When a provider refuses a level, Locus Code reads the levels it names,
  moves to the nearest one and asks you to send the message again.
- A subagent follows the session. On another model it runs at the level
  chosen for the session, brought down to the nearest one that model has;
  without a choice it runs as that model does by itself.
- A subagent type can name a level of its own: `effort: low` in the front
  matter of its file in `.locus/agents/`. In a folder you have not trusted
  the line is left out, as the `model` line is.

Where two sources name a level, the first of these wins:

1. the administrator's settings file
2. for a subagent, the `effort` line of its file
3. the session: `/effort`, `--effort` or `LOCUS_CODE_EFFORT`
4. your last choice for the model
5. `reasoning.effort` in the settings
6. the model's usual level

## Cost

`/cost` and the status line show what the session has cost. The figure is
worked out from the tokens each model call reports and the model's price per
million tokens: a prompt read back from the provider's cache is counted at
its cache price. Subagents, web searches and the advisor are included.

- Prices are list prices, so the figure is an estimate. Where the provider
  reports the cost of a call itself, that figure is used.
- Oracle Cloud Infrastructure bills a vendor's model at its own rates, which
  are not known here: a session on such a model shows no cost until the
  settings say what it costs.

```json
{
  "prices": {
    "oci:openai.gpt-5.5": {"input": 1.25, "output": 10, "cacheRead": 0.125}
  }
}
```

The numbers are US dollars per million tokens. `cacheRead` and `cacheWrite`
are optional. A price in the settings also replaces a list price.
