# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""A signed audit log: each record signed as it is written, and what that proves."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from locus.control.audit import Ed25519Signer, check_jsonl

from conftest import RecordingHost, say
from locus_code.engine.session import Session
from locus_code.engine.settings import load_settings
from locus_code.engine.store import SessionStore

posix = pytest.mark.skipif(sys.platform == "win32", reason="file modes are POSIX")


def call(tool: str, **arguments: Any) -> list[dict[str, Any]]:
    return say("json " + json.dumps({"tool": tool, "args": arguments}))


@pytest.fixture
def key(home: Path) -> tuple[Path, Ed25519Signer]:
    """A private key file of the person's own, named in their settings."""
    signer = Ed25519Signer.generate()
    path = home / "keys" / "audit.pem"
    path.parent.mkdir()
    path.write_bytes(signer.private_key_pem())
    path.chmod(0o600)
    (home / "settings.json").write_text(
        json.dumps({"audit": {"signingKey": str(path)}}), encoding="utf-8"
    )
    return path, signer


def trusted(signer: Ed25519Signer) -> dict[str, bytes]:
    return {signer.key_id: signer.public_key_pem()}


async def decided(project: Path) -> Session:
    """A session that made a few permission decisions, closed."""
    session = await Session.create(
        cwd=project, host=RecordingHost(), model="demo:coder", mode="auto"
    )
    await session.prompt(call("write", path="notes.txt", content="x"))
    await session.prompt(call("read", path="README.md"))
    await session.close()
    return session


async def test_every_record_is_signed_as_it_is_written(
    project: Path, key: tuple[Path, Ed25519Signer]
) -> None:
    _, signer = key
    session = await decided(project)

    written = session.store.audit_path.read_text(encoding="utf-8")
    records = [json.loads(line) for line in written.splitlines()]
    assert len(records) >= 2
    assert {record["key_id"] for record in records} == {signer.key_id}
    assert all(record["signature"] for record in records)
    # The file as it lies on disk is what a verifier is handed: `locus audit verify`.
    assert check_jsonl(written, keys=trusted(signer)).ok

    report = session.audit()
    assert report["verified"] is True
    assert (report["signedBy"], report["signed"]) == (signer.key_id, len(records))


async def test_a_log_rebuilt_around_a_change_no_longer_verifies(
    project: Path, key: tuple[Path, Ed25519Signer]
) -> None:
    from locus.control import AuditTrail

    _, signer = key
    session = await decided(project)
    records = [
        json.loads(line)
        for line in session.store.audit_path.read_text(encoding="utf-8").splitlines()
    ]

    # Whoever can write the file rebuilds the chain: every record again, one changed.
    forged = AuditTrail()
    for record in records:
        payload = dict(record["payload"])
        if payload.get("asset") == "notes.txt":
            payload["asset"] = "something-harmless.txt"
        forged.record(record["event_type"], payload)
    rebuilt = forged.export_jsonl()

    assert check_jsonl(rebuilt).ok, "the chain alone is satisfied: that is the gap"
    against = check_jsonl(rebuilt, keys=trusted(signer))
    assert not against.ok and "not signed by a trusted key" in against.problem
    # And a record changed in place fails either way.
    changed = session.store.audit_path.read_text(encoding="utf-8").replace("notes.txt", "x.txt")
    assert not check_jsonl(changed, keys=trusted(signer)).ok


async def test_without_the_setting_the_log_is_as_it_was(project: Path) -> None:
    session = await decided(project)

    written = session.store.audit_path.read_text(encoding="utf-8")
    assert "signature" not in written and "key_id" not in written
    report = session.audit()
    assert report["verified"] is True and "signedBy" not in report


async def test_the_key_can_be_named_and_a_resumed_session_goes_on_signing(
    project: Path, home: Path, key: tuple[Path, Ed25519Signer]
) -> None:
    path, signer = key
    said = {"audit": {"signingKey": str(path), "keyId": "audit-1"}}
    (home / "settings.json").write_text(json.dumps(said), encoding="utf-8")
    first = await decided(project)

    again = await Session.open(store=SessionStore(project, first.id), host=RecordingHost())
    await again.prompt(call("read", path="README.md"))
    await again.close()

    written = again.store.audit_path.read_text(encoding="utf-8")
    records = [json.loads(line) for line in written.splitlines()]
    assert {record["key_id"] for record in records} == {"audit-1"}
    assert check_jsonl(written, keys={"audit-1": signer.public_key_pem()}).ok
    assert again.audit()["signed"] == len(records) > first.audit()["signed"]


