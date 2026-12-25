---
description: "Locus Code suggests your next message: examples from git before the first, then a guess after each turn by a small model, at a stated cost."
---

# Suggested next message

Before your first message the empty prompt offers an example read from the
project's git, at no cost: the uncommitted changes to review, the branch to
summarize, a file you have changed often lately to explain or to test.
Outside a git repository it offers general examples. Tab or the right arrow
puts the example into the prompt.

Before you [trust the folder](security.md#trust), only the name of the
branch is read. In a trusted folder the changes and the history are read as
well, and git starts no program the repository names to show a difference,
to turn a file into text or to check a signature.

After your first message, Locus Code guesses what you will type next when a
turn you typed ends: "run the tests", "commit this", "yes, do the client
too". The guess is shown in grey in the empty prompt. Tab or the right arrow
puts it into the prompt, where you send it with Enter or change it first.
Nothing is sent by itself, and the next turn replaces the guess.

A small model of the provider you are signed in to makes the guesses, the
one the [check on automatic mode](auto-mode.md) uses. On a provider with no
small model on the list nothing guesses until you choose a model.

Before that model is asked anything, you are told which model it is, what a
guess costs and how to turn the guesses off. That is said once, at the end
of your first turn, and the guesses start with the turn after.

`/suggest` opens a list: `off`, the models `/model` offers, and the small
models of your provider, marked `small model`. `/suggest <provider:model>`
chooses any model directly and `/suggest off` turns the guesses off. The
choice is kept for later sessions, `off` included.

> **Suggestions cost money, and how much depends on the model.** Each one is
> a short request to that model after each of your turns, billed like
> any other request: to your provider account, at that model's price. A small
> model costs least; the model the session runs on costs the most. The notice
> before the first guess, the list and the confirmation say so too.

- **What it reads.** Your last four messages, the agent's answers to them and
  the names of the tool calls it made, at most about 1,500 tokens. They go to
  the provider of the model that guesses.
- **What it may spend.** A guess writes at most 60 tokens. A session spends at
  most 100,000 tokens on guesses, then guesses no more until a new session.
  The tokens are counted in the session's cost, and the Suggestions row of
  `/status` shows how many guesses were made, shown and used, and the tokens
  spent of the limit. As a measure: on `claude-haiku-5-5` the longest guess, 1,762
  tokens in and 11 out, costs about $0.0002.
- **When there is none.** In plan mode, after a turn that failed or was
  stopped, after a turn nobody typed (a loop round, background news), without
  the interface, and when the guess would not read as a message from you: the
  agent's voice, thanks, or more than one sentence. The example prompts are
  shown instead.
- **Fewer when unused.** After five guesses in a row that you did not use,
  only one turn in three gets one, and you are told so once. Using one, as it
  is or edited, brings them back. A message that starts with the guess counts
  as using it; a `/` command counts neither way.
- **It does not hold anything up.** It starts after the turn has ended. A
  guess that takes more than eight seconds is dropped, and after two in a row
  guessing rests for five minutes. A model that is often slow shows few
  guesses: choose another.

A settings file can decide instead of `/suggest`, and then holds over it:

| Setting | Effect |
|---|---|
| `"promptSuggestions": false` | no guesses, whatever `/suggest` chose and whatever the provider offers |
| `"promptSuggestions": {"model": "<provider:model>"}` | the model that guesses |
| `"promptSuggestions": {"timeout": 8}` | seconds one guess may take, from 2 to 30 |
| `"promptSuggestions": {"maxTokens": 100000}` | tokens one session may spend on guesses, from 5,000 to 2,000,000 |

## Related

- [Slash commands](commands.md): `/suggest`
- [Settings](settings.md): `promptSuggestions`
- [The protocol](protocol.md): `_locus/suggestion`, the `suggestions` option and `examples`
