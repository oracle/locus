---
description: "What leaves the machine with Locus Code: no usage reporting, no update check. Every request a session makes, where it goes and when."
---

# What leaves the machine

Locus Code reports nothing about its use: there is no usage reporting, no
crash report and no check for a newer release. Traces of a session are sent
only to a collector you name yourself, and to nobody until you do. A running
session reaches the network for the following, and for nothing else.

## Every request a session makes

| What | Goes to | When |
|---|---|---|
| The conversation, with what the tools returned | the model provider the session is signed in to, and the provider of a model you name for a feature or a subagent | every model call |
| The same, when the session's model does not answer | the provider of the next model under [`fallback`](models.md#when-the-model-does-not-answer) in your settings; a project you have not trusted cannot name one | a model call the session's own provider failed |
| What the file tools and commands are asked to do, and the files they write, in a [workspace somewhere else](remote.md) | the host or the OpenShell gateway your `--workspace` names | when the agent uses a tool there |
| [Traces of the session](telemetry.md): names, timings and token counts, and prompts and tool results only with `"content": true` | the collector your `telemetry` setting names; a project you have not trusted cannot name one | after each turn, while the setting names a collector |
| A key you enter, to check it | the provider it is for, or the address you gave for an endpoint of your own | once, when you sign in with a key |
| A call and what you typed, for [the check on automatic mode](auto-mode.md) | the same provider | in `auto` mode |
| Your last four messages, the agent's answers to them and the names of its tool calls, for [the suggested next message](suggestions.md) | the same provider: a small model of it, or the model you chose with `/suggest` | after each of your turns, once Locus Code has said that it will; `/suggest off` or `"promptSuggestions": false` turns it off |
| A web search, a fetched page or a page the browser opens | the provider's search, or the page's host | when the agent uses `web_search`, `web_fetch` or the browser |
| A request for the documentation index and its pages | `locusagents.ai`, or the mirror the `docs` setting names | at most once a day; a query is searched on the machine and not sent |
| What a tool of an MCP server is called with | the servers you configured | when the agent calls one |
| A sign-in to an MCP server | that server and the authorization server it names: from Locus Code, and the sign-in page in your browser | when you add such a server, at `/mcp login`, and when a stored sign-in is renewed |
| The name of the package an MCP server is started from with `npx`, `bunx`, `pnpx`, `uvx` or `pipx` | the OSV database, `api.osv.dev` | when the session connects that server; `LOCUS_MCP_SKIP_OSV=1` turns it off |
| A description of a picture, speech or a video | a media model of a provider you are signed in to | when the agent uses a media tool |
| The Oracle Cloud sign-in | Oracle Cloud, through the `oci` program | when a browser sign-in is made or renewed |

## What else to know

- A command the agent runs reaches what that command reaches. With
  [the sandbox](sandbox.md) on, that is the
  hosts you list.
- A model provider key that Locus Code holds, from a stored sign-in or from
  its environment, is replaced where its exact text turns up in what a tool
  returns, before the model or the transcript sees it. So is a sign-in to an
  MCP server that Locus Code keeps. Other secrets, and a key in another form
  such as base64, are not recognised.
- An install made with npm downloads the engine's Python packages the first
  time `locus` runs. [Install](install.md) says what each way of installing
  downloads.
- `LOCUS_CODE_OFFLINE=1` keeps the documentation lookup on the machine.
- The first run says so before anything is sent: nothing goes anywhere
  until you choose a provider.
