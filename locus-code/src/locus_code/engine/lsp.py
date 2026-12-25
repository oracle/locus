# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Code intelligence from language servers: the ``lsp`` tool.

A language server knows what a text search cannot: where a name is defined,
every place it is used, its type, and what the type checker says about a
file. This module speaks the Language Server Protocol to the servers
installed on the machine and offers their answers as one tool.

A server is started on first use, in the project directory, and kept for the
session. Which server serves a language::

    "lsp": {"python": {"command": ["pylsp"]}}     a server of your choice
    "lsp": false                                   no language servers

Without settings, the first of the usual servers found on ``PATH`` is used
for each language. A language with no server installed is simply not offered.

Starting a server runs a program on the project, and some servers run the
project's own build scripts or plugins. So the first call for a language
asks the person, in every mode but auto.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from locus.tools import tool

from locus_code.engine import inproject, onpath
from locus_code.engine.winpaths import uri_path

if TYPE_CHECKING:
    from locus.tools.decorator import Tool

    from locus_code.engine.settings import Settings

#: The usual servers of each language, in order of preference.
DEFAULT_SERVERS: dict[str, tuple[tuple[str, ...], ...]] = {
    "python": (
        ("pyright-langserver", "--stdio"),
        ("basedpyright-langserver", "--stdio"),
        ("pylsp",),
        ("jedi-language-server",),
    ),
    "typescript": (("typescript-language-server", "--stdio"), ("vtsls", "--stdio")),
    "go": (("gopls",),),
    "rust": (("rust-analyzer",),),
    "c": (("clangd",),),
}

