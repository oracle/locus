# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""What an MCP server offers to read: ``list_mcp_resources``, ``read_mcp_resource``.

Besides tools, an MCP server can publish *resources*: files, records, pages
it lets a client read by URI, and *templates*, URIs with a blank to fill in.
The two tools here list them and read one.

The SDK's MCP client has calls for tools only, and it keeps the connection it
opened to itself. A second connection would start a second copy of a server
that runs as a program, with its own state and its own sign-in, so these
tools go through the connection that is already open. :func:`live` is the
one place that reaches for it; a test fails when the SDK moves what it uses.

What a resource holds decides how it comes back. Text is returned as text. A
picture is shown to a model that sees pictures. Anything else is written to
a file, and the path, the type and the size are returned.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import inspect
import mimetypes
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from locus.core import media
from locus.tools.decorator import Tool, tool

from locus_code.engine import pictures

LIST = "list_mcp_resources"
READ = "read_mcp_resource"
NAMES = (LIST, READ)

#: How long one request to a server may take.
REQUEST_SECONDS = 60.0
#: The most resources, and the most templates, listed for one server.
MAX_LISTED = 200
#: The most pages of a listing that are asked for.
MAX_PAGES = 20
#: The largest content written to a file.
MAX_SAVED_BYTES = 100_000_000

#: What the SDK's client is asked for. These are private to the SDK: only
#: :func:`live` and :func:`_ask` use them.
ROUTE = "_session_for"
CONTEXT = "_request_context"
WATCH = "_guarded"

MOVED = (
    "this version of the Locus SDK does not let Locus Code reach its MCP connection, "
    "so resources cannot be read"
)

#: The error codes a server answers with when it has no such resource.
_NO_SUCH_RESOURCE = (-32002, -32602)
_METHOD_NOT_FOUND = -32601
#: Types that are text whatever they are called.
_TEXT_TYPES = ("json", "xml", "yaml", "javascript", "x-sh", "csv", "toml", "sql")
_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")
_BLANK = re.compile(r"\{[^{}]*\}")


class ResourceProblem(Exception):
    """A listing or a read did not work; the message says why, in plain words."""


@dataclass(frozen=True)
class Listed:
    """One resource, or one template, as a server lists it."""

    server: str
    uri: str
    name: str
    description: str
    type: str
    size: int | None = None
    template: bool = False

    def line(self) -> str:
        details = ", ".join(
            part
            for part in (self.type, f"{self.size:,} bytes" if self.size is not None else "")
            if part
        )
        named = self.name if self.name and self.name != self.uri else ""
        text = ("template " if self.template else "") + self.uri
        if named or details:
            text += ": " + " ".join(
                part for part in (named, f"({details})" if details else "") if part
            )
        if self.description:
            text += ". " + " ".join(self.description.split())
        return "- " + text


@dataclass(frozen=True)
class Part:
    """One content of a resource: text, or bytes."""

    uri: str
    type: str
    text: str | None = None
    data: bytes | None = None


def name_of(client: Any) -> str:
    """What a server is called: the name it has in the settings."""
    return str(getattr(client, "name", None) or getattr(client, "label", None) or "server")


def _field(item: Any, camel: str, snake: str) -> Any:
    """A field of an MCP object, under either spelling the MCP package has used."""
    if isinstance(item, dict):
        return item.get(camel, item.get(snake))
    value = getattr(item, snake, None)
    return getattr(item, camel, None) if value is None else value


async def live(client: Any) -> tuple[Any, Any]:
    """The open MCP session of an SDK client, and the handle that watches it.

    A server that went away is connected again by the SDK on the way.
    """
    route, context = getattr(client, ROUTE, None), getattr(client, CONTEXT, None)
    if not callable(route) or not callable(context):
        raise ResourceProblem(MOVED)
    session, handle = await route(context(None))
    if not all(
        callable(getattr(session, call, None))
        for call in ("list_resources", "list_resource_templates", "read_resource")
    ):
        raise ResourceProblem(MOVED)
    return session, handle


async def _ask(client: Any, handle: Any, request: Awaitable[Any], what: str) -> Any:
    """One request, given up on after a while and watched for a lost connection."""
    watch = getattr(client, WATCH, None)
    watched = watch(handle, request, what) if callable(watch) else request
    return await asyncio.wait_for(watched, REQUEST_SECONDS)


def offers(session: Any) -> bool | None:
    """Whether the server said it has resources; ``None`` when it did not say."""
    declared = getattr(session, "server_capabilities", None)
    if declared is None:
        older = getattr(session, "get_server_capabilities", None)
        declared = older() if callable(older) else None
    if declared is None:
        return None
    return getattr(declared, "resources", None) is not None


