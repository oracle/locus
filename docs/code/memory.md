---
description: "How Locus Code remembers a project: AGENTS.md and LOCUS.md instruction files you write, and the notes the agent keeps from one session to the next."
---

# Instructions and memory

Every session starts with an empty conversation. Two things carry what
matters from one session to the next:

| | Instruction files | Notes between sessions |
|---|---|---|
| Who writes them | you and your team | the agent, and you when you ask |
| What they hold | how to build and test, the conventions, what not to touch | what it learned: a correction, a preference, where things live |
| Where they are | `AGENTS.md` and `LOCUS.md` in the project | `~/.locus/memory/` |
| When they are read | in full, at the start of every session | the list at the start; one note in full when a task touches it |

## Instruction files

`AGENTS.md` is the file many coding tools read for a project's instructions,
so a repository that has one works unchanged. `LOCUS.md` is read too, for
instructions meant for Locus Code alone.

```markdown
# Working in this repository

- Run the tests with `make test`; one test with `pytest tests/test_x.py::name`.
- Format with `ruff format` before a commit.
- `src/generated/` is written by `make codegen`. Do not edit it by hand.
- Commit messages are one line in the imperative, no ticket numbers.
```

### Where they are read from

The files are collected in this order, and the closest one is read last, so
it has the last word:

1. `~/.locus/AGENTS.md` and `~/.locus/LOCUS.md`: yours, for every project
2. `AGENTS.md` and `LOCUS.md` at the top of the repository
3. the same two names in each folder from there down to the folder the
   session works in

In a folder that is not in a git repository, the files of that folder are
read. `/status` lists the instruction files of the session.

A project's instruction file has to be a file of the project. One that is a
link leading out of the project is not read. Your own file in `~/.locus` may
be a link to wherever you keep it. No instruction file is read from where
the sign-ins are stored.

The files are read when a session starts, and again when the model is
changed or the folder is trusted. After you edit one, start a new session to
be sure; `locus --continue` keeps the conversation.

### Write one

`/init` reads the codebase and writes an `AGENTS.md`: how to build, lint and
test it, how it is put together, and the conventions that differ from the
usual ones. With an `AGENTS.md` already there, it improves the file in place.

What makes an instruction file work:

- **Keep it short.** The whole file is sent with every request. A file over
  40,000 characters is cut there, with a note.
- **Say what cannot be seen from the code:** the command for one test, the
  folder that is generated, the review rule.
- **Be specific.** "Format with `ruff format`" is followed. "Keep the code
  clean" is not something to follow.
- **Put a procedure in a [skill](skills.md).** A skill is loaded when its
  task comes up, so it does not cost context the rest of the time.

## Notes between sessions

The agent keeps notes from one session to the next: how you like to work,
where things live, the steps that worked last time. A session starts with
the list of its notes and reads one in full when the task touches it.

- The agent saves a note with `remember` when you ask it to, when you correct
  it, and when it worked out something a later session would have to work out
  again. `/remember <what to keep>` asks for one.
- `/memory` shows the notes and the folders they are in. A note is a Markdown
  file you can read, edit and delete.
- Notes about a project are kept per project, in `~/.locus/memory/<project>/`.
  Notes about you are in `~/.locus/memory/user/` and come along to every
  project.
- A note about you is read by every later session, in every project. Before
  the agent keeps one with `remember` you are asked, and shown the note, in
  every mode but bypass, unless a rule of yours allows it. A note about the
  project is kept without a question.
- A note saved now is in the list from the next session on.
- A note that reads like a credential is refused. `"memory": false` turns
  memory off.

### The look behind the conversation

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

## When something is not remembered

| What you see | What to check |
|---|---|
| An instruction is not followed | `/status` lists the file; the instruction is specific; the file is not over the size where it is cut |
| An instruction added a moment ago is not followed | the session was started before the file was saved; start a new one |
| A file in a subfolder is not read | the session was started above that folder: files are read from the top of the repository down to the folder the session works in |
| A project's file that is a link is not read | the link leads out of the project; keep the file itself in the project |
| You do not know what was saved | `/memory` shows every note and where it is |
| A note is wrong | edit or delete the file, or ask the agent to forget it |
| A note saved a moment ago is not in the list | the list is the one the session started with; the note is there from the next session on |
