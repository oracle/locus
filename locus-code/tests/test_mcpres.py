# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""MCP resources: listed and read through the connection the SDK already has open."""

from __future__ import annotations

import asyncio
import base64
import runpy
import socket
import subprocess
import sys
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from locus.core import media
from locus.integrations import MCPClient

from locus_code.engine import mcpres

SERVER = Path(__file__).parent / "fixtures" / "resource_server.py"
#: What the fixture server holds, to compare with what comes back.
HELD = runpy.run_path(str(SERVER), run_name="resource_server")
PICTURE: bytes = HELD["PICTURE"]
ARCHIVE: bytes = HELD["ARCHIVE"]
README: str = HELD["README"]

Start = Callable[..., Awaitable[MCPClient]]


@pytest.fixture
async def start() -> AsyncIterator[Start]:
    """Starts a fixture server and connects the SDK's client to it."""
    opened: list[MCPClient] = []

    async def begin(which: str, *more: str, name: str | None = None) -> MCPClient:
        called = name or which
        client = MCPClient(
            server_command=[sys.executable, str(SERVER), which, *more],
            name=called,
            prefix=f"mcp__{called}__",
        )
        await client.connect()
        opened.append(client)
        return client

    yield begin
    for client in opened:
        await client.close()


class Tools:
    """The two tools over some clients, with the folder content is saved to."""

    def __init__(self, folder: Path, *clients: Any, sees: bool = True) -> None:
        self.folder = folder
        self.clients = list(clients)
        self.sees = sees
        self._list, self._read = mcpres.make_tools(
            lambda: self.clients, lambda: self.folder, lambda: self.sees
        )

    async def list(self, server: str = "") -> str:
        return str(await self._list.fn(server=server))

    async def read(self, server: str, uri: str) -> str:
        return str(await self._read.fn(server=server, uri=uri))

    def saved(self) -> list[str]:
        return sorted(p.name for p in self.folder.iterdir()) if self.folder.exists() else []


# ------------------------------------------------- the connection it uses --


async def test_the_sdk_client_still_has_what_resources_are_read_through(
    start: Start, tmp_path: Path
) -> None:
    for private in (mcpres.ROUTE, mcpres.CONTEXT, mcpres.WATCH):
        assert callable(getattr(MCPClient, private, None)), (
            f"locus.integrations.MCPClient no longer has {private}: mcpres.live() reaches the "
            "open MCP session through it, so MCP resources are broken until it is pointed at "
            "wherever the SDK keeps the session now"
        )
    # A server that refuses to start twice: everything below works only if the
    # connection that is already open is the one that is used.
    client = await start("notes", "--once", str(tmp_path / "started"))
    session, handle = await mcpres.live(client)
    for call in ("list_resources", "list_resource_templates", "read_resource"):
        assert callable(getattr(session, call, None))
    assert handle is not None
    assert mcpres.offers(session) is True
    tools = Tools(tmp_path / "kept", client)
    assert "notes://readme" in await tools.list()
    assert README in await tools.read("notes", "notes://readme")
    assert [tool.name for tool in mcpres.make_tools(list, Path, bool)] == list(mcpres.NAMES)


async def test_a_client_that_hides_its_connection_is_reported_in_plain_words(
    tmp_path: Path,
) -> None:
    hidden = SimpleNamespace(name="vault")
    with pytest.raises(mcpres.ResourceProblem, match="does not let Locus Code reach"):
        await mcpres.live(hidden)
    tools = Tools(tmp_path, hidden)
    assert await tools.read("vault", "vault://x") == f"Error: {mcpres.MOVED}"
    assert (await tools.list()).startswith("Error: this version of the Locus SDK")
    assert await mcpres.offering([hidden]) == []


async def test_which_servers_have_something_to_read(start: Start) -> None:
    notes, plain = await start("notes"), await start("plain")
    assert await mcpres.offering([plain, notes]) == ["notes"]


# ---------------------------------------------------------------- listing --