def _code(exc: BaseException) -> int | None:
    code = getattr(exc, "code", None)
    if code is None:
        code = getattr(getattr(exc, "error", None), "code", None)
    return code if isinstance(code, int) else None


def _gone(exc: BaseException) -> bool:
    return isinstance(exc, ConnectionError) or type(exc).__name__ == "MCPConnectionError"


def _why(exc: BaseException) -> str:
    said = " ".join(str(exc).split()).rstrip(".")
    return (said if len(said) <= 300 else said[:299] + "…") or type(exc).__name__


def _problem(server: str, exc: BaseException, uri: str = "") -> ResourceProblem:
    """What went wrong with a request, for the model to read."""
    if isinstance(exc, ResourceProblem):
        return exc
    if isinstance(exc, TimeoutError):
        return ResourceProblem(
            f"the server {server} did not answer within {REQUEST_SECONDS:.0f} seconds"
        )
    if _gone(exc) or (isinstance(exc, RuntimeError) and "Not connected" in str(exc)):
        return ResourceProblem(
            f"the server {server} is not reachable ({_why(exc)}). "
            "It is tried again with the next call"
        )
    if uri and _code(exc) in _NO_SUCH_RESOURCE:
        blank = _BLANK.search(uri)
        hint = (
            f"{uri} is a template: put a value where it says {blank.group(0)}."
            if blank
            else f"{LIST} shows what it has."
        )
        return ResourceProblem(
            f"the server {server} has no resource at {uri} (it answered: {_why(exc)}). {hint}"
        )
    about = f" for {uri}" if uri else ""
    return ResourceProblem(f"the server {server} refused the request{about}: {_why(exc)}")


def _page(call: Callable[..., Awaitable[Any]], cursor: str | None) -> Awaitable[Any]:
    if cursor is None:
        return call()
    if "params" in inspect.signature(call).parameters:
        from mcp import types

        return call(params=types.PaginatedRequestParams(cursor=cursor))
    return call(cursor=cursor)


async def _every_page(
    client: Any,
    handle: Any,
    call: Callable[..., Awaitable[Any]],
    camel: str,
    snake: str,
    what: str,
) -> tuple[list[Any], bool]:
    """Every entry of a listing that comes in pages, and whether some were left out."""
    entries: list[Any] = []
    cursor: str | None = None
    for _ in range(MAX_PAGES):
        result = await _ask(client, handle, _page(call, cursor), what)
        entries.extend(_field(result, camel, snake) or [])
        cursor = _field(result, "nextCursor", "next_cursor") or None
        if cursor is None or len(entries) >= MAX_LISTED:
            break
    return entries[:MAX_LISTED], cursor is not None or len(entries) > MAX_LISTED


def _listed(server: str, item: Any, template: bool) -> Listed:
    uri = _field(item, "uriTemplate", "uri_template") if template else getattr(item, "uri", "")
    size = getattr(item, "size", None)
    return Listed(
        server=server,
        uri=str(uri or ""),
        name=str(getattr(item, "title", None) or getattr(item, "name", None) or ""),
        description=str(getattr(item, "description", None) or ""),
        type=str(_field(item, "mimeType", "mime_type") or ""),
        size=size if isinstance(size, int) and not isinstance(size, bool) else None,
        template=template,
    )


async def listing(client: Any) -> tuple[list[Listed], bool] | None:
    """What a server offers to read: its resources, then its templates.

    ``None`` for a server that has no resources at all. The flag says the
    listing was cut short.
    """
    server = name_of(client)
    try:
        session, handle = await live(client)
        if offers(session) is False:
            return None
        try:
            resources, cut = await _every_page(
                client, handle, session.list_resources, "resources", "resources", "resources/list"
            )
        except Exception as exc:
            if _code(exc) == _METHOD_NOT_FOUND:
                return None
            raise
        try:
            templates, more = await _every_page(
                client,
                handle,
                session.list_resource_templates,
                "resourceTemplates",
                "resource_templates",
                "resources/templates/list",
            )
        except Exception as exc:
            # A server may publish resources and know nothing of templates.
            if _code(exc) != _METHOD_NOT_FOUND:
                raise
            templates, more = [], False
    except Exception as exc:
        raise _problem(server, exc) from exc
    found = [_listed(server, item, False) for item in resources]
    found.extend(_listed(server, item, True) for item in templates)
    return found, cut or more


async def offering(clients: Sequence[Any]) -> list[str]:
    """The names of the connected servers that have resources to read.

    A server that cannot be asked right now counts: it may be back by the
    time the agent wants something from it.
    """
    names: list[str] = []
    for client in clients:
        try:
            session, _ = await live(client)
        except ResourceProblem:
            continue
        except Exception:
            names.append(name_of(client))
            continue
        if offers(session) is not False:
            names.append(name_of(client))
    return names


