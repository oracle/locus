# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A signed audit log.

Every permission decision of a session is one record of its ``audit.jsonl``,
chained to the one before. The chain shows a record that was changed or
moved. It does not show a log that was rewritten whole: whoever can write the
file can rebuild the chain around a change.

With ``"audit": {"signingKey": "<private key file>"}`` in the settings, each
record is signed as it is written, with the SDK's
:class:`~locus.control.audit.Ed25519Signer`. A record changed afterwards, or a
log rebuilt, no longer verifies against the public key:
``locus audit verify <audit.jsonl> --key <key id>=<public key file>``.

What it holds against, and what it does not:

- It holds against a change made later by someone who does not have the
  private key: a copy of the log taken off the machine proves what it says.
- It does not hold against whoever can read the key file. The person who runs
  the session can; so can a command the agent runs, unless the sandbox or a
  rule keeps the file closed. A session reads the key once, when it opens.

A key that is named and cannot be used is not passed over: no turn runs until
it can be, or until the setting is taken back. Records that only look signed
would be worse than none.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path
from typing import TYPE_CHECKING, Any

from locus.control import AuditTrail

from locus_code.engine.session import turns
from locus_code.engine.session.common import _error_text
from locus_code.engine.views import TurnResult
from locus_code.engine.winpaths import on_windows

if TYPE_CHECKING:
    from locus_code.engine.session.core import Session

TITLE = "The audit log cannot be signed"


def _key_file(said: dict[str, Any]) -> Path | None:
    """The private key file the settings name; ``None`` when they name none."""
    named = said.get("signingKey")
    if said.get("enabled") is False or not isinstance(named, str) or not named.strip():
        return None
    return Path(os.path.expanduser(named.strip()))


def _signer(self: Session, path: Path) -> Any:
    """The signer for the key in ``path``. Raises, in words, when it cannot be had."""
    try:
        from locus.control.audit import Ed25519Signer
    except ImportError as exc:  # pragma: no cover - the SDK always has it
        raise ValueError(f"the SDK cannot sign ({exc})") from exc
    try:
        held = path.stat()
        pem = path.read_bytes()
    except OSError as exc:
        raise ValueError(f"the key file {path} cannot be read ({exc.strerror or exc})") from None
    if not on_windows() and stat.S_IMODE(held.st_mode) & 0o077:
        # As ssh does: a private key others can read signs for them too.
        raise ValueError(
            f"the key file {path} can be read by others on this machine. Keep it to "
            f"yourself with:  chmod 600 {path}"
        )
    named = self.settings.audit.get("keyId")
    key_id = named.strip() if isinstance(named, str) and named.strip() else None
    try:
        return Ed25519Signer.from_pem(pem, key_id=key_id)
    except Exception as exc:
        # The reason, never the key: an error of the parser may quote its input.
        raise ValueError(
            f"{path} is not a private key that can sign: an Ed25519 key in PEM form, without "
            f"a passphrase ({type(exc).__name__})"
        ) from None


def _open_trail(self: Session) -> AuditTrail:
    """The session's audit log, continued, and signed where the settings name a key.

    A log that cannot be read is kept aside and a new one is started.
    """
    signer = None
    self._audit_key, self._audit_broken = "", ""
    key_file = _key_file(self.settings.audit)
    if key_file is not None:
        try:
            signer = self._signer(key_file)
            self._audit_key = str(signer.key_id)
        except ValueError as exc:
            self._audit_broken = f"{exc}. No turn runs until the log can be signed."
            self.problems.append(f"{TITLE}: {self._audit_broken}")
    path = self.store.audit_path
    try:
        return AuditTrail(path=path, signer=signer)
    except Exception as exc:
        kept = self.store.set_aside(path)
        why = _error_text(exc)
        if kept is None:
            self.problems.append(
                f"The audit log cannot be read ({why}) and could not be moved aside: "
                "this session's permission decisions are not being recorded."
            )
            return AuditTrail(signer=signer)
        self.problems.append(
            f"The audit log could not be read ({why}). It is kept as {kept.name} and a "
            "new log was started: the earlier decisions no longer verify."
        )
        return AuditTrail(path=path, signer=signer)


async def _held(self: Session) -> TurnResult | None:
    """The turn that is not run: the administrator's file is broken, or the log cannot
    be signed as the settings ask."""
    held = await turns._unmanaged(self)
    if held is not None or not self._audit_broken:
        return held
    await self.host.notice("error", TITLE, self._audit_broken)
    return TurnResult(stop_reason="end_turn", error=f"{TITLE}: {self._audit_broken}")


def audit_signing(self: Session) -> dict[str, Any]:
    """What the audit report says of signing: the key's id, and how many records carry it."""
    if not self._audit_key:
        return {}
    records = self.gate.trail.records()
    signed = sum(1 for record in records if getattr(record, "key_id", None) == self._audit_key)
    return {"signedBy": self._audit_key, "signed": signed}
