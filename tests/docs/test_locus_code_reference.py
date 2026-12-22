# Copyright (c) 2025, 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/
"""The Locus Code reference pages name everything the program has.

A command, an option, a settings key or an environment variable that is in
the source and not on its reference page is one a reader cannot find. Each
test here reads the source for one kind of thing and looks for every one of
them on the page that lists that kind:

* ``/`` commands, the engine's and the terminal client's → ``commands.md``
* the commands and options of ``locus`` → ``cli.md``
* the keys of ``settings.json`` → ``settings.md``
* ``LOCUS_CODE_*`` environment variables → ``settings.md`` or ``install.md``
* hook events → ``hooks.md``

The source is read as text and as a syntax tree, not imported: these tests
run where the docs are built, without Locus Code installed. The tools the
agent has are assembled at run time, so their page is checked from Locus
Code's own suite (``locus-code/tests/test_docs_tools.py``).

So a command added to the program fails here until the page has it.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from locus.hooks.external import EVENTS


ROOT = Path(__file__).resolve().parents[2]
PAGES = ROOT / "docs" / "code"
CODE = ROOT / "locus-code"
ENGINE = CODE / "src" / "locus_code"
CLIENT = CODE / "client" / "src"


def _page(name: str) -> str:
    return (PAGES / name).read_text(encoding="utf-8")


def _tree(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"))


def _called(node: ast.Call) -> str:
    func = node.func
    return func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")


def _strings(node: ast.AST) -> list[str]:
    return [
        item.value
        for item in ast.walk(node)
        if isinstance(item, ast.Constant) and isinstance(item.value, str)
    ]


# ------------------------------------------------------------- / commands


def _engine_commands() -> list[str]:
    """The prompts (``Command("init", ...)``) and the commands the engine answers itself."""
    names: list[str] = []
    for node in ast.walk(_tree(ENGINE / "engine" / "commands.py")):
        if not isinstance(node, ast.Call):
            continue
        if _called(node) == "Command" and node.args and isinstance(node.args[0], ast.Constant):
            names.append(str(node.args[0].value))
        if _called(node) == "CommandInfo":
            names.extend(
                str(word.value.value)
                for word in node.keywords
                if word.arg == "name" and isinstance(word.value, ast.Constant)
            )
    return sorted(set(names))


def _client_commands() -> list[str]:
    text = (CLIENT / "app" / "commands.ts").read_text(encoding="utf-8")
    block = text[text.index("CLIENT_COMMANDS") :]
    block = block[: block.index("];")]
    return sorted(set(re.findall(r'name:\s*"([\w-]+)"', block)))


def test_the_source_still_lists_its_commands_where_this_test_looks() -> None:
    # A refactor that moves the tables would leave the tests below with nothing to check.
    assert {"init", "review", "compact", "skills", "trust"} <= set(_engine_commands())
    assert {"help", "model", "mode", "exit"} <= set(_client_commands())


@pytest.mark.parametrize("name", sorted({*_engine_commands(), *_client_commands()}))
def test_every_slash_command_is_on_the_commands_page(name: str) -> None:
    assert re.search(rf"`/{re.escape(name)}[`\s]", _page("commands.md")), (
        f"/{name} is a command of Locus Code and docs/code/commands.md does not list it"
    )


# ------------------------------------------------- the commands of `locus`


def _cli_files() -> list[Path]:
    return sorted((ENGINE / "cli").glob("*.py"))


def _options() -> list[str]:
    """Every ``-x`` and ``--long`` an argument parser of the CLI is given."""
    found: set[str] = set()
    for path in _cli_files():
        for node in ast.walk(_tree(path)):
            if isinstance(node, ast.Call) and _called(node) == "add_argument":
                found.update(
                    arg.value
                    for arg in node.args
                    if isinstance(arg, ast.Constant)
                    and isinstance(arg.value, str)
                    and arg.value.startswith("-")
                )
    return sorted(found)


def _subcommands() -> list[str]:
    for node in ast.walk(_tree(ENGINE / "cli" / "base.py")):
        if (
            isinstance(node, ast.Assign)
            and any(getattr(target, "id", "") == "COMMANDS" for target in node.targets)
            and isinstance(node.value, ast.Tuple)
        ):
            return _strings(node.value)
    return []


def test_the_source_still_lists_its_options_where_this_test_looks() -> None:
    assert {"-p", "--print", "--model", "--worktree", "--json"} <= set(_options())
    assert {"acp", "sessions", "doctor", "login"} <= set(_subcommands())


@pytest.mark.parametrize("option", _options())
def test_every_option_is_on_the_cli_page(option: str) -> None:
    assert re.search(rf"(?<![\w-]){re.escape(option)}(?![\w-])", _page("cli.md")), (
        f"{option} is an option of `locus` and docs/code/cli.md does not list it"
    )


@pytest.mark.parametrize("command", _subcommands())
def test_every_subcommand_is_on_the_cli_page(command: str) -> None:
    assert re.search(rf"`locus (code )?{re.escape(command)}\b", _page("cli.md")), (
        f"`locus {command}` is a command and docs/code/cli.md does not list it"
    )


# ------------------------------------------------------- settings.json keys

_KEY_READ = re.compile(r'\b(?:data|permissions)(?:\.get\(|\[)"(\w+)"')
_FEATURE = re.compile(r'\("(\w+)", into\.\w+\)')
_ADMINISTRATOR = re.compile(r"^_ADMINISTRATOR_ONLY\w* = \(([^)]*)\)", re.MULTILINE)
#: Keys of Locus Code's own files (``trusted.json``), read with the same helpers.
_NOT_SETTINGS = {"folders"}


def _settings_keys() -> list[str]:
    text = (ENGINE / "engine" / "settings.py").read_text(encoding="utf-8")
    keys = set(_KEY_READ.findall(text)) | set(_FEATURE.findall(text))
    for group in _ADMINISTRATOR.findall(text):
        keys.update(re.findall(r'"(\w+)"', group))
    return sorted(keys - _NOT_SETTINGS)


def test_the_source_still_reads_its_settings_where_this_test_looks() -> None:
    keys = set(_settings_keys())
    assert {"model", "defaultMode", "permissions", "hooks", "mcpServers", "sandbox"} <= keys
    assert {"memory", "webSearch", "allowedModels", "managedRulesOnly", "allowBypass"} <= keys


@pytest.mark.parametrize("key", _settings_keys())
def test_every_settings_key_is_on_the_settings_page(key: str) -> None:
    # Written as `key`, "key" or, under ``permissions``, `permissions.key`.
    assert re.search(rf'[`".]{re.escape(key)}[`"]', _page("settings.md")), (
        f'"{key}" is read from settings.json and docs/code/settings.md does not list it'
    )


# --------------------------------------------------- environment variables

_VARIABLE = re.compile(r"(?<![A-Z0-9_])LOCUS_CODE_[A-Z0-9]+(?:_[A-Z0-9]+)*(?![A-Z0-9_])")


def _variables() -> list[str]:
    sources = [
        *ENGINE.rglob("*.py"),
        *CLIENT.rglob("*.ts"),
        *CLIENT.rglob("*.tsx"),
        CODE / "install.sh",
        *(CODE / "npm" / "bin").glob("*"),
    ]
    found: set[str] = set()
    for path in sources:
        if path.is_file() and ".test." not in path.name:
            found.update(_VARIABLE.findall(path.read_text(encoding="utf-8", errors="ignore")))
    return sorted(found)


def test_the_source_still_reads_its_variables_where_this_test_looks() -> None:
    assert {"LOCUS_CODE_HOME", "LOCUS_CODE_MODEL", "LOCUS_CODE_VERSION"} <= set(_variables())


@pytest.mark.parametrize("variable", _variables())
def test_every_environment_variable_is_documented(variable: str) -> None:
    pages = _page("settings.md") + _page("install.md")
    assert f"`{variable}`" in pages, (
        f"{variable} is read by Locus Code; list it under Environment variables in "
        "docs/code/settings.md, or in docs/code/install.md when the installer reads it"
    )


# ------------------------------------------------------------- hook events


@pytest.mark.parametrize("event", EVENTS)
def test_every_hook_event_is_on_the_hooks_page(event: str) -> None:
    assert f"`{event}`" in _page("hooks.md")


# -------------------------------------------------- every page is reachable


def _nav_pages(node: Any) -> list[str]:
    if isinstance(node, str):
        return [node]
    if isinstance(node, list):
        return [page for item in node for page in _nav_pages(item)]
    return [page for value in node.values() for page in _nav_pages(value)]


def test_every_page_of_the_tab_is_in_the_sidebar() -> None:
    text = (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
    nav = yaml.safe_load(text[text.index("\nnav:") :])["nav"]
    listed = set(_nav_pages(nav))
    written = {f"code/{path.name}" for path in PAGES.glob("*.md")}
    assert written - listed == set()
