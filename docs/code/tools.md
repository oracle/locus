---
description: "What the Locus Code agent can reach: code intelligence, a second opinion, tools on demand, the web, a browser, memory, media, and programs that call tools."
---

# What the agent can reach

This page covers what the agent has beyond files and the shell: code
intelligence, a second opinion, tools on demand, the web, a browser, memory,
media, and programs that call its tools.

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
first, except in automatic and bypass mode, because a server runs on the
project.

A server is a program run on the project, not one the project brings, so it
is looked for on the `PATH` outside the project. One installed only inside
the project, in a virtual environment or `node_modules`, is used when the
settings spell out its full path.

The tool reads only files inside the project, and never where the sign-ins
are stored.

```json
{"lsp": {"python": {"command": ["pylsp"]}}}
```

names the server for a language, by its name or its full path, and
`"lsp": false` turns the tool off.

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
- The pages you are reading are in it too, so the agent answers a question
  about Locus Code itself from them: ask it how a setting or a command works.
- Without a network, or with `LOCUS_CODE_OFFLINE=1`, `locus_docs` answers
  from the guide.

```json
{"docs": {"online": false}}
```

`"docs": {"url": "https://docs.example.com/"}` names a mirror of the site.

## Web search

`web_search` is offered when the session has a model that searches: OpenAI
has search models, a Claude session searches with its own model, and a
session on OCI Generative AI searches with the model the settings name. The
tool returns a short answer and the pages it came from, and asks first like
any other use of the network.

- A question about Locus is answered from the Locus documentation, not the
  wider web.
- `"webSearch": {"model": "openai:gpt-5-search-api"}` names the model that
  searches, at any provider you are signed in to; `"webSearch": false` turns
  the tool off.
- A session on OCI Generative AI, or on a
  [Dedicated AI Cluster](models.md#dedicated-ai-clusters), searches only with
  a model named this way.
- A model of OCI Generative AI named there is asked on the service's
  Responses endpoint, so it has to be one that has the search tool there.

## Browser

`web_fetch` reads a public page. For a page behind a sign-in, an internal
site or a page drawn by scripts, the agent drives a browser.

The tools are offered when Playwright is in the Python the engine runs on.
`locus doctor` names that Python on its `python` line: it is `<python>` in
the table. A session started after Playwright was added has the tools.

| Installed with | Add Playwright |
|---|---|
| pipx | `pipx inject locus-code playwright` |
| npm | `uv pip install --python <python> playwright` where uv set the engine up, `<python> -m pip install playwright` otherwise. Each version of Locus Code sets up an engine of its own, so add it again after an upgrade |
| A source checkout | `.venv/bin/pip install playwright` |
| The one command | not available: the download brings a Python of its own, with no package installer. Install with pipx or npm to use the browser tools |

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
  nothing. `<python> -m playwright install chromium` puts it on the machine,
  and `{"headless": false}` shows its window.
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

`/memory` shows the notes, and `/remember <what to keep>` asks for one.
[Instructions and memory](memory.md#notes-between-sessions) covers where the
notes are kept, the look behind the conversation and the settings.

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
picture file and is sent that region at its full size. Your `Read` rules
hold for that file.

- The file has to be inside the project, and is never read from where the
  sign-ins are stored.
- It has to be a PNG, JPEG, GIF or WebP by its content as well as its name.
- The tool is offered where ImageMagick is installed outside the project.
  On macOS it is offered without ImageMagick too.

A model that does not see pictures is not sent one, and Locus Code says so.
Switching to such a model takes the pictures sent earlier out of the
conversation, because a request that carries one would be refused.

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

Say what you want in plain words, and the agent passes it on:

| Kind | What you can ask for |
|---|---|
| A picture | a size (`1024x1024`), a shape (`16:9`, square, landscape, portrait), and up to four pictures of the project to edit or to draw on |
| Speech | a voice of the provider, and the format, by the ending of the file's name |
| A video | its length in seconds, and its size |

| Setting | Effect |
|---|---|
| `"media": false` | none of the three tools is offered |
| `"media": {"image": "openai:gpt-image-1.5"}` | who makes a kind: the name a provider is signed in under, then the model. The name alone takes the provider's usual model |

## Programs that call tools

Some work is many small steps: read forty files and count something in each,
check every route against a table. Done one call at a time, every result
passes through the model. With `run_code` the agent writes a short Python
program that calls its tools and returns only what matters.

- Every call the program makes is a tool call like any other. It is shown
  under the program, checked against your permission rules and hooks, asked
  for when it would be asked for, and written to the audit log.
- The program itself runs in a sandbox: no network, no files, no other
  programs. It can compute and call the tools, nothing else. The sandbox is
  the system one on macOS and bubblewrap (`bwrap`) on Linux.
- The sandbox is tried before it is relied on. On a machine where there is
  none, or where it does not hold, `run_code` is not offered.
- A program calls what a subagent can call. It cannot start a subagent, ask
  you a question or run another program.

| Setting | Effect |
|---|---|
| `"programs": false` | `run_code` is not offered |
| `"programs": {"timeout": 900}` | the seconds a program may run: 600 unless set, 3600 at most |
| `"programs": {"unconfined": true}` | offer `run_code` on a machine with no sandbox. Each program is then asked for, every time, with its code shown |