async def test_a_servers_resources_and_templates_are_listed(start: Start, tmp_path: Path) -> None:
    tools = Tools(tmp_path, await start("notes"))
    listed = (await tools.list("notes")).splitlines()
    # Seven resources, which the server hands out four to a page.
    assert listed[0] == "notes: 7 resources, 1 template"
    assert listed[1] == "- notes://readme: README (text/markdown, 35 bytes). What the notes are for"
    assert "- notes://logo: logo (image/png, 73 bytes)" in listed
    assert "- notes://archive.zip: archive (application/zip). Every note, packed" in listed
    assert "- notes://quit: quit. Ends the server" in listed, "the second page is read too"
    assert listed[-1] == "- template notes://day/{day}: day (text/plain). The notes of one day"
    assert len(listed) == 9


async def test_every_server_is_listed_and_one_without_resources_is_left_out(
    start: Start, tmp_path: Path
) -> None:
    tools = Tools(
        tmp_path, await start("notes"), await start("plain"), await start("notes", name="archive")
    )
    listed = await tools.list()
    assert listed.splitlines()[0] == "14 resources, 2 templates on 2 servers"
    assert "\n\narchive: 7 resources, 1 template\n" in listed
    assert "\n\nnotes: 7 resources, 1 template\n" in listed
    assert "plain:" not in listed, "the server without resources is not in the listing"
    assert "Error" not in listed and "Not listed" not in listed


async def test_a_server_without_resources_is_not_an_error(start: Start, tmp_path: Path) -> None:
    plain = await start("plain")
    assert await mcpres.listing(plain) is None
    tools = Tools(tmp_path, plain)
    assert await tools.list("plain") == "The server plain offers no resources."
    assert await tools.list() == "No connected MCP server offers resources."


async def test_a_server_that_is_not_connected_is_named_as_such(
    start: Start, tmp_path: Path
) -> None:
    tools = Tools(tmp_path, await start("notes"), await start("plain"))
    wrong = "Error: there is no MCP server named wiki. Connected: notes, plain."
    assert await tools.list("wiki") == wrong
    assert await tools.read("wiki", "wiki://home") == wrong
    nobody = Tools(tmp_path)
    assert (await nobody.list()).startswith("Error: no MCP server is connected.")
    assert (await nobody.read("notes", "notes://readme")).startswith("Error: no MCP server")


# ---------------------------------------------------------------- reading --


async def test_text_comes_back_as_text(start: Start, tmp_path: Path) -> None:
    tools = Tools(tmp_path / "kept", await start("notes"))
    read = await tools.read("notes", "notes://readme")
    assert read == f"notes://readme from notes (text/markdown, 35 characters)\n\n{README}"
    assert tools.saved() == []


async def test_a_template_is_read_with_its_blank_filled_in(start: Start, tmp_path: Path) -> None:
    tools = Tools(tmp_path, await start("notes"))
    read = await tools.read("notes", "notes://day/monday")
    assert read.endswith("Notes of monday: nothing happened.")
    unfilled = await tools.read("notes", "notes://day/{day}")
    assert unfilled.startswith("Error: the server notes has no resource at notes://day/{day}")
    assert unfilled.endswith("is a template: put a value where it says {day}.")


async def test_a_picture_is_shown_to_a_model_that_sees(start: Start, tmp_path: Path) -> None:
    tools = Tools(tmp_path / "kept", await start("notes"))
    read = await tools.read("notes", "notes://logo")
    assert read.startswith("notes://logo from notes (image/png, 73 bytes): the picture follows.")
    (shown,) = media.images(read)
    assert shown.media_type == "image/png"
    assert base64.b64decode(shown.data) == PICTURE
    assert tools.saved() == [], "a picture that is shown is not also written to a file"


async def test_a_picture_goes_to_a_file_for_a_model_that_does_not_see(
    start: Start, tmp_path: Path
) -> None:
    tools = Tools(tmp_path / "kept", await start("notes"), sees=False)
    read = await tools.read("notes", "notes://logo")
    kept = tmp_path / "kept" / "notes-logo.png"
    assert read == (
        f"notes://logo from notes (image/png, 73 bytes): not text, so it was saved to {kept}. "
        "The model in use cannot see pictures."
    )
    assert not media.has_images(read)
    assert kept.read_bytes() == PICTURE


