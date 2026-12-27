---
description: "Locus Code signs in to OCI Generative AI, a hosted provider or an endpoint of your own: choosing a model, how hard it thinks, and what a session costs."
---

# Signing in, models and cost

This page is the reference for connecting a model provider, choosing a
model, setting how hard it thinks and reading what a session costs. For a
first sign-in, [Connect a model](connect.md) takes each provider step by
step.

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
  provider: it was set for this shell. A sign-in tries that key once, and
  when the provider refuses it the stored key is used.

In a script the key comes on standard input:

```bash
printf '%s' "$KEY" | locus login --url https://gateway.example.com/v1 \
    --name gateway --model my-model --key-stdin
```

### Signing in to OCI Generative AI

`locus login oci` reads the profiles of your Oracle Cloud configuration
(`~/.oci/config`, or the file `OCI_CONFIG_FILE` names) and asks four things:

1. **The profile.** Up to five of the file's profiles are offered, each
   marked `browser sign-in` or `API key`, and another is typed by its name.
   With the OCI command line installed, "New browser sign-in" makes a
   profile: you name it and choose the region your account is in.
2. **The region that serves the models.** `us-chicago-1` comes first, since
   most Generative AI models are there.
3. **The compartment** the models are used in: paste its OCID, or take the
   tenancy's root compartment.
4. **The model** a session starts on.

What to expect:

- A profile that signs in through the browser needs the OCI command line
  (the `oci` program). When its session has run out, the browser opens, and
  Locus Code waits up to five minutes for you to finish there.
- A profile with an API key needs nothing else.
- No key of the profile is read or stored. `credentials.json` keeps the
  profile's name, the region, the compartment and how the profile signs in.

### Providers by name

`locus login <name>` connects one provider without the menu.

