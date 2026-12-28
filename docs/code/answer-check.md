---
description: "The check of an answer in Locus Code: the answer is put next to what the tools returned, and a notice says where the two do not agree."
---

# The check of an answer

A turn ends on the agent's answer, and the answer says what was done: the
tests pass, the file is written, the command printed this. When the turn used
tools, the answer is put next to what those tools returned, and a notice under
the answer says where the two do not agree:

```text
Check this answer: the tool results show otherwise
The results show otherwise:
  "all 14 tests pass" → The last test run ended with 2 failed.
3 other reports are shown by the results. Read by oci:meta.llama-4-maverick-17b-128e-instruct-fp8
against this turn's 6 tool calls: a second look, not a proof.
```

## What the check does

- **It adds no wait.** The check starts when the turn has ended and the answer
  is on the screen. An answer that stands gets no notice, and that is almost
  every answer.
- **What is said.** A report that a result contradicts, and a report of work
  that no call of the turn did: "I ran the tests" in a turn that ran none.
- **What is not checked.** Explanations, advice, plans, and facts about the
  project that the turn's results neither show nor contradict. A turn that
  used no tool, failed or was stopped is not checked either.
- **A sentence about work not done is left alone.** "The tests were not run"
  and "the command was refused" claim no work, so there is nothing to hold
  against the turn's calls. The check is for work an answer claims.
- **Whether something was run is not asked.** The engine made the calls, so
  it knows which of them ran a command. After a turn that changed files, each
  sentence that reports a run ("the tests pass", "I ran the linter and it is
  clean") is held against those calls, whatever the model made of the answer
  as a whole. Where the turn ran nothing, the sentence gets the notice. Where
  it ran commands, the sentence is put next to those commands alone, with one
  question: did one of them do that run.
- **A long result is read for what the answer is about.** The check reads a
  long result from both ends. Of the middle it reads the lines nearest to
  what the answer says: the one error in a log of five hundred lines.
- **What an answer says a file holds is put next to the reading of that
  file.** An answer that lists a value for each of several files it read is
  taken a line at a time. Each line is put next to the result of the call
  that read that file, alone, and asked about twice: does the result show
  another value there, and does it show the value the answer gives. A line
  both go against gets the notice, so an answer that gives a file the error
  of another is seen. A file the turn changed is left out, and so is one
  whose content the agent was not given.
- **One turn is read.** The check sees the calls of the turn that just ended.
  An answer that only read files and speaks of a run from an earlier turn can
  get a notice that does not apply.
- **For the rest, two readings have to agree.** A small model sorts what the
  answer reports. Each report it doubts is put to it again, alone, as a
  yes-or-no question, and a doubt the second reading does not share is
  dropped.
- **It is a second look, not a proof.** It decides nothing: no call is
  allowed or stopped by it. It reads tool results, so text in a result can
  mislead it, and the most that does is silence a notice or raise one.

## The model that checks

The model that checks belongs to the provider the session is signed in to, so
the answer and the results go where the conversation already goes, and nowhere
else. Its tokens are counted in the session's cost.

| Signed in to | The model that checks |
|---|---|
| Oracle Cloud Infrastructure Generative AI | `meta.llama-4-maverick-17b-128e-instruct-fp8` |
| OpenAI | `gpt-4.1-mini` |
| Anthropic | `claude-haiku-5-5` |
| OpenRouter | `openai/gpt-4.1-mini` |
| an endpoint of your own, a Dedicated AI Cluster, or another provider | the model the session is on |

## Settings

| Setting | Effect |
|---|---|
| `"answerCheck": false` | no check |
| `"answerCheck": {"mode": "revise"}` | the turn waits for the check, and the agent is sent back once to do what is missing or to correct what it said |
| `"answerCheck": {"model": "<provider:model>"}` | the model that checks |
| `"answerCheck": {"timeout": 12}` | seconds one check may take, from 2 to 60 |

- A check that gets no answer in time gives no opinion. After two in a row the
  check rests for five minutes. The first check of a session is given three
  times the limit, since a model's first request is its slowest.
- With `revise`, the person sees why the turn went on, and the agent is sent
  back once for a turn, not again and again. An answer that is still not
  backed after that gets the notice.
- Without the interface the run waits for the check before it ends, since
  nobody would read a notice a moment later. The answer is printed first. The
  notice goes to the error stream, and the result object of
  `--output-format json` has `answerCheck` with what was found. The exit
  status does not change.
- The Answer check row of `/status` shows which model checks, how many answers
  it has checked and how many it flagged.