async def test_other_content_is_saved_and_reported_with_path_type_and_size(
    start: Start, tmp_path: Path
) -> None:
    tools = Tools(tmp_path / "kept", await start("notes"))
    read = await tools.read("notes", "notes://archive.zip")
    kept = tmp_path / "kept" / "notes-archive.zip"
    assert read == (
        "notes://archive.zip from notes (application/zip, 1,028 bytes): "
        f"not text, so it was saved to {kept}."
    )
    assert kept.read_bytes() == ARCHIVE
    if sys.platform != "win32":
        # Windows has no mode: a folder there has the access list of the one it is in.
        assert (tmp_path / "kept").stat().st_mode & 0o777 == 0o700
    # A second read keeps the first file.
    again = await tools.read("notes", "notes://archive.zip")
    assert str(tmp_path / "kept" / "notes-archive-2.zip") in again
    assert tools.saved() == ["notes-archive-2.zip", "notes-archive.zip"]


async def test_bytes_that_are_text_come_back_as_text(start: Start, tmp_path: Path) -> None:
    tools = Tools(tmp_path / "kept", await start("notes"))
    read = await tools.read("notes", "notes://settings")
    assert read == 'notes://settings from notes (application/json, 17 bytes)\n\n{"theme": "dark"}'
    assert tools.saved() == []


async def test_a_resource_of_several_contents_gives_each_its_due(
    start: Start, tmp_path: Path
) -> None:
    tools = Tools(tmp_path / "kept", await start("notes"))
    read = await tools.read("notes", "notes://bundle")
    kept = tmp_path / "kept" / "notes-data.bin"
    words = media.strip_images(read, "<picture>")
    assert words.splitlines()[0] == "notes://bundle from notes: 3 parts"
    assert "[1] notes://bundle/summary (text/plain, 12 characters)\nThree parts." in words
    assert "[2] notes://bundle/logo (image/png, 73 bytes): the picture follows." in words
    assert (
        "[3] notes://bundle/data (application/octet-stream, 1,028 bytes): "
        f"not text, so it was saved to {kept}." in words
    )
    assert words.index("[1]") < words.index("[2]") < words.index("<picture>") < words.index("[3]")
    assert [base64.b64decode(p.data) for p in media.images(read)] == [PICTURE]
    assert kept.read_bytes() == ARCHIVE


async def test_content_that_cannot_be_saved_says_so(start: Start, tmp_path: Path) -> None:
    blocked = tmp_path / "a-file"
    blocked.write_text("in the way")
    tools = Tools(blocked / "kept", await start("notes"))
    read = await tools.read("notes", "notes://archive.zip")
    assert "not text, and it could not be saved:" in read
    assert not read.startswith("Error"), "what the server sent is still described"


async def test_an_unknown_uri_is_refused_in_plain_words(start: Start, tmp_path: Path) -> None:
    tools = Tools(tmp_path, await start("notes"))
    assert await tools.read("notes", "notes://nope") == (
        "Error: the server notes has no resource at notes://nope (it answered: Unknown "
        "resource: notes://nope). list_mcp_resources shows what it has."
    )
    assert await tools.read("notes", "  ") == (
        "Error: name the resource by its URI, as list_mcp_resources shows it."
    )
    # Reading from a server that has no resources is the server's refusal, in words.
    plain = Tools(tmp_path, await start("plain"))
    refused = await plain.read("plain", "plain://x")
    assert refused.startswith("Error: the server plain refused the request for plain://x")


# ---------------------------------------------------- servers in trouble --


async def test_a_server_that_went_away_is_reported_and_tried_again(
    start: Start, tmp_path: Path
) -> None:
    tools = Tools(tmp_path, await start("notes"))
    lost = await tools.read("notes", "notes://quit")
    assert lost.startswith("Error: the server notes is not reachable (")
    assert lost.endswith("It is tried again with the next call")
    # The SDK starts the server again for the next request.
    assert README in await tools.read("notes", "notes://readme")


