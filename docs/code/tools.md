---
description: "What the Locus Code agent can reach: code intelligence, a second opinion, tools on demand, its knowledge of Locus, the web, a browser, memory and media."
---

# What the agent can reach

Code intelligence, a second opinion, tools on demand, the web, a browser,
memory and media.

## Code intelligence

With a language server on the machine, the agent has the `lsp` tool:
definition, references, hover, the symbols of a file or of the project, and
the type checker's diagnostics for a file.

| Language | Servers looked for, in order |
|---|---|
| Python | `pyright-langserver`, `basedpyright-langserver`, `pylsp`, `jedi-language-server` |
| TypeScript, JavaScript | `typescript-language-server`, `vtsls` |
| Go | `gopls` |
| Rust | `rust-analyzer` |
| C, C++ | `clangd` |

A server is started on first use and kept for the session. Starting one asks
first, in every mode but auto, because a server runs on the project.

```json
{"lsp": {"python": {"command": ["pylsp"]}}}
```

names the server for a language, and `"lsp": false` turns the tool off.

## A second opinion

`"advisor": {"model": "provider:model"}` in the settings gives the agent an
`advisor` tool: it puts a question to that model, which reads the
conversation so far and answers. It suits a hard decision on a session that
runs on a smaller model.

## Tools on demand

MCP servers can bring many tools. Above 12 of them the agent is given their
names and loads one when it needs it, which keeps the prompt short.
`"toolSearch": true` always does this, `false` never, and
`{"above": 30}` moves the threshold.

A tool result too long to keep in the conversation is stored whole: the agent
gets its beginning and reads the rest with `fetch_tool_result`.

A result the agent no longer needs can be taken out of the conversation with
`drop_tool_result`: a long file it has finished with, a log it has read. A
short note stands in its place, the saved conversation keeps the result, and
`fetch_tool_result` reads it back.

## Knowledge of Locus

The agent does not answer questions about Locus from memory. It reads three
sources, all read-only.

| Source | What it is | How the agent reaches it |
|---|---|---|
| The guide | the `locus` skill the installed `locus-sdk` ships, with its reference files | the `skills` and `skill_file` tools; works with no network |
| The source | the installed SDK's own code, the final word on a signature | `skill_file`, under `source/` of the `locus` skill |
| The documentation | <https://locusagents.ai/>: guides, how-tos, notebooks and the API reference | the `locus_docs` tool searches it and reads a page |

- The guide is in force without the model asking for it in a turn that names
  Locus, and in every turn of a project that depends on `locus-sdk`.
- A project's or a person's own skill named `locus` replaces the built-in one.
- The documentation index is downloaded once a day and searched on the
  machine: a query is not sent anywhere.
- Without a network, or with `LOCUS_CODE_OFFLINE=1`, `locus_docs` answers
  from the guide.

```json
{"docs": {"online": false}}
```

`"docs": {"url": "https://docs.example.com/"}` names a mirror of the site.

## Web search

`web_search` is offered when the session's provider can search: OCI
Generative AI runs the search itself for its OpenAI models, OpenAI has
search models, and a Claude session searches with its own model. The tool
returns a short answer and the pages it came from, and asks first like any
other use of the network.

- A question about Locus is answered from the Locus documentation, not the
  wider web.
- `"webSearch": {"model": "oci:openai.gpt-4.1"}` names the model that
  searches; `"webSearch": false` turns the tool off.

## Browser

`web_fetch` reads a public page. For a page behind a sign-in, an internal
site or a page drawn by scripts, the agent drives a browser. The tools need
Playwright:

```bash
pip install "locus-code[browser]"
```

| Tool | What it does |
|---|---|
| `browser_open` | open a page and return its text |
| `browser_read` | read on in a long page, or read one part of it |
| `browser_links` | list where the page leads |
| `browser_screenshot` | show the page to a model that sees pictures |
| `browser_tabs` | list the open tabs |
| `browser_click`, `browser_type` | act on the page |

Which browser is the `browser` setting's to say:

- `"browser": {"connect": "http://127.0.0.1:9222"}` attaches to a Chrome that
  is already running with its debugging port open
  (`--remote-debugging-port=9222`). The agent works in a tab of its own
  there, signed in to whatever you are signed in to.
- Without `connect` the session starts a Chromium of its own, signed in to
  nothing. `playwright install chromium` puts it on the machine, and
  `{"headless": false}` shows its window.
- `{"allowedDomains": ["example.com"]}` keeps the pages to those hosts, and
  `"browser": false` turns the tools off.

Opening a page asks first, like any use of the network, and plan mode allows
it. Clicking and typing wait for the plan in plan mode. In your own browser
they act as you, so they ask in every mode, auto included, until you allow
them for the session or with a permission rule.

What a page says is sent to the model the session runs on, like a file the
agent reads.

## Memory

The agent keeps notes from one session to the next: how you like to work,
where things live, the steps that worked last time. A session starts with the
list of its notes and reads one in full when the task touches it.

- The agent saves a note with `remember` when you ask it to, when you correct
  it, and when it worked out something a later session would have to work out
  again. `/remember <what to keep>` asks for one.
- `/memory` shows the notes and the folders they are in. A note is a Markdown
  file you can read, edit and delete.
- Notes about a project are kept per project. Notes about you come along to
  every project.
- A note that reads like a credential is refused. `"memory": false` turns
  memory off.

The agent is busy with the task, so a second look runs behind it. Every few
turns, and before `/compact`, a separate model call reads what was said since
the last look and saves what a later session would want: a correction, a
preference, a decision and its reason. It says what it kept.

| Command or setting | Effect |
|---|---|
| `/memory save` | look through the conversation now |
| `/memory tidy` | the agent goes through the notes: merges, corrects and deletes |
| `"memory": {"extract": false}` | no look behind the conversation; the agent still saves notes itself |
| `"memory": {"every": 6}` | the number of turns between two looks |
| `"memory": {"model": "<model>"}` | the model that looks; the session's model unless set |

The look costs one model call each time, counted in the session's cost.

## Pictures

A model that can see is shown a picture in three ways:

- Ctrl+V puts the picture on the clipboard into the prompt as `[Image #1]`.
- A picture file dragged into the terminal, or mentioned as `@shot.png`,
  is attached as a picture.
- The agent's `read` tool hands the model a picture file it opens.

PNG, JPEG, GIF and WebP pictures are taken, up to 5 MB each and ten in a
message. `/model` marks the models that see pictures with `vision`.

A model is shown a picture scaled to fit, and small print is lost on the
way. With `zoom_image` the agent looks closer: it names a region of a
picture file and is sent that region at its full size. The tool is offered
where ImageMagick is installed, and on macOS without it.

A model without it is not sent a picture, and Locus Code says so. Switching
to such a model takes the pictures sent earlier out of the conversation,
because a request that carries one would be refused.

## Pictures, speech and video made for you

`generate_image`, `generate_speech` and `generate_video` send a description
to a provider you are signed in to and save the result in the project, under
`generated/` unless you name a path. An existing file is never overwritten.

- A language model does not make these itself: a media model of the
  provider does, and the provider bills your account for each call.
- A kind that no signed-in provider can make has no tool.
- With no setting for a kind, the providers are asked in a fixed order: OCI
  Generative AI, OpenAI, Google Gemini, OpenRouter. When one cannot serve
  the request (the sign-in, the credit, the model or the region), the next
  one signed in is asked, and the answer says who refused and why.
- The next provider is not asked when the first one turned the request down
  for what it asks for, failed on its side, or had already accepted a job.
- Each call is asked for in the `default` and `accept-edits` modes, refused
  in plan mode, and runs in `auto`.
- What was made is listed by `/artifacts`.

| Setting | Effect |
|---|---|
| `"media": false` | none of the three tools is offered |
| `"media": {"image": "openai:gpt-image-1.5"}` | who makes a kind: the name a provider is signed in under, then the model. The name alone takes the provider's usual model |
