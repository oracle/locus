---
description: "Commands of your own in Locus Code: a Markdown file becomes a slash command for a project or for every project, with arguments and a description."
---

# Commands of your own

A command is a prompt with a name. Write the prompt in a Markdown file, and
the file's name is the command:

```markdown
---
description: Write a changelog entry for the staged changes
argument-hint: [version]
---
Read the staged diff with `git diff --staged` and write a changelog entry
for version $ARGUMENTS. Follow the style of the entries already in
CHANGELOG.md. Do not change any other file.
```

Saved as `.locus/commands/changelog.md`, it runs as `/changelog 2.4.0`.

## Where a command lives

| Folder | Applies to |
|---|---|
| `.locus/commands/<name>.md` | the project |
| `~/.locus/commands/<name>.md` | you, in every project |

## The file

- `$ARGUMENTS` is replaced by what was typed after the command's name.
  Without `$ARGUMENTS` in the file, what was typed is added at the end.
- The front matter is optional. `description` is the line shown in the list;
  without it the first line of the prompt is shown. `argument-hint` is shown
  after the name.
- The name is the file name without `.md`: letters, digits, `-` and `_`,
  starting with a letter or a digit.
- A project's command wins over yours of the same name, and either replaces
  a built-in command that is a prompt: `/init`, `/review`, `/swarm`,
  `/remember`, `/learn` and `/autofix-pr`.
- A project's command takes a name that is already in use only in a
  [trusted folder](security.md#trust). Before that the built-in command or
  your own stays the one the name runs, the project's is left out, and the
  session says so with what else is held back. `/trust` puts it in force.
- No file replaces a command the engine answers itself, such as `/export`.
- A file named after a command the interface answers itself, such as
  `/status`, is not run in the interface. In a run with `-p` or a scheduled
  prompt, where the interface is not there, the file is what runs.

## When a command does not show up

| Check | Why |
|---|---|
| The file's name | a name with a space, a dot or another character, or one that starts with `-` or `_`, is left out without a message |
| The file's content | a file with no prompt under the front matter is left out |
| A built-in command of the same name | a file named after a built-in command that is not a prompt, such as `status.md` or `export.md`, is not run in the interface |
| The folder | `.locus/commands/` in the folder the session was started in, or `~/.locus/commands/` |
| Trust | before the folder is trusted, a project's command named like a built-in one or one of yours is left out; `/trust` |

## A command or a skill

| | A command | A [skill](skills.md) |
|---|---|---|
| What it is | one prompt in one file | a folder: instructions, and the files they need |
| Who runs it | you, by typing its name | the agent, when a task matches; or you, by name |
| Use it for | a request you type often | a procedure the agent should follow whenever the task comes up |
