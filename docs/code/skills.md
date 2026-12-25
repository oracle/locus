---
description: "Add skills to Locus Code: a folder with a SKILL.md that the agent loads when a task matches. Where skills live, the file format, /skills and /learn."
---

# Skills

A skill is a set of instructions for one kind of task: how this team writes
release notes, how a migration is checked, how a service is deployed. It is a
folder with a `SKILL.md` file in it.

The agent sees the name and the description of every skill. It loads the
full instructions only when a task matches, so a skill costs a line of
context until it is used.

## Add a skill

Make a folder named after the skill in `.locus/skills/` of the project, and
write a `SKILL.md` in it:

```bash
mkdir -p .locus/skills/release-notes
```

```markdown
---
name: release-notes
description: >
  Write the release notes for a version from the merged pull requests.
  Use when asked for release notes or a changelog entry.
---

# Release notes

1. List the pull requests merged since the last tag:
   `git log --merges --oneline <last tag>..HEAD`.
2. Group them under Added, Changed and Fixed. One line each, in the past tense.
3. Check that every pull request number in the notes exists.
```

The skill is offered from the next message on, and the session says so:
`Skills added release-notes`. No restart is needed.

- `/skills` lists the skills of the session and where each one comes from.
- `/release-notes 2.4.0` runs the skill yourself, with what follows the name
  as the request.
- Asked for release notes in plain words, the agent loads the skill itself.

## Where skills live

| Folder | Applies to |
|---|---|
| `.locus/skills/<name>/SKILL.md` | the project; check it in to share it with the team |
| `.agents/skills/<name>/SKILL.md` | the project, in the folder other coding tools read too |
| `~/.locus/skills/<name>/SKILL.md` | you, in every project |
| built in | the `locus` skill, the guide to the Locus SDK that the installed `locus-sdk` ships |

When two skills share a name, the closer one is used:

1. `.locus/skills` of the project
2. `.agents/skills` of the project
3. `~/.locus/skills`
4. the built-in skill

