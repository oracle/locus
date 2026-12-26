---
description: "Every key of the Locus Code terminal interface: sending and stopping, editing the prompt, answering an approval or a question, scrolling and pasting."
---

# Keyboard shortcuts

Every key of the interface, in four tables: the prompt, editing, a list, and
a dialog. `/help` in a session lists the main ones.

## At the prompt

| Key | Action |
|---|---|
| Enter | send; while a turn runs the message waits, and the agent reads it at its next step |
| Shift+Enter | new line, for a multi-line message; also Alt+Enter, Ctrl+J, or a backslash followed by Enter. A Windows console hands Shift+Enter over as Enter: use one of the others |
| Esc | interrupt the running turn, or close a menu |
| Shift+Tab | cycle the permission modes |
| Tab or →, on an empty prompt | put the [suggestion or the example](suggestions.md) shown in grey into the prompt, to edit or send |
| Up, Down | move within a message of several lines, then walk the [prompt history](interface.md#prompt-history-and-pastes) |
| Up, on an empty prompt | take the last waiting message back, when one waits |
| Ctrl+O | show tool output, diffs and thinking in full |
| Down, at the end of the prompt, while subagents work | move onto their rows under the prompt; Up and Down choose one, Enter shows its calls and what they changed, Esc goes back |
| Ctrl+L | clear the screen and draw it again |
| Ctrl+C | clear the input; twice on an empty input quits |
| Ctrl+D | quit, when the input is empty |
| Ctrl+Z | suspend; `fg` in the shell brings the session back. Windows has no suspend: the key says so and the session stays |
| Ctrl+V | paste a picture from the clipboard; Alt+V where the terminal keeps Ctrl+V. A picture file dragged into the terminal is attached too |
| PgUp, PgDn | scroll a long change in an approval dialog, or the calls of an opened subagent, a page at a time; also Shift+Up and Shift+Down |
| `@` | [mention a file or a folder](interface.md#mentions) |
| `!` | [run a shell command yourself](interface.md#your-own-commands) |
| `/` | commands |

## Keys in a list

`/` opens the list of commands and `@` the list of files. Typing narrows
either.

| Key | Action |
|---|---|
| Up, Down | move |
| Tab | complete the name |
| Enter | run the command, or take the file |
| Esc | close the list |

## Editing keys

The same keys edit the prompt, the text field of a dialog and a free answer
to a question.

| Key | Action |
|---|---|
| Left, Right | one character |
| Ctrl+Left, Ctrl+Right; Alt+B, Alt+F | one word |
| Home, End; Ctrl+A, Ctrl+E | the start and the end of the line |
| Backspace, Delete; Ctrl+H, Ctrl+D | delete one character |
| Ctrl+W; Alt+Backspace | delete the word before the cursor |
| Alt+D; Alt+Delete | delete the word after the cursor |
| Ctrl+K, Ctrl+U | delete to the end, and to the start, of the line |
| Ctrl+Y | put back what a word or line deletion last removed |

## Keys in a dialog

| Dialog | Key | Action |
|---|---|---|
| Approval | Up, Down, then Enter | choose an answer |
| Approval | a digit | move to the answer with that number; Enter confirms |
| Approval | Tab, on "No" | type what the agent should do instead |
| Approval | Esc | decline, and end the turn |
| A question from the agent | Up, Down, or a digit | move to a choice |
| A question from the agent | Space | tick a choice, where several may be chosen |
| A question from the agent | Enter | answer; on the last line, type an answer of your own |
| A question from the agent | Left, Right | the question before, and the next one |
| A question from the agent | Esc | leave the question unanswered |

"No, and tell the agent what to do instead" opens a text field. Enter with
text sends it to the agent and the turn goes on. Enter on an empty field
declines and ends the turn, and Esc goes back to the answers.