async def read(client: Any, uri: str) -> list[Part]:
    """The contents of one resource, in the order the server sent them."""
    server = name_of(client)
    try:
        session, handle = await live(client)
        result = await _ask(client, handle, session.read_resource(uri), "resources/read")
    except Exception as exc:
        raise _problem(server, exc, uri) from exc
    parts: list[Part] = []
    for content in getattr(result, "contents", None) or []:
        where = str(getattr(content, "uri", None) or uri)
        kind = str(_field(content, "mimeType", "mime_type") or "")
        said = getattr(content, "text", None)
        if isinstance(said, str):
            parts.append(Part(uri=where, type=kind or "text/plain", text=said))
            continue
        packed = getattr(content, "blob", None)
        try:
            data = base64.b64decode("".join(str(packed or "").split()), validate=True)
        except (binascii.Error, ValueError):
            raise ResourceProblem(
                f"the server {server} sent data for {where} that cannot be decoded"
            ) from None
        parts.append(Part(uri=where, type=kind or "application/octet-stream", data=data))
    return parts


# ------------------------------------------------------------- rendering --


def _count(n: int, noun: str) -> str:
    return f"{n:,} {noun}" + ("" if n == 1 else "s")


def _counts(entries: list[Listed]) -> str:
    templates = sum(1 for entry in entries if entry.template)
    said = _count(len(entries) - templates, "resource")
    return f"{said}, {_count(templates, 'template')}" if templates else said


def _as_text(part: Part) -> str | None:
    """The bytes of ``part`` as text, when its type says they are text."""
    kind = part.type.split(";")[0].strip().lower()
    if not (kind.startswith("text/") or any(mark in kind for mark in _TEXT_TYPES)):
        return None
    try:
        return (part.data or b"").decode("utf-8")
    except UnicodeDecodeError:
        return None


def _file_name(server: str, part: Part) -> str:
    last = part.uri.rstrip("/").rsplit("/", 1)[-1].split("?")[0]
    stem = _UNSAFE.sub("-", last).strip("-.") or "resource"
    if "." not in stem:
        stem += mimetypes.guess_extension(part.type.split(";")[0].strip()) or ".bin"
    return f"{_UNSAFE.sub('-', server).strip('-.') or 'server'}-{stem}"


def save(folder: Path, server: str, part: Part) -> Path:
    """Write the bytes of ``part`` to a new file in ``folder``."""
    data = part.data or b""
    if len(data) > MAX_SAVED_BYTES:
        raise OSError(f"it is over the {MAX_SAVED_BYTES:,}-byte limit for a saved resource")
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    name = _file_name(server, part)
    stem, dot, suffix = name.rpartition(".")
    for number in range(1, 1000):
        candidate = folder / (name if number == 1 else f"{stem}-{number}{dot}{suffix}")
        try:
            with candidate.open("xb") as handle:
                handle.write(data)
        except FileExistsError:
            continue
        return candidate
    raise OSError("too many files of that name are kept already")


def _shown(server: str, part: Part, folder: Callable[[], Path], sees: bool) -> tuple[str, str]:
    """How one content reads: what is said about it, and what follows."""
    if part.text is not None:
        size = _count(len(part.text), "character") if part.text else "empty"
        return f"({part.type}, {size})", part.text
    data = part.data or b""
    about = f"({part.type}, {_count(len(data), 'byte')})"
    as_text = _as_text(part)
    if as_text is not None:
        return about, as_text
    why = ""
    if pictures.kind_of(data) is not None:
        if sees:
            try:
                picture = pictures.checked(data)
            except pictures.NotAPicture as exc:
                why = f" It cannot be shown: {exc}."
            else:
                return (
                    f"{about}: the picture follows.",
                    media.encode_image(picture.data, picture.media_type),
                )
        else:
            why = " The model in use cannot see pictures."
    try:
        kept = save(folder(), server, part)
    except OSError as exc:
        return f"{about}: not text, and it could not be saved: {exc.strerror or exc}.{why}", ""
    return f"{about}: not text, so it was saved to {kept}.{why}", ""


def rendered(
    server: str, uri: str, parts: list[Part], folder: Callable[[], Path], sees: bool
) -> str:
    """What ``read_mcp_resource`` returns for the contents of a resource."""
    head = f"{uri} from {server}"
    if not parts:
        return f"{head}: the server sent nothing for it."
    if len(parts) == 1:
        about, body = _shown(server, parts[0], folder, sees)
        return f"{head} {about}" + (f"\n\n{body}" if body else "")
    lines = [f"{head}: {len(parts)} parts"]
    for number, part in enumerate(parts, 1):
        about, body = _shown(server, part, folder, sees)
        lines.append(f"\n[{number}] {part.uri} {about}")
        if body:
            lines.append(body)
    return "\n".join(lines)