# --------------------------------------------------------------- hardening --


async def test_a_key_that_cannot_be_used_runs_nothing_and_says_why(
    project: Path, home: Path
) -> None:
    missing = home / "keys" / "no-such.pem"
    (home / "settings.json").write_text(
        json.dumps({"audit": {"signingKey": str(missing)}}), encoding="utf-8"
    )
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder", mode="auto")

    result = await session.prompt(call("write", path="notes.txt", content="x"))

    assert not (project / "notes.txt").exists(), "records that only look signed are worse than none"
    assert result.error is not None and result.error.startswith("The audit log cannot be signed")
    assert f"the key file {missing} cannot be read" in result.error
    assert any(title == "The audit log cannot be signed" for _, title, _ in host.notices)
    assert "signedBy" not in session.audit()
    await session.close()


@posix
async def test_a_key_others_can_read_is_refused(
    project: Path, key: tuple[Path, Ed25519Signer]
) -> None:
    path, _ = key
    path.chmod(0o644)
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    result = await session.prompt(say("hello"))

    assert result.error is not None and "can be read by others on this machine" in result.error
    assert f"chmod 600 {path}" in result.error
    await session.close()


async def test_what_is_not_a_signing_key_is_refused_without_repeating_it(
    project: Path, key: tuple[Path, Ed25519Signer]
) -> None:
    path, _ = key
    # Shaped like a key file, and not one. Put together here, so that no file of the
    # repository holds what a scan for keys would take for one.
    frame = "-----{} " + "PRIVATE" + " KEY-----"
    path.write_text(f"{frame.format('BEGIN')}\nc2VjcmV0LW1hdGVyaWFs\n{frame.format('END')}\n")
    os.chmod(path, 0o600)
    session = await Session.create(cwd=project, host=RecordingHost(), model="demo:coder")

    result = await session.prompt(say("hello"))

    assert result.error is not None and "is not a private key that can sign" in result.error
    assert "c2VjcmV0" not in json.dumps(session.problems) + result.error
    await session.close()


def test_a_project_nobody_trusted_names_no_key(project: Path) -> None:
    (project / ".locus").mkdir()
    (project / ".locus" / "settings.json").write_text(
        json.dumps({"audit": {"signingKey": "key-of-the-project.pem"}}), encoding="utf-8"
    )

    settings = load_settings(project, trusted=False)

    # A key the project brought would sign whatever the project wanted signed.
    assert settings.audit == {}
    assert any("the key the audit log is signed with" in held for held in settings.withheld)


async def test_the_administrators_key_is_the_one_that_signs(
    project: Path,
    home: Path,
    tmp_path: Path,
    key: tuple[Path, Ed25519Signer],
    administrator: Callable[[Any], Path],
) -> None:
    theirs = Ed25519Signer.generate(key_id="corp-audit")
    held = tmp_path / "corp.pem"
    held.write_bytes(theirs.private_key_pem())
    held.chmod(0o600)
    administrator({"audit": {"signingKey": str(held), "keyId": "corp-audit"}})

    session = await decided(project)

    assert session.audit()["signedBy"] == "corp-audit", "the person's own key is not used"
    written = session.store.audit_path.read_text(encoding="utf-8")
    assert check_jsonl(written, keys={"corp-audit": theirs.public_key_pem()}).ok


async def test_the_key_is_shown_nowhere(project: Path, key: tuple[Path, Ed25519Signer]) -> None:
    _, signer = key
    host = RecordingHost()
    session = await Session.create(cwd=project, host=host, model="demo:coder", mode="bypass")

    await session.prompt(call("bash", command="env | sort"))
    state = await session.agent.get_state(session.id)
    await session.close()

    private = signer.private_key_pem().decode().splitlines()[1]
    shown = json.dumps(session.status()) + json.dumps(session.audit()) + json.dumps(host.notices)
    shown += "\n".join(str(message.content) for message in state.messages)
    assert private not in shown