| Name | Provider | Connected with |
|---|---|---|
| `oci` | OCI Generative AI | an Oracle Cloud profile |
| `oci-dedicated` | [a Dedicated AI Cluster](#dedicated-ai-clusters) of OCI Generative AI | an Oracle Cloud profile, and an endpoint of yours |
| `anthropic`, `openai`, `openrouter` | Anthropic, OpenAI, OpenRouter | an API key |
| `cerebras`, `deepseek`, `fireworks`, `gemini`, `groq`, `mistral`, `nvidia`, `perplexity`, `together`, `xai` | the other hosted providers | an API key |
| `runpod` | a RunPod endpoint | its address and a key |
| `litellm` | a LiteLLM gateway on this machine, port 4000 | its key |
| `ollama`, `lmstudio`, `vllm`, `llamacpp` | a model server on this machine, at the port it usually has | no key |
| `custom` | any other endpoint | its address and, where it asks for one, a key |

- A provider's label works as well as its name, and so do the usual words
  in the table below.
- A server at another address or port is connected as an endpoint:
  `locus login --url http://localhost:9000/v1 --name local`.
- `/model` offers the first eight models an endpoint listed when it was
  connected. Any other is reached by its id: `/model local:<id>`.

| Also accepted | For |
|---|---|
| `claude` | `anthropic` |
| `gpt`, `chatgpt` | `openai` |
| `grok` | `xai` |
| `codex`, `oracle`, `genai` | `oci` |
| `dedicated`, `dac`, `cluster` | `oci-dedicated` |
| `url`, `endpoint`, `gateway`, `other` | `custom` |

## Models

A model is named `provider:model`. The first of these that is set decides:

1. `--model`
2. the `LOCUS_CODE_MODEL` environment variable
3. `model` in a [settings file](settings.md#settings-files)
4. the provider signed in to last with `locus login`
5. what the settings or the environment name: `providers.oci` in the
   settings, then `OCI_PROFILE` (or `LOCUS_OCI_PROFILE`), then
   `OPENAI_API_KEY`, then `ANTHROPIC_API_KEY`

"The settings" on this page are `~/.locus/settings.json`, for every
project, and `.locus/settings.json` or `.locus/settings.local.json` in a
project. A project's files are read for `model`, `models`, `providers` and
`prices` once [the folder is trusted](security.md#trust).

An Oracle Cloud configuration file alone starts nothing: it can hold several
profiles, and none of them says which region serves the models.

The prefix is a provider of the SDK, or the name you gave an endpoint when
you connected it.

For OCI Generative AI the engine reads the standard OCI configuration.

| Variable | Meaning |
|---|---|
| `OCI_PROFILE` | the profile in `~/.oci/config` |
| `OCI_REGION` | the region that serves the model |
| `OCI_COMPARTMENT_ID` | the compartment the calls are made in |

OCI Generative AI serves its models on three APIs. The engine picks the one
a model answers on, without a setting:
[the API an OCI model is reached on](#the-api-an-oci-model-is-reached-on).

Claude models need a sign-in (`locus login anthropic`) or a key in the
environment:

```bash
export ANTHROPIC_API_KEY=...
locus --model anthropic:claude-opus-5-5
```

A Claude session caches its prompt: each step pays in full only for what it
added to the conversation. `"providers": {"anthropic": {"prompt_cache": false}}`
turns that off.

The model credentials the engine reads from the environment are not passed
to the commands the agent runs or to a language server: `ANTHROPIC_API_KEY`,
`ANTHROPIC_AUTH_TOKEN`, `OPENAI_API_KEY` and the key variable of every other
provider that can be connected. The value of each is replaced where it
turns up in what a tool returns. `env` in the settings passes one on
purpose.

The same values can live in the settings, with a list of models for the
`/model` menu:

```json
{
  "model": "oci:openai.gpt-oss-120b",
  "models": ["oci:openai.gpt-oss-120b", "oci:meta.llama-3.3-70b-instruct"],
  "providers": {
    "oci": {"profile": "DEFAULT", "region": "us-chicago-1", "compartment_id": "ocid1.compartment..."}
  }
}
```

The model ids are examples.
[The models Oracle serves](https://docs.oracle.com/en-us/iaas/Content/generative-ai/pretrained-models.htm)
differ by region, and an account reaches the ones its policies allow.

### The API an OCI model is reached on

OCI Generative AI serves its models on three APIs. The engine picks one from
the model's id each time it sets a model up, so every model a session uses
follows the same rule.

| The model | The API | Why |
|---|---|---|
| an id that starts `cohere.`, or the endpoint of a [Dedicated AI Cluster](#dedicated-ai-clusters) | the Generative AI chat API, called through the OCI SDK | OCI serves these on its own chat API only |
| a model the Chat Completions API does not serve, or one that refuses tools there while it reasons | the Responses API, `/openai/v1/responses` | it is the API that serves them with tools |
| every other model | the Chat Completions API, `/openai/v1/chat/completions` | it is where OCI serves the rest |

What is the same on all three:

- **The sign-in.** One `locus login oci` reaches them all, with the same
  profile, region and compartment.
- **The model string.** `oci:<model id>` is all that is written. No setting
  names an API.
- **The conversation.** The session keeps it and sends it with each request.
  On the Responses API, OCI is asked not to store it.
- **The tools.** They run on your machine, under the same
  [permissions](permissions.md).

Two things to know:

- A session on an endpoint of a cluster sends no effort level and no
  picture. [Dedicated AI Clusters](#dedicated-ai-clusters) has the full list.
- [Web search](tools.md#web-search) with an OCI model goes through the
  Responses API, whichever API the session's own model is on.

The Python SDK calls the three its transports. Its page on
[OCI GenAI models](../how-to/oci-models.md) shows each one in code.

### Without a model

`locus --model demo:coder` starts a stand-in that needs no sign-in and sends
nothing anywhere. It does not understand language: it reacts to a few
keywords, and the tools it calls are real.

| Type | It |
|---|---|
| `read README.md`, `search TODO` | reads a file, searches the project |
| `edit README.md`, `write notes.txt` | changes or creates a file, and asks first |
| `run ls -la` | runs a command, and asks first |
| `todo`, `explore`, `ask` | keeps a task list, starts a subagent, asks you a question |
| `markdown`, `think about it` | prints formatted text, shows reasoning before the answer |
| `slow` | runs a long command, to try Esc |

### When the model does not answer

A provider can be overloaded, limit your rate, return an error or reject a
sign-in that has run out. Without more, the call is tried again a few times
and then the turn fails. `fallback` in the settings names other models to ask
instead, in order:

```json
{
  "fallback": {
    "models": ["anthropic:claude-sonnet-5-5", "oci:openai.gpt-oss-120b"],
    "after": 60
  }
}
```

- The call that failed is made again on the next model, and the work goes
  on. You are told: `oci:openai.gpt-5.5 did not answer`, with the reason and
  the model asked instead. The session's model stays the one you chose, and
  is asked first at every call.
- `after` is how many seconds a model may take to start answering before the
  next one is asked, from 5 to 600. Left out, a model is waited for as long
  as its provider keeps the call open.
- A model that failed three times within a minute is left out for half a
  minute, then tried again with one call.
- A request the provider refuses because of the request is not sent to
  another model: a conversation too long for it, a picture it cannot read.
  An answer that has begun is never continued by another model.
- Subagents and `/compact` fall back the same way. A subagent whose file
  names a model of its own runs on that model alone.
- A call is priced by the model that answered it, in `/cost` and against a
  [spending limit](#a-spending-limit). `/status` shows the models and how
  many calls they answered, and the result of a run with `-p` has an
  `answeredBy` key.

Choose models you would have chosen for the work:

- Each is another provider that reads the conversation. See
  [What leaves the machine](privacy.md).
- Each has to be signed in to, and allowed by your administrator where there
  is a list. One that is not is left out, and the session says so when it
  starts.
- The tools and the context window are those of the session's model. A
  conversation that no longer fits a smaller model fails there as it would
  have failed anywhere.

`"fallback": false` turns it off.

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
| [The check on automatic mode](auto-mode.md) and [the check of the answer](answer-check.md) | asked of the model the session is on |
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
  o-series, reached directly, through OpenRouter or through a compatible
  endpoint. The older ones stop at `high` or `xhigh`.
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
    "oci:openai.gpt-oss-120b": {"input": 0.15, "output": 0.6}
  }
}
```

The numbers are US dollars per million tokens, and the ones above are an
example: take yours from your price list. `cacheRead` and `cacheWrite` are
optional. A price in the settings also replaces a list price.

### A spending limit

A session can be held to a limit: the most it may cost, the most tokens it
may use, or both. No model call starts past it.

| Set it | With |
|---|---|
| For this session | `/budget 5` for five dollars, `/budget 500k tokens` for tokens |
| For a run | `locus --budget 5`, or `LOCUS_CODE_BUDGET=5` |
| For every session | `"budget": {"maxCostUsd": 5, "maxTokens": 2000000}` in the settings |

`/budget` alone shows the limit, what is left of it and who set it. `/status`
and `/cost` show it too. `/budget +2` allows two dollars more than was spent
so far, and `/budget off` lifts the limit for the session.

The limit counts everything the session pays for: the agent's own calls, its
subagents, web searches, the advisor, and the calls nobody typed for, such as
the suggested next message and the checks. Tokens are counted as sent plus
received.

What happens at the limit:

- A turn at work ends after the step it is on, with the notice
  `Stopped at the spending limit`. The subagents it waits for end with it,
  and the ones working in the background are stopped.
- The next turn is not run. The notice says what was spent and how to go on.
- A [loop or schedule](schedules.md) that comes due is ended, so it does not
  ask again at every round.
- A run with `-p` ends with exit status `1`, and its result object has a
  `budget` key. See [Output formats](output.md#the-result-object).

A call starts only when the limit is not reached and sending the conversation
as it stands would not pass it. The reply to that call is not known before it
is written, so the limit can be passed by one reply, and by the reply of each
call a subagent already had under way. It is not passed by more than that.

What sending the conversation would cost is worked out at the full input
price, as if the provider had cached none of it. A provider that has cached
it bills less, so a session can stop with a little of its limit unspent; it
does not go over because a cache had expired.

A limit in dollars needs a price. For a model without one, such as a model
served by OCI Generative AI, the cost cannot be measured, and nothing runs
until you do one of three things:

- say what the model costs under `prices`, as above;
- limit tokens instead, or as well: `/budget 500k tokens`;
- lift the limit: `/budget off`.

The limit in force is the first of these that names one:

1. the administrator's settings file, which nobody else changes
2. the session: `/budget`, `--budget` or `LOCUS_CODE_BUDGET`, kept with the
   session, so a resumed session has the limit it was left with
3. `budget` in the settings

The limit is per session. A new session starts counting from nothing, and a
fork keeps what its original had spent.