async def test_a_server_that_stays_gone_keeps_being_reported(start: Start, tmp_path: Path) -> None:
    client = await start("notes", "--once", str(tmp_path / "started"))
    tools = Tools(tmp_path, client)
    assert (await tools.read("notes", "notes://quit")).startswith("Error: the server notes is not")
    for answer in (await tools.read("notes", "notes://readme"), await tools.list("notes")):
        assert answer.startswith("Error: the server notes is not reachable ("), answer
    assert await tools.list() == await tools.list("notes"), "the only server, and it is gone"
    assert await mcpres.offering([client]) == ["notes"], "it may be back by the next call"


async def test_a_server_that_does_not_answer_is_given_up_on(
    start: Start, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mcpres, "REQUEST_SECONDS", 0.5)
    tools = Tools(tmp_path, await start("notes"))
    slow = await asyncio.wait_for(tools.read("notes", "notes://slow"), 10)
    assert slow == "Error: the server notes did not answer within 0 seconds"
    monkeypatch.setattr(mcpres, "REQUEST_SECONDS", 30.0)
    assert README in await tools.read("notes", "notes://readme"), "the connection is still good"


# ------------------------------------------------------------- over HTTP --


async def test_resources_are_read_over_http_too(tmp_path: Path) -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = subprocess.Popen([sys.executable, str(SERVER), "http", str(port)])
    client = MCPClient(
        base_url=f"http://127.0.0.1:{port}/mcp",
        name="web",
        prefix="mcp__web__",
        allow_private_url=True,
    )
    try:
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                break
            except OSError:
                await asyncio.sleep(0.1)
        await client.connect()
        tools = Tools(tmp_path / "kept", client)
        assert (await tools.list()).startswith("web: 7 resources, 1 template\n")
        assert README in await tools.read("web", "notes://readme")
        assert base64.b64decode(media.images(await tools.read("web", "notes://logo"))[0].data) == (
            PICTURE
        )
    finally:
        await client.close()
        server.terminate()
        server.wait(10)


# ------------------------------------------- an older MCP package's names --


class OlderSession:
    """A session as the 1.x MCP package shaped it: camelCase fields, a cursor argument."""

    def __init__(self) -> None:
        self.cursors: list[str | None] = []

    def get_server_capabilities(self) -> Any:
        return SimpleNamespace(resources=SimpleNamespace(subscribe=False))

    async def list_resources(self, cursor: str | None = None) -> Any:
        self.cursors.append(cursor)
        if cursor is None:
            first = SimpleNamespace(uri="old://a", name="a", description=None, mimeType="text/x-a")
            return SimpleNamespace(resources=[first], nextCursor="page-2")
        second = SimpleNamespace(uri="old://b", name="b", description="The second", mimeType=None)
        return SimpleNamespace(resources=[second], nextCursor=None)

    async def list_resource_templates(self, cursor: str | None = None) -> Any:
        template = SimpleNamespace(uriTemplate="old://{id}", name="by id", mimeType="text/plain")
        return SimpleNamespace(resourceTemplates=[template], nextCursor=None)

    async def read_resource(self, uri: str) -> Any:
        packed = base64.b64encode(b"\x00\x01\x02").decode()
        return SimpleNamespace(
            contents=[
                SimpleNamespace(uri=uri, mimeType="text/x-a", text="older text"),
                SimpleNamespace(uri=uri + "#raw", mimeType=None, blob=packed),
            ]
        )


class OlderClient:
    name = "old"

    def __init__(self) -> None:
        self.session = OlderSession()

    def _request_context(self, tool_name: str | None) -> Any:
        return None

    async def _session_for(self, context: Any) -> tuple[Any, Any]:
        return self.session, None


