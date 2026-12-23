# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""An MCP server for the resource tests, run as a program.

``resource_server.py notes``          resources, templates and one tool, on stdio
``resource_server.py plain``          one tool and no resources at all, on stdio
``resource_server.py http <port>``    the ``notes`` server over HTTP on localhost

``--once <file>`` makes the server start a single time: a second start finds
the file and exits, which is how a test gets a server that stays gone.
"""

from __future__ import annotations

import base64
import os
import struct
import sys
import zlib
from pathlib import Path
from typing import Any

import anyio
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from mcp.shared.exceptions import MCPError


def png(width: int = 3, height: int = 2) -> bytes:
    """A small picture: every pixel one colour."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    rows = b"".join(b"\x00" + b"\x20\x60\xa0" * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


PICTURE = png()
ARCHIVE = b"PK\x03\x04" + bytes(range(256)) * 4
README = "# Notes\n\nWhat the team wrote down.\n"

RESOURCES = [
    types.Resource(
        uri="notes://readme",
        name="readme",
        title="README",
        description="What the notes are for",
        mime_type="text/markdown",
        size=len(README),
    ),
    types.Resource(uri="notes://logo", name="logo", mime_type="image/png", size=len(PICTURE)),
    types.Resource(
        uri="notes://archive.zip",
        name="archive",
        description="Every note, packed",
        mime_type="application/zip",
    ),
    types.Resource(uri="notes://bundle", name="bundle", description="Three parts in one"),
    types.Resource(uri="notes://settings", name="settings", mime_type="application/json"),
    types.Resource(uri="notes://slow", name="slow", description="Answers after a long while"),
    types.Resource(uri="notes://quit", name="quit", description="Ends the server"),
]
TEMPLATES = [
    types.ResourceTemplate(
        uri_template="notes://day/{day}",
        name="day",
        description="The notes of one day",
        mime_type="text/plain",
    )
]
#: How many resources one page of the listing holds.
PAGE = 4


def text(uri: str, body: str, kind: str = "text/plain") -> types.TextResourceContents:
    return types.TextResourceContents(uri=uri, text=body, mime_type=kind)


def blob(uri: str, data: bytes, kind: str) -> types.BlobResourceContents:
    return types.BlobResourceContents(uri=uri, blob=base64.b64encode(data).decode(), mime_type=kind)


async def list_resources(ctx: Any, params: Any) -> types.ListResourcesResult:
    start = int(getattr(params, "cursor", None) or 0)
    page = RESOURCES[start : start + PAGE]
    following = start + PAGE
    return types.ListResourcesResult(
        resources=page, next_cursor=str(following) if following < len(RESOURCES) else None
    )


async def list_templates(ctx: Any, params: Any) -> types.ListResourceTemplatesResult:
    return types.ListResourceTemplatesResult(resource_templates=TEMPLATES)


async def read_resource(ctx: Any, params: Any) -> types.ReadResourceResult:
    uri = str(params.uri)
    if uri == "notes://readme":
        return types.ReadResourceResult(contents=[text(uri, README, "text/markdown")])
    if uri == "notes://logo":
        return types.ReadResourceResult(contents=[blob(uri, PICTURE, "image/png")])
    if uri == "notes://archive.zip":
        return types.ReadResourceResult(contents=[blob(uri, ARCHIVE, "application/zip")])
    if uri == "notes://settings":
        return types.ReadResourceResult(
            contents=[blob(uri, b'{"theme": "dark"}', "application/json")]
        )
    if uri == "notes://bundle":
        return types.ReadResourceResult(
            contents=[
                text("notes://bundle/summary", "Three parts."),
                blob("notes://bundle/logo", PICTURE, "image/png"),
                blob("notes://bundle/data", ARCHIVE, "application/octet-stream"),
            ]
        )
    if uri == "notes://slow":
        await anyio.sleep(30)
        return types.ReadResourceResult(contents=[text(uri, "At last.")])
    if uri == "notes://quit":
        os._exit(3)
    if uri.startswith("notes://day/") and "{" not in uri:
        return types.ReadResourceResult(
            contents=[text(uri, f"Notes of {uri.rsplit('/', 1)[1]}: nothing happened.")]
        )
    raise MCPError(code=types.INVALID_PARAMS, message=f"Unknown resource: {uri}")


async def list_tools(ctx: Any, params: Any) -> types.ListToolsResult:
    shout = types.Tool(
        name="shout",
        description="Return the text in capitals.",
        input_schema={
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
        },
    )
    return types.ListToolsResult(tools=[shout])


async def call_tool(ctx: Any, params: Any) -> types.CallToolResult:
    said = str((params.arguments or {}).get("text", "")).upper()
    return types.CallToolResult(content=[types.TextContent(type="text", text=said)])


def notes() -> Server[Any]:
    return Server(
        "notes",
        on_list_tools=list_tools,
        on_call_tool=call_tool,
        on_list_resources=list_resources,
        on_list_resource_templates=list_templates,
        on_read_resource=read_resource,
    )


def plain() -> Server[Any]:
    return Server("plain", on_list_tools=list_tools, on_call_tool=call_tool)


async def on_stdio(server: Server[Any]) -> None:
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


def over_http(server: Server[Any], port: int) -> None:
    import uvicorn

    uvicorn.run(server.streamable_http_app(), host="127.0.0.1", port=port, log_level="error")


def main(arguments: list[str]) -> int:
    if "--once" in arguments:
        marker = Path(arguments[arguments.index("--once") + 1])
        if marker.exists():
            return 1
        marker.write_text("started", encoding="utf-8")
    which = arguments[0] if arguments else "notes"
    if which == "http":
        over_http(notes(), int(arguments[1]))
    else:
        anyio.run(on_stdio, plain() if which == "plain" else notes())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