- The project is the folder `locus` is started in. Its `.locus/` and
  `.agents/` folders are read from that folder only, not from the folders
  above it. In a repository, start `locus` at the top, where `.locus/` is.
  Instruction files are the exception: they are
  [read from the top of the repository down](memory.md#where-they-are-read-from).
- A project's skills load whether or not the folder is trusted. A skill is
  instructions for the agent, and what the agent then does still goes through
  the [permission modes and rules](permissions.md).
- A project's skill replaces a built-in skill or one of yours of the same
  name only in a [trusted folder](security.md#trust). Before that the one
  you know stays, the project's is left out, and the session says so with
  what else is held back. `/trust` puts it in force.

## The SKILL.md file

The file starts with a front matter block, and the instructions follow in
Markdown.

| Field | Required | Meaning |
|---|---|---|
| `name` | yes | the skill's name: lower-case words joined by hyphens, as in `release-notes` |
| `description` | yes | what the skill does and when to use it; it is all the agent reads before it decides to load the skill |
| `allowed-tools` | no | the tools the skill expects to use, separated by spaces or as a list; shown to the agent with the instructions |
| `license` | no | the license the skill is shared under |
| `compatibility` | no | what the skill needs, in words; shown to the agent with the instructions |
| `metadata` | no | anything else you want to record, such as an author |

A good description names the task and the moment: "Write the release notes
for a version. Use when asked for release notes or a changelog entry." A
description that only names a subject is loaded too rarely or too often.

Keep the instructions to the procedure: the steps in order, the commands,
the checks that show it worked, and the mistakes worth knowing about.

## Files that come with a skill

A skill can bring files: a script the procedure runs, a reference that is
too long for the instructions, a template.

```text
.locus/skills/release-notes/
├── SKILL.md
├── references/
│   └── layout.md
└── scripts/
    └── merged-prs.sh
```

- The files in `scripts/`, `references/` and `assets/` are listed for the
  agent under "Resource files" when it loads the skill, the first twenty of
  them.
- The agent reads, lists and searches a skill's files with the `skill_file`
  tool. That works wherever the skill is installed, including `~/.locus`,
  which the file tools do not reach.
- `skill_file` only reads, and only inside the skill's own folder.
- Name a file in the instructions by its path from the skill's folder:
  `references/layout.md`.

## How a skill is used

| Who | How |
|---|---|
| The agent | It reads the catalog of names and descriptions, and loads a skill with the `skills` tool when the task matches |
| You | `/<skill-name> [request]` sends the agent to load that skill first and apply it to the request |
| You | `/skills` lists every skill, its source, and any skill folder that did not load, with the reason |

`/skills` in a project with two skills of its own, one of yours and a folder
with a mistake in it:

```text
Skills: 4, 1 folder did not load
changelog (project, .agents/skills): Add an entry to CHANGELOG.md in the house style.
locus (built-in): Build, govern, test and run AI agents with Locus (`locus-sdk`), Oracle's Python agent SDK.
release-notes (project, .locus/skills): Write the release notes for a version from the merged pull requests.
standup (user, ~/.locus/skills): Summarize yesterday's commits and today's open tasks as a short standup note.
Did not load: .locus/skills/broken/SKILL.md: SKILL.md missing required field: description.
/<name> [request] runs a skill. To add one: a folder with a SKILL.md in .locus/skills/<name>/, or /learn.
```

- Each line is a skill: its name, where it comes from, and the first
  sentence of its description.
- A skill is also in the `/` menu under its own name, with `[request]` as
  its hint.
- A command of the same name wins over a skill, whether it is built in,
  such as `/review` and `/status`, or one of yours: with
  `.locus/commands/deploy.md` and a skill named `deploy`, `/deploy` runs the
  command. The skill is still there for the agent to load, and `/skills`
  says so on its line.

`/status` shows the skills of the session in its Skills row.

## Write a skill from a conversation

`/learn [subject]` turns what a conversation worked out into a skill: the
procedure that worked, in order, with its commands, its checks and the dead
ends worth knowing about.

- It writes `.locus/skills/<name>/SKILL.md` in the project. Ask for a skill
  for all your projects and it writes to `~/.locus/skills/` instead.
- When a skill already covers the subject, it improves that one.
- It leaves out what belonged to that day's task only, and puts no
  credential and no personal data in the file.
- The file is written like any other change: it is shown to you first,
  unless the mode lets edits through.

## The built-in skill

Every session has the `locus` skill: the guide to the Locus SDK, with its
reference files and the installed SDK's own source. It is in force for a turn
that names Locus and in a project built on the SDK.

[Building agents on the SDK](building-agents.md) shows what it is used for.
`/locus [request]` runs it yourself, like any other skill. A skill of your
own named `locus` replaces it. A project's does so once
[the folder is trusted](#where-skills-live).

## Share skills

- **With the team:** check in `.locus/skills/`, or `.agents/skills/` where
  the team also uses other coding tools that read that folder.
- **Across your own projects:** keep the folder under `~/.locus/skills/`.
- **With everybody:** a skill is a folder of plain files. Copy it, or keep
  it in a repository of its own and clone it into one of the folders above.

## When a skill is not used

| What you see | What to check |
|---|---|
| The skill is not in `/skills` | the folder is directly under one of the skills folders, and the file is named `SKILL.md` |
| `/skills` says it did not load | the front matter has both `name` and `description`, between two `---` lines at the top of the file. The same line is shown when the session starts |
| It says a field is missing, and the field is there | the front matter is not valid YAML, most often because the description has a colon followed by a space in it. Put the description in quotes, or write it as `description: >` with the text on the lines below, as in the example |
| A project's skill named like a built-in one or one of yours is not the one used | the folder is not trusted, so the one you know stays: the session says so when it starts. `/trust` |
| The agent does not load it for a task | the description says when to use it, in the words a request would use; run it by name meanwhile |
| The agent loads it too often | the description is too wide: name the one task it is for |
| A change to the file has no effect | a changed skill is read again at the next message; a turn that is running keeps the old one |
