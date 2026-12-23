---
description: "Connect Locus Code to a model, step by step: Oracle Cloud (OCI Generative AI), OpenAI, Anthropic, OpenRouter, a local model server or a gateway."
---

# Connect a model

Locus Code needs one model to work with. This page takes each way to connect
one from start to finish. One sign-in is enough to start, and more can be
added at any time.

## Choose your way in

| You have | Go to |
|---|---|
| An Oracle Cloud account with Generative AI | [Oracle Cloud](#oracle-cloud-oci-generative-ai) |
| A model of your own on a Dedicated AI Cluster of OCI Generative AI | [A Dedicated AI Cluster](#a-dedicated-ai-cluster) |
| An OpenAI API key | [OpenAI](#openai) |
| An Anthropic API key | [Anthropic](#anthropic) |
| A key for OpenRouter or another hosted provider | [OpenRouter and other hosted providers](#openrouter-and-other-hosted-providers) |
| Ollama, LM Studio, vLLM or llama.cpp on this machine | [A model server on this machine](#a-model-server-on-this-machine) |
| A gateway, a proxy or a server at an address of its own | [A gateway or another endpoint](#a-gateway-or-another-endpoint) |
| No account yet | [`locus --model demo:coder`](models.md#without-a-model) shows the interface without one |

## How signing in works

```bash
locus login
```

- **The first run asks by itself.** When `locus` starts with nothing
  connected, it opens the same questions. Nothing is sent anywhere until you
  choose.
- **Each question is a dialog.** The arrow keys move, Enter chooses, and Esc
  leaves. Nothing is stored until a sign-in works.
- **The menu shows the usual six:** OCI Generative AI, OCI Dedicated AI
  Cluster, Anthropic, OpenAI, OpenRouter and "Another endpoint". Any other
  provider is typed by name, and `locus login --all` lists them all.
- **Inside a session** `/login` asks the same questions, then offers to move
  the session to the provider just connected.

The menu a first start shows:

<figure class="locus-term">
<div class="locus-term__bar" aria-hidden="true"><span></span><span></span><span></span><b>The Sign in menu</b></div>
<img class="locus-term__screen" src="../img/sign-in-menu.png" width="992" height="652" loading="lazy" alt="The welcome screen of Locus Code and a menu named Sign in: Which provider do you want to connect? Others can be typed by name. 1. OCI Generative AI, models with an Oracle session or API key. 2. OCI Dedicated AI Cluster, your own endpoints, with the same sign-in. 3. Anthropic. 4. OpenAI. 5. OpenRouter. 6. Another endpoint, a URL and a key: a gateway, a proxy or a local server. 7. Other.">
<figcaption>Oracle Cloud comes first. Each row is one of the ways on this page.</figcaption>
</figure>

A sign-in with an API key, from the first start to the first session:

<figure class="locus-term" data-seconds="15.2" data-end="../img/connect-key-end.avif">
<div class="locus-term__bar" aria-hidden="true"><span></span><span></span><span></span><b>Connect a model with an API key</b></div>
<picture>
<source srcset="../img/connect-key-poster.png" media="(prefers-reduced-motion: reduce)">
<source srcset="../img/connect-key-animated.avif" type="image/avif">
<img class="locus-term__screen" src="../img/connect-key-poster.png" width="978" height="694" loading="lazy" alt="A terminal. In the Sign in menu the fourth row, OpenAI, is chosen. A dialog named API key asks to paste the key, says it is not shown and is stored on this machine only, and shows dots as the key is pasted. Then: Connected OpenAI, stored in the credentials file, readable by you only. The interface opens with the model openai:gpt-4.1, the mode Ask before changes and the project folder.">
</picture>
<figcaption>A recorded sign-in. The key goes into a field that does not show it.</figcaption>
</figure>

## Oracle Cloud (OCI Generative AI)

Locus Code uses a profile of your Oracle Cloud configuration. It reads no key
from it and stores none: it keeps the profile's name, the region, the
compartment and how the profile signs in.

### What you need

- **An account that may use Generative AI.** The tenancy is subscribed to a
  region that serves Generative AI, and an administrator has granted you its
  use in a compartment with
  [an IAM policy](https://docs.oracle.com/en-us/iaas/Content/generative-ai/iam-policies.htm).
- **The compartment's OCID.** In the Oracle Cloud Console it is on the
  compartment's page, under Identity & Security. The tenancy's root
  compartment can be taken without pasting anything.
- **A way to sign in.** Either the
  [OCI command line](https://docs.oracle.com/en-us/iaas/Content/API/SDKDocs/cliinstall.htm)
  (the `oci` program), for a sign-in through the browser, or a profile with
  an API key in `~/.oci/config`.

### Steps

```bash
locus login oci
```

1. **Choose the profile.** Up to five profiles of `~/.oci/config` are
   offered, each marked `browser sign-in` or `API key`. A profile that is
   not shown is typed by its name at "Other…". To make one, choose "New
   browser sign-in", name it (`locus-code` is offered) and choose the region
   your account is in.
2. **Sign in, when the profile uses the browser.** The browser opens on the
   Oracle Cloud sign-in. Finish it there. Locus Code waits up to five
   minutes.
3. **Choose the region that serves the models.** `us-chicago-1` comes first.
   Your account's own region is offered as well, and any other region is
   typed at "Other…".
4. **Name the compartment.** Paste its OCID, or choose "The tenancy".
5. **Choose the model** a session starts on. A few are offered, and any
   other id can be typed:
   [the models Oracle serves](https://docs.oracle.com/en-us/iaas/Content/generative-ai/pretrained-models.htm)
   differ by region.

The sign-in with a profile the machine already has, from the command to the
result:

<figure class="locus-term" data-seconds="18.6" data-end="../img/oci-signin-end.avif">
<div class="locus-term__bar" aria-hidden="true"><span></span><span></span><span></span><b>locus login oci</b></div>
<picture>
<source srcset="../img/oci-signin-poster.png" media="(prefers-reduced-motion: reduce)">
<source srcset="../img/oci-signin-animated.avif" type="image/avif">
<img class="locus-term__screen" src="../img/oci-signin-poster.png" width="992" height="652" loading="lazy" alt="A terminal. After locus login oci, a dialog named OCI profile lists the profile locus-code, browser sign-in, us-ashburn-1, and New browser sign-in. The profile locus-code is chosen and checked. A dialog named Models region offers us-chicago-1 first, where most Generative AI models are. The compartment is answered with The tenancy. A dialog named Model offers four models, and openai.gpt-oss-120b is chosen. Then: Connected OCI Generative AI with the profile locus-code. Sessions start on oci:openai.gpt-oss-120b.">
</picture>
<figcaption>A recorded Oracle Cloud sign-in. One dialog is left out: the compartment dialog shows the account's OCID.</figcaption>
</figure>

The same sign-in, a dialog at a time:

<figure class="locus-term">
<div class="locus-term__bar" aria-hidden="true"><span></span><span></span><span></span><b>locus login oci</b></div>
<img class="locus-term__screen" src="../img/oci-profile.png" width="992" height="288" loading="lazy" alt="After locus login oci, a dialog named OCI profile: Which Oracle Cloud profile should the models use? 1. locus-code, browser sign-in, us-ashburn-1. 2. New browser sign-in, sign in to Oracle Cloud now. 3. Other.">
<figcaption>Step 1. Each profile of the machine with how it signs in and its region, then &quot;New browser sign-in&quot;.</figcaption>
</figure>

<figure class="locus-term">
<div class="locus-term__bar" aria-hidden="true"><span></span><span></span><span></span><b>locus login oci</b></div>
<img class="locus-term__screen" src="../img/oci-models-region.png" width="992" height="392" loading="lazy" alt="The answer so far: OCI profile, locus-code. A dialog named Models region: Which region serves the models? 1. us-chicago-1, where most Generative AI models are. 2. us-ashburn-1. 3. us-phoenix-1. 4. eu-frankfurt-1. 5. Other.">
<figcaption>Step 3. The region that serves the models.</figcaption>
</figure>

<figure class="locus-term">
<div class="locus-term__bar" aria-hidden="true"><span></span><span></span><span></span><b>locus login oci</b></div>
<img class="locus-term__screen" src="../img/oci-model.png" width="992" height="444" loading="lazy" alt="The answers so far: OCI profile, locus-code. Models region, us-chicago-1. Compartment, The tenancy. A dialog named Model: Which model should sessions on it start with? Any other id can be typed. 1. openai.gpt-oss-120b. 2. google.gemini-2.5-pro. 3. xai.grok-4.7. 4. meta.llama-4-maverick-17b-128e-instruct-fp8. 5. Other.">
<figcaption>Step 5. The model sessions start on. Any other id can be typed.</figcaption>
</figure>

<figure class="locus-term">
<div class="locus-term__bar" aria-hidden="true"><span></span><span></span><span></span><b>locus login oci</b></div>
<img class="locus-term__screen" src="../img/oci-connected.png" width="992" height="340" loading="lazy" alt="The four answers, OCI profile, Models region, Compartment and Model, then: Connected OCI Generative AI with the profile locus-code. Stored in the credentials file, readable by you only. Sessions start on oci:openai.gpt-oss-120b. Other models: /model inside a session.">
<figcaption>The answers, then where sessions start.</figcaption>
</figure>

"New browser sign-in" makes a profile instead. It asks for a name and for the
region of the account, and then the browser opens:

<figure class="locus-term">
<div class="locus-term__bar" aria-hidden="true"><span></span><span></span><span></span><b>locus login oci</b></div>
<img class="locus-term__screen" src="../img/oci-region.png" width="992" height="418" loading="lazy" alt="After locus login oci, the answers so far: OCI profile, New browser sign-in. Profile, locus-code. A dialog named Region: Which region is your Oracle Cloud account in? 1. us-chicago-1. 2. us-ashburn-1. 3. us-phoenix-1. 4. eu-frankfurt-1. 5. Other.">
<figcaption>The region of the account. The browser opens on the Oracle Cloud sign-in after this answer.</figcaption>
</figure>

It ends with `Connected OCI Generative AI with the profile <name>.` and says
which model sessions start on. Then:

```bash
cd your-project
locus
```

### When the browser session runs out

A profile that signs in through the browser holds a session that ends after
a while. A message sent after that is answered with:

```text
OCI did not accept the sign-in: the session has expired, or the credentials
are wrong. Sign in again with /login oci, then send the message again.
```

`/login oci` inside the session, or `locus login oci` in the shell, opens the
browser again when you choose the same profile. The conversation stays.

### Without the questions

In a container or a pipeline, the environment says the same things. With
these set and nothing stored, `locus` starts on OCI Generative AI:

```bash
export OCI_PROFILE=DEFAULT
export OCI_REGION=us-chicago-1
export OCI_COMPARTMENT_ID=ocid1.compartment.oc1..example
locus
```

The session starts on the default model for OCI Generative AI. To start on
another, name it: `locus --model oci:<model id>`, or `LOCUS_CODE_MODEL` in
the environment.

| Variable | Meaning |
|---|---|
| `OCI_PROFILE` | the profile in `~/.oci/config`; `LOCUS_OCI_PROFILE` is read first |
| `OCI_REGION` | the region that serves the models; `LOCUS_OCI_REGION` is read first |
| `OCI_COMPARTMENT_ID` | the compartment; without it, the profile's tenancy |
| `OCI_AUTH_TYPE` | `security_token` for a profile that signs in through the browser; `api_key` when unset |

The same values can live in a [settings file](settings.md#settings-files),
under [`providers.oci`](models.md#models): `~/.locus/settings.json` for
every project, or `.locus/settings.json` in one. A project's file is read
for them once [the folder is trusted](security.md#trust).

### The API behind a model

OCI Generative AI serves its models on three APIs: the Chat Completions API,
the Responses API and its own chat API. You choose none of them. Locus Code
reads the model's id and uses the API that model answers on, with the same
sign-in for all three.
[The API an OCI model is reached on](models.md#the-api-an-oci-model-is-reached-on)
has the rule.

## A Dedicated AI Cluster

A Dedicated AI Cluster of OCI Generative AI hosts a model for your tenancy,
and the model is reached through an endpoint. The sign-in is the Oracle Cloud
one: the same profile, and the browser where the profile uses it.

### What an endpoint needs

- **An active endpoint** on a cluster. The cluster and its endpoint are made
  in Oracle Cloud: Locus Code creates and changes nothing there.
- **A profile that may use the endpoint.** Where the profile may also list
  endpoints, they are offered by name. Otherwise the endpoint's OCID is
  pasted.

### Steps for an endpoint

```bash
locus login dedicated
```

1. **Choose the profile,** as for
   [Oracle Cloud](#oracle-cloud-oci-generative-ai), and sign in where the
   profile uses the browser.
2. **Choose the region the cluster is in.**
3. **Choose the endpoint** sessions start on. The active endpoints of that
   region are listed, each with the model it serves. The OCID of one that is
   not listed can be pasted: its region is read from the OCID, and its
   compartment from the endpoint.

<figure class="locus-term">
<div class="locus-term__bar" aria-hidden="true"><span></span><span></span><span></span><b>locus login dedicated</b></div>
<img class="locus-term__screen" src="../img/dedicated-profile.png" width="992" height="262" loading="lazy" alt="After locus login dedicated, a dialog named OCI profile: Which Oracle Cloud profile should the models use? 1. New browser sign-in, sign in to Oracle Cloud now. 2. Other.">
<figcaption>Step 1. The sign-in opens on the same profile dialog as Oracle Cloud.</figcaption>
</figure>

It ends with `Connected OCI Dedicated AI Cluster with the profile <name>`
and the number of endpoints it kept. A model is written
`oci-dedicated:<endpoint>`, and `/model` offers every endpoint that was
listed.

The provider's name is `oci-dedicated`: that is the name
`locus login --status` shows and `locus logout` takes. At the sign-in and the
sign-out, `dedicated`, `dac` and `cluster` mean the same.

[Dedicated AI Clusters](models.md#dedicated-ai-clusters) has the model
strings and what differs in a session on an endpoint.

## OpenAI

1. Make an API key at `https://platform.openai.com/api-keys`. The dialog
   shows the address.
2. Run the sign-in and paste the key. It is not shown as you paste it.

    ```bash
    locus login openai
    ```

3. Locus Code tries the key with one request for OpenAI's model list. A key
   OpenAI rejects is asked for again, up to three times, and is never
   stored.

<figure class="locus-term">
<div class="locus-term__bar" aria-hidden="true"><span></span><span></span><span></span><b>The key dialog</b></div>
<img class="locus-term__screen" src="../img/api-key.png" width="992" height="548" loading="lazy" alt="The welcome screen of Locus Code, the answer Sign in, OpenAI, and a dialog named API key: Paste the API key for OpenAI. It is not shown and is stored on this machine only. Keys are made at platform.openai.com/api-keys.">
<figcaption>The dialog names the page where keys are made. What you paste is not shown.</figcaption>
</figure>

```text
Connected OpenAI.
Stored in ~/.locus/credentials.json, readable by you only.
Sessions start on openai:gpt-4.1.
Other models: /model inside a session.
```

A key in the environment works without a sign-in:

```bash
export OPENAI_API_KEY=...
locus --model openai:gpt-4.1
```

## Anthropic

The same three steps, with a key made at
`https://console.anthropic.com/settings/keys`:

```bash
locus login anthropic
```

Sessions start on `anthropic:claude-opus-5-5`. With a key in the environment
instead:

```bash
export ANTHROPIC_API_KEY=...
locus --model anthropic:claude-opus-5-5
```

## OpenRouter and other hosted providers

```bash
locus login openrouter
```

Paste the key. Locus Code then asks which model sessions start on: it offers
a few of the models the provider lists, and any other id can be typed. A
model is written with the provider's name in front, as in
`openrouter:<model id>`.

<figure class="locus-term">
<div class="locus-term__bar" aria-hidden="true"><span></span><span></span><span></span><b>locus login openrouter</b></div>
<img class="locus-term__screen" src="../img/openrouter-connected.png" width="978" height="258" loading="lazy" alt="After locus login openrouter: API key, 73 characters, not shown. Model, openai/gpt-6.3-astra. Connected OpenRouter. Stored in the credentials file, readable by you only. Sessions start on openrouter:openai/gpt-6.3-astra. Other models: /model inside a session.">
<figcaption>The key and the model that was chosen, then where sessions start.</figcaption>
</figure>

Every provider below connects the same way, by its name.

| Name | Provider | Key in the environment |
|---|---|---|
| `openrouter` | OpenRouter | `OPENROUTER_API_KEY` |
| `cerebras` | Cerebras | `CEREBRAS_API_KEY` |
| `deepseek` | DeepSeek | `DEEPSEEK_API_KEY` |
| `fireworks` | Fireworks AI | `FIREWORKS_API_KEY` |
| `gemini` | Google Gemini | `GEMINI_API_KEY` |
| `groq` | Groq | `GROQ_API_KEY` |
| `mistral` | Mistral AI | `MISTRAL_API_KEY` |
| `nvidia` | NVIDIA NIM | `NVIDIA_API_KEY` |
| `perplexity` | Perplexity | `PERPLEXITY_API_KEY` |
| `together` | Together AI | `TOGETHER_API_KEY` |
| `xai` | xAI | `XAI_API_KEY` |

With the variable set, no sign-in is needed. Name the model when you start:
`locus --model groq:<model id>`.

## A model server on this machine

| Name | Server | Address it is expected at |
|---|---|---|
| `ollama` | Ollama | `http://localhost:11434/v1` |
| `lmstudio` | LM Studio | `http://localhost:1234/v1` |
| `vllm` | vLLM | `http://localhost:8000/v1` |
| `llamacpp` | llama.cpp server | `http://localhost:8080/v1` |

1. Start the server, with a model loaded.
2. Connect it by its name:

    ```bash
    locus login ollama
    ```

3. At the key question, choose "No key".
4. Choose the model from the ones the server lists.

<figure class="locus-term">
<div class="locus-term__bar" aria-hidden="true"><span></span><span></span><span></span><b>locus login ollama</b></div>
<img class="locus-term__screen" src="../img/local-no-key.png" width="992" height="288" loading="lazy" alt="After locus login ollama, a dialog named API key: Paste the API key for Ollama. 1. No key, it does not ask for one. 2. Paste or type it. It is not shown.">
<figcaption>Step 3. A server on this machine asks for no key, so &quot;No key&quot; comes first.</figcaption>
</figure>

A server at another address or port is connected as an endpoint, under a
name you give it:

```bash
locus login --url http://localhost:9000/v1 --name local
```

## A gateway or another endpoint

Any address that speaks the OpenAI or the Anthropic API can be connected: a
company gateway, a proxy, a hosted endpoint.

```bash
locus login --url https://gateway.example.com/v1 --name gateway
```

1. **Which API it speaks.** "OpenAI-compatible" fits most gateways and
   servers. `--api openai` or `--api anthropic` answers this in advance.
2. **The key,** or "No key" where the endpoint asks for none.
3. **The model** sessions start on, from the ones the endpoint lists or
   typed.

<figure class="locus-term">
<div class="locus-term__bar" aria-hidden="true"><span></span><span></span><span></span><b>locus login --url ... --name gateway</b></div>
<img class="locus-term__screen" src="../img/endpoint-model.png" width="978" height="364" loading="lazy" alt="After locus login with a URL and the name gateway, the answers so far: API, OpenAI-compatible. API key, 164 characters, not shown. A dialog named Model: Which model should sessions on it start with? Any other id can be typed. Four models the endpoint lists are offered, then Other.">
<figcaption>Step 3. The models the endpoint lists are offered, here those of an endpoint that speaks the OpenAI API.</figcaption>
</figure>

<figure class="locus-term">
<div class="locus-term__bar" aria-hidden="true"><span></span><span></span><span></span><b>locus login --url ... --name gateway</b></div>
<img class="locus-term__screen" src="../img/endpoint-connected.png" width="978" height="280" loading="lazy" alt="The three answers, API, API key and Model, then: Connected gateway. Stored in the credentials file, readable by you only. Sessions start on gateway:gpt-6.3-astra. Other models: /model inside a session.">
<figcaption>The endpoint is connected under the name it was given.</figcaption>
</figure>

Its models are written with the name in front: `gateway:<model>`. Without
`--url`, `locus login custom` asks for the address first, and proposes a
name.

What to know:

- **The key is tried at that address only.** Where the address redirects
  elsewhere, the key is not sent on.
- **An address that is not HTTPS** and not on this machine brings a warning
  before a key is used: it would travel unprotected. Nothing is stored
  unless you go on.
- **A LiteLLM gateway on this machine** has a name of its own:
  `locus login litellm` expects it on port 4000 and asks for its key.
- **A RunPod endpoint** has one too: `locus login runpod` asks for the
  endpoint's address and its key.

## In a script

Nothing is asked when the key comes on standard input:

```bash
printf '%s' "$KEY" | locus login --url https://gateway.example.com/v1 \
    --name gateway --model my-model --key-stdin
```

```text
Connected gateway.
Stored in ~/.locus/credentials.json, readable by you only.
Sessions start on gateway:my-model. Other models: /model inside a session.
```

| Option | Meaning |
|---|---|
| `--key-stdin` | read the key from standard input; the endpoint is taken to speak the OpenAI API unless `--api` says otherwise |
| `--model` | the model sessions start on. Needed with `--key-stdin` for every provider but Anthropic and OpenAI, which have a model to start on |
| `--name` | the name the endpoint is stored under. Needed with `--key-stdin` and `--url` |
| `--no-check` | store the key without trying it, for an endpoint the script cannot reach |

Where one of these is missing, the sign-in stops with exit status 1, says
what it would have asked, and stores nothing.

## Check, switch and sign out

```bash
locus login --status
```

```text
gateway (gateway): signed in, https://gateway.example.com/v1, key ending 9c1d
Anthropic (anthropic): signed in, key ending 4f2a
OpenRouter (openrouter): from the environment, OPENROUTER_API_KEY is set
```

| To | Do |
|---|---|
| See what is connected, and how | `locus login --status` |
| Move a session to another model | `/model` inside the session |
| Add a sign-in without leaving a session | `/login` |
| Remove a stored sign-in | `locus logout <name>`, or `/logout` |

What decides between several:

- **A new session starts on the provider signed in to last,** unless a model
  is named. [Models](models.md#models) has the full order.
- **A key in the environment is used in place of the stored one** for the
  same provider: it was set for this shell.
- **Unless the provider refuses it.** A sign-in tries the key in the
  environment once. When the provider does not accept it, the stored key is
  used, and the sign-in says so.
- **Signing out removes the stored sign-in only.** A key that is still set
  in the environment goes on being used, and `locus logout` says so.

Where a stored key is kept, and what never sees it, is under
[Sign in](models.md#sign-in).

## When it does not work

| What you see | What it means | What to do |
|---|---|---|
| `did not accept that key. Try again.` | the provider rejected the key | check that the key is whole, not revoked, and made for this provider |
| `The key could not be tried: ... could not be reached` | the network, a proxy or a server that is not started | fix that and sign in again, or store the key as it is |
| `The key could not be tried: the endpoint answered 404 to a request for its model list` | the address is not the API's root, or the endpoint lists no models | check the address (most end in `/v1`), or store the key and name the model |
| `OCI needs the OCI command line ... Neither was found.` | there is neither the `oci` program nor a profile in `~/.oci/config` | install the OCI command line, or add a profile with an API key |
| `The Oracle Cloud sign-in did not finish` | the browser sign-in was not completed within five minutes | run `locus login oci` again and finish in the browser |
| `There is no profile named ... in ...` | the name typed at the profile question is not in the configuration file | choose a profile from the list, or make one with "New browser sign-in" |
| `A compartment is named by its OCID, which starts with ocid1.` | a name was pasted in place of the OCID, and the sign-in ended | copy the OCID from the compartment's page and run the sign-in again |
| `No active endpoint was found in <region> with this sign-in.` | the cluster is in another region, its endpoint is not active, or the profile may not list endpoints | choose the cluster's region, or paste the endpoint's OCID |
| `An endpoint is named by its OCID, which starts with ocid1.generativeaiendpoint.` | something else was pasted at the endpoint question | copy the OCID from the endpoint's page in Oracle Cloud |
| `The provider did not accept the API key in ...` | the key in that environment variable is wrong | sign in with `/login`, and the key given there is used; or correct the variable |
| `signing in asks questions and needs a terminal` | `locus login` ran in a script | pass the key with `--key-stdin` |
| `nothing was stored, because this could not be asked without a terminal` | a sign-in in a script lacks an answer; the message quotes the question | give it with `--model` or `--name`. When the question is whether to store a key that could not be tried, add `--no-check`. An `http://` address that is not on this machine cannot be stored from a script |

On Oracle Cloud, a sign-in can work and the first message still be refused.
The usual causes are a model that the chosen region does not serve, and a
policy that does not cover the compartment.

[Troubleshooting](troubleshooting.md) has the rest.