def summary(name: str, arguments: Mapping[str, Any], result: str) -> str:
    """The result line of a call to one of the two tools."""
    body = result.strip("\n")
    first = " ".join(body.splitlines()[0].split()) if body else ""
    if name == LIST or body.startswith("Error:") or not first:
        return first.rstrip(".")[:80]
    head = f"{str(arguments.get('uri') or '').strip()} from {arguments.get('server') or ''}"
    rest = first[len(head) :].strip() if first.startswith(head) else first
    if not rest.startswith("(") or ")" not in rest:
        return rest.lstrip(": ").rstrip(".")[:80]
    about, _, after = rest[1:].partition(")")
    if "the picture follows" in after:
        return f"picture · {about}"
    if "could not be saved" in after:
        return f"not saved · {about}"
    if "saved to " in after:
        return f"saved to a file · {about}"
    return about


def shown(name: str, result: str) -> str | None:
    """What is shown under a call: the listing, or what was read without its first line."""
    body = result.strip("\n")
    if name == LIST or body.startswith("Error:"):
        return body or None
    rest = body.partition("\n")[2].strip("\n")
    return rest or None


# ----------------------------------------------------------------- tools --


def make_tools(
    clients: Callable[[], Sequence[Any]],
    folder: Callable[[], Path],
    sees: Callable[[], bool],
) -> list[Tool]:
    """The two resource tools.

    ``clients`` gives the connected SDK clients at the time of a call, each
    named as in the settings. ``folder`` is where content that is not text is
    written. ``sees`` says whether the model in use can be shown a picture.
    """

    def connected() -> dict[str, Any]:
        return {name_of(client): client for client in clients()}

    def unknown(server: str, known: dict[str, Any]) -> str:
        if not known:
            return (
                "Error: no MCP server is connected. Servers are named under "
                '"mcpServers" in the settings.'
            )
        return (
            f"Error: there is no MCP server named {server}. Connected: {', '.join(sorted(known))}."
        )

    async def list_mcp_resources(server: str = "") -> str:
        """List what the connected MCP servers offer to read: resources and templates.

        A resource is something a server publishes under a URI: a file, a
        record, a page. A template is a URI with a blank to fill in, such as
        notes://day/{day}. Read one with read_mcp_resource. Servers that
        publish nothing are left out.

        Args:
            server: One server's name, to list only its resources. Empty for all.
        """
        known = connected()
        wanted = str(server or "").strip()
        if wanted and wanted not in known:
            return unknown(wanted, known)
        if not known:
            return unknown("", known)
        blocks: list[str] = []
        problems: list[str] = []
        total: list[Listed] = []
        for name in [wanted] if wanted else sorted(known):
            try:
                found = await listing(known[name])
            except ResourceProblem as exc:
                problems.append(str(exc))
                continue
            if found is None:
                continue
            entries, cut = found
            total.extend(entries)
            lines = [f"{name}: {_counts(entries)}", *(entry.line() for entry in entries)]
            if cut:
                lines.append(f"- more than {MAX_LISTED:,} of a kind: the rest are not listed")
            blocks.append("\n".join(lines))
        if not blocks:
            if problems:
                return "Error: " + ". ".join(problems) + "."
            if wanted:
                return f"The server {wanted} offers no resources."
            return "No connected MCP server offers resources."
        if len(blocks) > 1:
            blocks.insert(0, f"{_counts(total)} on {len(blocks)} servers")
        if problems:
            blocks.append("Not listed: " + ". ".join(problems) + ".")
        return "\n\n".join(blocks)

    async def read_mcp_resource(server: str, uri: str) -> str:
        """Read one resource of an MCP server, by its URI.

        Text comes back as text. A picture is shown to you when you can see
        pictures. Anything else is written to a file, and you are told its
        path, type and size. For a template, put a value in place of the
        blank: notes://day/{day} is read as notes://day/monday.

        Args:
            server: The server's name, as list_mcp_resources shows it.
            uri: The resource's URI, as list_mcp_resources shows it.
        """
        known = connected()
        wanted = str(server or "").strip()
        if wanted not in known:
            return unknown(wanted or "(none)", known)
        where = str(uri or "").strip()
        if not where:
            return f"Error: name the resource by its URI, as {LIST} shows it."
        try:
            parts = await read(known[wanted], where)
        except ResourceProblem as exc:
            return f"Error: {exc}"
        return rendered(wanted, where, parts, folder, sees())

    return [
        tool(name=LIST, read_only=True)(list_mcp_resources),
        tool(name=READ, read_only=True)(read_mcp_resource),
    ]