async def test_the_older_spelling_of_the_mcp_package_is_read_too(tmp_path: Path) -> None:
    client = OlderClient()
    tools = Tools(tmp_path / "kept", client)
    assert (await tools.list()).splitlines() == [
        "old: 2 resources, 1 template",
        "- old://a: a (text/x-a)",
        "- old://b: b. The second",
        "- template old://{id}: by id (text/plain)",
    ]
    assert client.session.cursors == [None, "page-2"], "the cursor is passed the older way"
    read = await tools.read("old", "old://a")
    assert "[1] old://a (text/x-a, 10 characters)\nolder text" in read
    assert "[2] old://a#raw (application/octet-stream, 3 bytes): not text, so it was saved" in read
    assert (tmp_path / "kept" / "old-a-raw.bin").read_bytes() == b"\x00\x01\x02"
    assert await mcpres.offering([client]) == ["old"]


async def test_a_listing_that_never_ends_is_cut(tmp_path: Path) -> None:
    class Endless(OlderSession):
        async def list_resources(self, cursor: str | None = None) -> Any:
            start = int(cursor or 0)
            page = [SimpleNamespace(uri=f"old://{n}", name="") for n in range(start, start + 30)]
            return SimpleNamespace(resources=page, nextCursor=str(start + 30))

    client = OlderClient()
    client.session = Endless()
    listed = (await Tools(tmp_path, client).list()).splitlines()
    assert listed[0] == "old: 200 resources, 1 template"
    assert listed[-1] == "- more than 200 of a kind: the rest are not listed"


async def test_data_that_cannot_be_decoded_is_refused(tmp_path: Path) -> None:
    class Garbled(OlderSession):
        async def read_resource(self, uri: str) -> Any:
            return SimpleNamespace(contents=[SimpleNamespace(uri=uri, mimeType=None, blob="@@@")])

    client = OlderClient()
    client.session = Garbled()
    read = await Tools(tmp_path, client).read("old", "old://a")
    assert read == "Error: the server old sent data for old://a that cannot be decoded"


# ------------------------------------------------- how a call is displayed --


def test_the_result_line_and_the_text_shown_under_a_call() -> None:
    read = {"server": "notes", "uri": "notes://readme"}
    text = "notes://readme from notes (text/markdown, 35 characters)\n\n# Notes\n"
    assert mcpres.summary(mcpres.READ, read, text) == "text/markdown, 35 characters"
    assert mcpres.shown(mcpres.READ, text) == "# Notes"

    logo = {"server": "notes", "uri": "notes://logo"}
    picture = "notes://logo from notes (image/png, 73 bytes): the picture follows.\n\n[picture]"
    assert mcpres.summary(mcpres.READ, logo, picture) == "picture · image/png, 73 bytes"
    saved = (
        "notes://logo from notes (image/png, 73 bytes): not text, so it was saved to /k/(x).png."
    )
    assert mcpres.summary(mcpres.READ, logo, saved) == "saved to a file · image/png, 73 bytes"
    assert mcpres.shown(mcpres.READ, saved) is None

    bundle = {"server": "notes", "uri": "notes://bundle"}
    parts = (
        "notes://bundle from notes: 3 parts\n\n"
        "[1] notes://bundle/summary (text/plain, 1 character)\nx"
    )
    assert mcpres.summary(mcpres.READ, bundle, parts) == "3 parts"
    assert mcpres.shown(mcpres.READ, parts) == parts.split("\n\n", 1)[1]
    nothing = "notes://bundle from notes: the server sent nothing for it."
    assert mcpres.summary(mcpres.READ, bundle, nothing) == "the server sent nothing for it"

    listing = "notes: 7 resources, 1 template\n- notes://readme"
    assert mcpres.summary(mcpres.LIST, {}, listing) == "notes: 7 resources, 1 template"
    assert mcpres.shown(mcpres.LIST, listing) == listing
    none = "No connected MCP server offers resources."
    assert mcpres.summary(mcpres.LIST, {}, none) == "No connected MCP server offers resources"

    failed = "Error: there is no MCP server named wiki. Connected: notes."
    assert mcpres.summary(mcpres.READ, read, failed).startswith("Error: there is no MCP server")
    assert mcpres.shown(mcpres.READ, failed) == failed