SUFFIXES: dict[str, tuple[str, ...]] = {
    "python": (".py", ".pyi"),
    "typescript": (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts"),
    "go": (".go",),
    "rust": (".rs",),
    "c": (".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".hh"),
}

#: The ``languageId`` a server expects for a file, when it is not the language's name.
_LANGUAGE_IDS = {
    ".tsx": "typescriptreact",
    ".jsx": "javascriptreact",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".cc": "cpp",
    ".cpp": "cpp",
    ".cxx": "cpp",
    ".hpp": "cpp",
    ".hh": "cpp",
}

OPERATIONS = ("definition", "references", "hover", "symbols", "workspace_symbols", "diagnostics")

START_SECONDS = 30.0
REQUEST_SECONDS = 30.0
#: How long ``diagnostics`` waits for the server to report on a file.
DIAGNOSTIC_SECONDS = 15.0
MAX_LOCATIONS = 60
MAX_SYMBOLS = 300
MAX_DIAGNOSTICS = 100
HOVER_CHARS = 4_000
#: A file larger than this is not sent to a server.
MAX_FILE_BYTES = 2_000_000

_KINDS = (
    "", "file", "module", "namespace", "package", "class", "method", "property", "field",
    "constructor", "enum", "interface", "function", "variable", "constant", "string", "number",
    "boolean", "array", "object", "key", "null", "enum member", "struct", "event", "operator",
    "type parameter",
)  # fmt: skip
_SEVERITIES = ("", "error", "warning", "info", "hint")


class LspError(Exception):
    """A language server could not be started, or did not answer."""


@dataclass(frozen=True)
class ServerSpec:
    """The server that serves one language."""

    language: str
    command: tuple[str, ...]


def find_servers(
    settings: Settings,
    which: Callable[[str], str | None] | None = None,
    *,
    project: str | os.PathLike[str] | None = None,
) -> dict[str, ServerSpec]:
    """The language servers this machine has, by language.

    A server named without a folder is one installed on ``PATH`` outside
    ``project``, the folder the session works in (left out: the folder the
    engine was started in). A command the settings spell out with its folder
    is taken as written.
    """
    configured = settings.lsp
    if configured.get("enabled") is False:
        return {}
    if which is None:
        outside = None if project is None else onpath.project(project)

        def which(name: str) -> str | None:
            if onpath.names_folder(name):
                return shutil.which(name)
            return onpath.find(name, outside=outside)

    found: dict[str, ServerSpec] = {}
    for language, candidates in DEFAULT_SERVERS.items():
        chosen = configured.get(language)
        if chosen is False:
            continue
        named = chosen.get("command") if isinstance(chosen, dict) else None
        if isinstance(named, list) and named and all(isinstance(part, str) for part in named):
            candidates = (tuple(named),)
        for command in candidates:
            if which(command[0]):
                found[language] = ServerSpec(language, tuple(command))
                break
    return found


def language_of(path: str) -> str | None:
    suffix = Path(path).suffix.lower()
    return next((lang for lang, suffixes in SUFFIXES.items() if suffix in suffixes), None)


def _path_of(uri: str) -> str:
    return uri_path(uri) if uri.startswith("file:") else uri


# ------------------------------------------------------------------- client --


class Client:
    """One running language server, spoken to over its standard input and output."""

    def __init__(self, spec: ServerSpec, root: Path, env: Mapping[str, str]) -> None:
        self.spec = spec
        self.root = root
        self._env = dict(env)
        self._proc: asyncio.subprocess.Process | None = None
        self._reader: asyncio.Task[None] | None = None
        self._next_id = 0
        self._waiting: dict[int, asyncio.Future[Any]] = {}
        #: What was last sent of each open file: its version and its text.
        self._open: dict[str, tuple[int, str]] = {}
        self.diagnostics: dict[str, list[dict[str, Any]]] = {}
        self._reported: dict[str, asyncio.Event] = {}

    async def start(self) -> None:
        # Started by the path it is found at: Windows adds ``.exe`` to a bare name
        # and nothing else, and a server that npm installed is a ``.cmd``. And
        # found outside the project: a server is a program run on the project,
        # not one the project brings.
        named = self.spec.command[0]
        if onpath.names_folder(named):
            # The settings say which file: that one, as it is written.
            program = shutil.which(named, path=self._env.get("PATH")) or named
        else:
            outside = onpath.project(self.root)
            found = onpath.find(named, outside=outside, environ=self._env)
            if found is None:
                missing = onpath.missing(named, outside=outside, environ=self._env)
                raise LspError(f"{named} could not be started: {missing}")
            program = found
        try:
            self._proc = await asyncio.create_subprocess_exec(
                program,
                *self.spec.command[1:],
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                cwd=str(self.root),
                env=self._env,
            )
        except OSError as exc:
            raise LspError(f"{self.spec.command[0]} could not be started: {exc}") from exc
        self._reader = asyncio.get_running_loop().create_task(self._read())
        folder = {"uri": self.root.as_uri(), "name": self.root.name}
        await self.request(
            "initialize",
            {
                "processId": os.getpid(),
                "rootUri": self.root.as_uri(),
                "rootPath": str(self.root),
                "workspaceFolders": [folder],
                "clientInfo": {"name": "locus-code"},
                "capabilities": {
                    "textDocument": {
                        "synchronization": {"didSave": False},
                        "definition": {"linkSupport": True},
                        "references": {},
                        "hover": {"contentFormat": ["plaintext", "markdown"]},
                        "documentSymbol": {"hierarchicalDocumentSymbolSupport": True},
                        "publishDiagnostics": {"versionSupport": True},
                    },
                    # Not ``workspaceFolders``: a server told the client follows
                    # folder changes waits for one before it answers anything
                    # (pyright does). The folder is given above, once.
                    "workspace": {"symbol": {}, "configuration": True},
                },
            },
            timeout=START_SECONDS,
        )
        self.notify("initialized", {})

    @property
    def alive(self) -> bool:
        """Whether the server runs and is still being listened to."""
        if self._proc is None or self._proc.returncode is not None:
            return False
        return self._reader is not None and not self._reader.done()

    # ---------------------------------------------------------- the wire --

    def _send(self, message: dict[str, Any]) -> None:
        proc = self._proc
        if proc is None or proc.stdin is None or not self.alive:
            # Its output has ended, or it has exited: nothing sent now would
            # be answered, and the caller would wait out the whole time limit.
            raise LspError(f"{self.spec.command[0]} is not running")
        body = json.dumps({"jsonrpc": "2.0", **message}).encode("utf-8")
        proc.stdin.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)

    def notify(self, method: str, params: Any) -> None:
        self._send({"method": method, "params": params})

    async def request(self, method: str, params: Any, timeout: float | None = None) -> Any:
        timeout = REQUEST_SECONDS if timeout is None else timeout
        self._next_id += 1
        number = self._next_id
        answer: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._waiting[number] = answer
        try:
            self._send({"id": number, "method": method, "params": params})
            return await asyncio.wait_for(answer, timeout)
        except TimeoutError as exc:
            raise LspError(
                f"{self.spec.command[0]} did not answer {method} in {timeout:.0f} s"
            ) from exc
        finally:
            self._waiting.pop(number, None)

    async def _read(self) -> None:
        proc = self._proc
        assert proc is not None and proc.stdout is not None
        reader = proc.stdout
        try:
            while True:
                length = 0
                while True:
                    line = await reader.readline()
                    if not line:
                        return
                    header = line.decode("ascii", errors="replace").strip()
                    if not header:
                        break
                    name, _, value = header.partition(":")
                    if name.lower() == "content-length":
                        length = int(value.strip() or 0)
                body = await reader.readexactly(length)
                with contextlib.suppress(ValueError):
                    message = json.loads(body)
                    if isinstance(message, dict):
                        self._dispatch(message)
        except (asyncio.IncompleteReadError, ConnectionError, ValueError):
            return
        finally:
            gone = LspError(f"{self.spec.command[0]} stopped")
            for answer in self._waiting.values():
                if not answer.done():
                    answer.set_exception(gone)

    def _dispatch(self, message: dict[str, Any]) -> None:
        method = message.get("method")
        number = message.get("id")
        if method is None:
            answer = self._waiting.get(number) if isinstance(number, int) else None
            if answer is None or answer.done():
                return
            error = message.get("error")
            if error:
                text = error.get("message") if isinstance(error, dict) else str(error)
                answer.set_exception(LspError(str(text)))
            else:
                answer.set_result(message.get("result"))
            return
        params = message.get("params") or {}
        if number is None:
            if method == "textDocument/publishDiagnostics" and isinstance(params, dict):
                uri = str(params.get("uri", ""))
                found = params.get("diagnostics")
                self.diagnostics[uri] = found if isinstance(found, list) else []
                self._reported.setdefault(uri, asyncio.Event()).set()
            return
        # The server asks the client something: answer what a client without an
        # editor can, so it does not wait.
        result: Any = None
        if method == "workspace/configuration" and isinstance(params, dict):
            result = [None for _ in params.get("items") or []]
        elif method == "workspace/workspaceFolders":
            result = [{"uri": self.root.as_uri(), "name": self.root.name}]
        with contextlib.suppress(LspError):
            self._send({"id": number, "result": result})

    # ------------------------------------------------------------- files --

    def sync(self, path: Path) -> str:
        """Tell the server what ``path`` holds now. Returns its address."""
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                raise LspError(f"{path.name} is too large for the language server")
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise LspError(f"{path}: {exc.strerror or exc}") from exc
        uri = path.as_uri()
        known = self._open.get(uri)
        if known is None:
            suffix = path.suffix.lower()
            self._open[uri] = (1, text)
            self._reported.setdefault(uri, asyncio.Event()).clear()
            self.notify(
                "textDocument/didOpen",
                {
                    "textDocument": {
                        "uri": uri,
                        "languageId": _LANGUAGE_IDS.get(suffix, self.spec.language),
                        "version": 1,
                        "text": text,
                    }
                },
            )
        elif known[1] != text:
            version = known[0] + 1
            self._open[uri] = (version, text)
            self._reported.setdefault(uri, asyncio.Event()).clear()
            self.notify(
                "textDocument/didChange",
                {
                    "textDocument": {"uri": uri, "version": version},
                    "contentChanges": [{"text": text}],
                },
            )
        return uri

    async def reported(self, uri: str, seconds: float) -> list[dict[str, Any]] | None:
        """The server's diagnostics for ``uri``, or ``None`` when it has not reported in time."""
        event = self._reported.setdefault(uri, asyncio.Event())
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(event.wait(), seconds)
        return self.diagnostics.get(uri) if event.is_set() else None

    async def close(self) -> None:
        proc = self._proc
        if proc is None:
            return
        if proc.returncode is None:
            asked = False
            with contextlib.suppress(Exception):
                await self.request("shutdown", None, timeout=2.0)
                self.notify("exit", None)
                asked = True
            if asked:
                # It was told to leave: give it a moment to do so.
                with contextlib.suppress(TimeoutError, ProcessLookupError):
                    await asyncio.wait_for(proc.wait(), 2.0)
            if proc.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    proc.kill()
                # Until it is collected it is still a process of this session.
                with contextlib.suppress(TimeoutError, ProcessLookupError):
                    await asyncio.wait_for(proc.wait(), 2.0)
        if self._reader is not None:
            self._reader.cancel()


# ------------------------------------------------------------------ servers --


class Servers:
    """The language servers of one session: found at the start, started on first use."""

    def __init__(self, root: Path, specs: dict[str, ServerSpec], env: Mapping[str, str]) -> None:
        self.root = root
        self.specs = specs
        self._env = env
        self._clients: dict[str, Client] = {}
        self._starting = asyncio.Lock()

    @property
    def languages(self) -> list[str]:
        return sorted(self.specs)

    def running(self, language: str | None) -> bool:
        client = self._clients.get(language or "")
        return client is not None and client.alive

    def language_for(self, path: str) -> str | None:
        """The language whose server answers for ``path`` (or, with no path, the only one)."""
        if path:
            language = language_of(path)
            return language if language in self.specs else None
        return self.languages[0] if len(self.specs) == 1 else None

    async def client(self, language: str) -> Client:
        async with self._starting:
            client = self._clients.get(language)
            if client is not None and client.alive:
                return client
            if client is not None:
                # It stopped, or stopped being readable: make sure nothing of
                # it is left running before another takes its place.
                del self._clients[language]
                with contextlib.suppress(Exception):
                    await client.close()
            client = Client(self.specs[language], self.root, self._env)
            try:
                await client.start()
            except LspError:
                await client.close()
                raise
            self._clients[language] = client
            return client

    async def close(self) -> None:
        clients, self._clients = list(self._clients.values()), {}
        for client in clients:
            with contextlib.suppress(Exception):
                await client.close()


# --------------------------------------------------------------------- tool --


def _shown(path: str, root: Path) -> str:
    with contextlib.suppress(ValueError):
        return Path(path).resolve().relative_to(root.resolve()).as_posix()
    return path


def _line_of(path: str, number: int, cache: dict[str, list[str]]) -> str:
    """Line ``number`` (from 0) of ``path``, for showing next to a location."""
    lines = cache.get(path)
    if lines is None:
        try:
            # A server names the file. No line is shown from where the sign-ins are.
            held = inproject.holds_sign_ins(Path(path))
            lines = (
                []
                if held
                else Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
            )
        except (OSError, ValueError):
            lines = []
        cache[path] = lines
    return lines[number].strip()[:160] if 0 <= number < len(lines) else ""


def _locations(found: Any) -> list[tuple[str, int]]:
    """``(path, line from 0)`` of each location in a definition or references answer."""
    items = found if isinstance(found, list) else [found] if isinstance(found, dict) else []
    out: list[tuple[str, int]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        uri = item.get("uri") or item.get("targetUri")
        span = item.get("range") or item.get("targetSelectionRange") or item.get("targetRange")
        if isinstance(uri, str) and isinstance(span, dict):
            place = (_path_of(uri), int(span.get("start", {}).get("line", 0)))
            if place not in out:
                out.append(place)
    return out


def _listed(places: list[tuple[str, int]], root: Path, what: str) -> str:
    if not places:
        return f"No {what} found."
    cache: dict[str, list[str]] = {}
    lines = []
    for path, line in places[:MAX_LOCATIONS]:
        where, text = f"{_shown(path, root)}:{line + 1}", _line_of(path, line, cache)
        # The line as it is written: a ``def`` or a ``class`` ends in a colon.
        lines.append(f"{where}: {text}" if text else where)
    more = len(places) - len(lines)
    head = f"{len(places)} {what}{'' if len(places) == 1 else 's'}"
    return "\n".join([head + (f" (the first {len(lines)} shown):" if more > 0 else ":"), *lines])


def _hover_text(found: Any) -> str:
    contents = found.get("contents") if isinstance(found, dict) else None
    parts = contents if isinstance(contents, list) else [contents]
    texts = []
    for part in parts:
        if isinstance(part, str):
            texts.append(part)
        elif isinstance(part, dict) and isinstance(part.get("value"), str):
            texts.append(part["value"])
    text = "\n".join(t.strip() for t in texts if t.strip())
    return text[:HOVER_CHARS] or "The server has nothing to say about that position."


def _outline(found: Any, root: Path, *, across: bool = False) -> str:
    """Symbols as an outline: with ``across``, each says which file of the project it is in."""
    lines: list[str] = []

    def walk(items: Any, depth: int) -> None:
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict) or len(lines) >= MAX_SYMBOLS:
                continue
            kind = item.get("kind")
            word = _KINDS[kind] if isinstance(kind, int) and 0 < kind < len(_KINDS) else "symbol"
            placed = item.get("location")
            location: dict[str, Any] = placed if isinstance(placed, dict) else {}
            span = item.get("selectionRange") or item.get("range") or location.get("range") or {}
            line = int(span.get("start", {}).get("line", 0)) + 1
            where = f"line {line}"
            if location.get("uri") and across:
                where = f"{_shown(_path_of(str(location['uri'])), root)}:{line}"
            lines.append(f"{'  ' * depth}{word} {item.get('name', '?')}  ({where})")
            walk(item.get("children"), depth + 1)

    walk(found, 0)
    return "\n".join(lines) if lines else "No symbols found."


def _diagnosed(found: list[dict[str, Any]], shown: str) -> str:
    if not found:
        return f"No problems reported in {shown}."
    lines = []
    ordered = sorted(found, key=lambda d: (d.get("severity") or 9, _start(d)))
    for item in ordered[:MAX_DIAGNOSTICS]:
        line, column = _start(item)
        severity = item.get("severity")
        level = _SEVERITIES[severity] if isinstance(severity, int) and 0 < severity < 5 else "note"
        source = " ".join(str(item[k]) for k in ("source", "code") if item.get(k))
        message = " ".join(str(item.get("message", "")).split())
        lines.append(
            f"{shown}:{line + 1}:{column + 1} {level}: {message}"
            + (f" [{source}]" if source else "")
        )
    more = len(found) - len(lines)
    head = f"{len(found)} problem{'' if len(found) == 1 else 's'} in {shown}"
    return "\n".join([head + (f" (the first {len(lines)} shown):" if more > 0 else ":"), *lines])


def _start(item: dict[str, Any]) -> tuple[int, int]:
    start = (item.get("range") or {}).get("start") or {}
    return int(start.get("line", 0)), int(start.get("character", 0))


def _column(text: str, line: int, symbol: str, character: int) -> int | str:
    """The column (from 0) the call points at, or why it cannot be told."""
    lines = text.splitlines()
    if not 1 <= line <= len(lines):
        return f"Error: line {line} is not in the file (it has {len(lines)} lines)."
    row = lines[line - 1]
    if symbol:
        at = row.find(symbol)
        if at < 0:
            return f"Error: `{symbol}` is not on line {line}, which reads: {row.strip()[:160]}"
        return at
    if character > 0:
        return min(character - 1, len(row))
    return len(row) - len(row.lstrip())


def make_tool(servers: Servers, cwd: Path) -> Tool:
    """The ``lsp`` tool over the session's language servers."""
    languages = ", ".join(servers.languages)

    async def lsp(
        operation: str,
        path: str = "",
        line: int = 0,
        symbol: str = "",
        character: int = 0,
        query: str = "",
    ) -> str:
        """Ask a language server about the code.

        Args:
            operation: One of: definition (where the name at a position is defined),
                references (every use of it), hover (its type and documentation),
                symbols (the outline of a file), workspace_symbols (names matching
                `query` across the project), diagnostics (the errors and warnings
                the server reports for a file).
            path: The file. Needed by every operation but workspace_symbols.
            line: The line of the name, counted from 1. For definition, references, hover.
            symbol: The name on that line to point at. Easier than counting columns.
            character: The column, counted from 1, when `symbol` is not given.
            query: What to search for, for workspace_symbols.
        """
        if operation not in OPERATIONS:
            return f"Error: operation is one of {', '.join(OPERATIONS)}."
        language = servers.language_for(path)
        if language is None:
            if not path:
                return f"Error: give the path of a file, to tell which server to ask ({languages})."
            return f"Error: no language server serves {path} (there is one for: {languages})."
        try:
            # Read and handed to a server: a file of the project, as for the read tools.
            target = inproject.readable(path, cwd) if path else None
        except inproject.NotReadable as exc:
            return f"Error: {path} {exc}."
        if target is not None and not target.is_file():
            return f"Error: {path} is not a file."
        if target is None and operation != "workspace_symbols":
            # Said before a server is started for it: nothing can be asked.
            return "Error: give the path of the file."
        try:
            client = await servers.client(language)
            if operation == "workspace_symbols":
                if target is not None:
                    client.sync(target)
                found = await client.request("workspace/symbol", {"query": query})
                return _outline(found, cwd, across=True)
            if target is None:
                return "Error: give the path of the file."
            uri = client.sync(target)
            document = {"uri": uri}
            if operation == "symbols":
                found = await client.request(
                    "textDocument/documentSymbol", {"textDocument": document}
                )
                return _outline(found, cwd)
            if operation == "diagnostics":
                reported = await client.reported(uri, DIAGNOSTIC_SECONDS)
                if reported is None:
                    return (
                        f"The server has not reported on {path} within "
                        f"{DIAGNOSTIC_SECONDS:.0f} s. It may still be reading the project: "
                        "ask again."
                    )
                return _diagnosed(reported, _shown(str(target), cwd))
            column = _column(client._open[uri][1], line, symbol, character)
            if isinstance(column, str):
                return column
            position = {
                "textDocument": document,
                "position": {"line": line - 1, "character": column},
            }
            if operation == "hover":
                return _hover_text(await client.request("textDocument/hover", position))
            if operation == "definition":
                found = await client.request("textDocument/definition", position)
                return _listed(_locations(found), cwd, "definition")
            found = await client.request(
                "textDocument/references", {**position, "context": {"includeDeclaration": True}}
            )
            return _listed(_locations(found), cwd, "reference")
        except LspError as exc:
            return f"Error: {exc}"

    return tool(name="lsp", read_only=True)(lsp)
