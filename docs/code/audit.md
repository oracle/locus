---
description: "The audit log in Locus Code: every permission decision as one JSON line chained to the one before, the fields of a record, and what the chain proves."
---

# Audit log

Every permission decision is appended to the session's `audit.jsonl`, one
JSON object per line, each chained to the one before it. The file is in the
session's folder under `~/.locus/sessions`.

```json
{"seq": 0, "ts": "2026-12-22T15:37:36.237941+00:00", "event_type": "action-admission",
 "payload": {"action": "read", "asset": "calc.py", "outcome": "allow",
             "reason": "all policy checks passed", "policy_hash": "c52e86b3...",
             "context": {"mode": "default", "decided_by": "mode"}},
 "prev_hash": "00000000...", "hash": "2e66f421..."}
```

## The fields of a record

| Field | Meaning |
|---|---|
| `seq`, `ts` | the record's number in the file, and when it was written |
| `payload.action`, `payload.asset` | the tool, and what it acted on: a path, the files a patch names, a command line, a URL. For a command that a scheduled prompt named and that was not run, the command and the prompt |
| `payload.outcome` | `allow`, `require_human` for a call that was asked for, or `deny` |
| `payload.approved_by` | `user`, on a call you said yes to |
| `payload.context.mode` | the permission mode at that moment |
| `payload.context.decided_by` | what decided: `mode`, `rule`, `session` (a "don't ask again" answer), `hook`, `plan`, `sandbox`, `guard`, `check`, or `floor` for the never-run list |
| `payload.context.rule` | the rule that decided, as it is written in the settings |
| `payload.context.check` | the look of the check on automatic mode: the model, its answer, how sure it was and how long it took |
| `payload.context.answer` | why a call that was asked for did not run |
| `prev_hash`, `hash` | the chain: each record's hash covers the hash of the one before |

## Check the chain

`/audit` reads the file and checks the chain:

| Row | Shows |
|---|---|
| Records | how many decisions the file holds |
| Chain | `verified`, or `BROKEN: the log was altered after it was written` |
| Signed | with a signing key: the key's id, and how many of the records carry its signature |
| File | where the file is |

## What the chain proves

- A record that was changed, put in another place or removed from the middle
  breaks the chain from that record on.
- Records removed from the end leave a shorter chain that still verifies.
  `verified` says the records agree with each other, not that none is
  missing.
- Without a signing key, whoever can write the file can rebuild the chain
  around a change. [Sign the log](#sign-the-log) to close that.
- Where the log has to hold as evidence, copy it off the machine as it is
  written, and turn on the sandbox so that the agent's commands cannot write
  under `~/.locus`.
- A log that cannot be read when a session opens is set aside under the name
  `audit.damaged-1.jsonl` and kept. The chain then reads as broken, since it
  no longer vouches for what was set aside.
- `/fork` leaves the log with the first session: the copy starts its own.

## Sign the log

With a signing key, every record is signed as it is written. A record that
is changed afterwards, or a log that is rebuilt around a change, no longer
verifies against the public key.

Make an Ed25519 key pair, and keep the private key to yourself:

```bash
mkdir -p ~/.locus/keys
openssl genpkey -algorithm ed25519 -out ~/.locus/keys/audit.pem
chmod 600 ~/.locus/keys/audit.pem
openssl pkey -in ~/.locus/keys/audit.pem -pubout -out audit.pub.pem
```

Name the private key in the settings:

```json
{
  "audit": {
    "signingKey": "~/.locus/keys/audit.pem",
    "keyId": "audit-1"
  }
}
```

| Key | Value |
|---|---|
| `signingKey` | the private key file: an Ed25519 key in PEM form, without a passphrase, that only you can read |
| `keyId` | the name a verifier knows the key by. Left out, it is made from the public key, and `/audit` shows it |

Check a log with the public key, on any machine:

```bash
locus audit verify ~/.locus/sessions/<project>/<session>/audit.jsonl \
  --key audit-1=audit.pub.pem
```

It answers `verified`, with the number of records, or `FAILED`.

- **What it proves.** Someone without the private key did not write or
  change these records. A copy of the log taken off the machine can be
  checked later against the public key alone.
- **What it does not.** Whoever can read the key file can sign. That is you,
  and a command the agent runs, unless a rule or
  [the sandbox](sandbox.md) keeps the file closed: add the key's folder to
  `denyRead` there, and a `deny` rule such as `Read(~/.locus/keys/**)`.
  Records cut from the end still verify; the count in `/audit` and a copy
  taken as the log is written show that.
- **A key that cannot be used stops the session.** A file that is missing,
  that others on the machine can read, or that is not such a key is said
  when the session starts, and no turn runs until it is put right or the
  setting is taken back. Records that only look signed would be worse than
  none.
- A session that was started before the key was named keeps its unsigned
  records: when it is resumed, the new ones are signed and the file as a
  whole does not verify against the key. Start a new session.
- A project you have not trusted cannot name a key, and what your
  administrator's file says about `audit` replaces what any other file says.
