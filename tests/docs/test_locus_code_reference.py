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
* ``LOCUS_CODE_*`` environment variables → ``env.md`` or ``install.md``
* hook events → ``hooks-reference.md``
* the providers a sign-in takes by name → ``models.md``
* the keys ``/help`` lists → ``keys.md``
* the keys of the result object and the events of ``-p`` → ``output.md``
* the commands that never run, and the notices of a turn that stopped by
  itself → ``permissions.md`` and ``troubleshooting.md``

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

from locus.harness import labels
from locus.hooks.external import EVENTS
from locus.models.providers import COMPATIBLE_PROVIDERS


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
        CODE / "install.ps1",
        CODE / "scripts" / "standalone-install.ps1",
        *(CODE / "npm" / "bin").glob("*"),
    ]
    found: set[str] = set()
    for path in sources:
        if path.is_file() and ".test." not in path.name:
            found.update(_VARIABLE.findall(path.read_text(encoding="utf-8", errors="ignore")))
    return sorted(found - _NOT_SETTINGS)


# Written and removed by the PowerShell installer within one run, to say once that PATH changed.
_NOT_SETTINGS = {"LOCUS_CODE_PATH_NOTICE"}


def test_the_source_still_reads_its_variables_where_this_test_looks() -> None:
    assert {"LOCUS_CODE_HOME", "LOCUS_CODE_MODEL", "LOCUS_CODE_VERSION"} <= set(_variables())
    assert {"LOCUS_CODE_NO_MODIFY_PATH", "LOCUS_CODE_INSTALL_SH"} <= set(_variables())


@pytest.mark.parametrize("variable", _variables())
def test_every_environment_variable_is_documented(variable: str) -> None:
    pages = _page("env.md") + _page("install.md")
    assert f"`{variable}`" in pages, (
        f"{variable} is read by Locus Code; list it in docs/code/env.md, "
        "or in docs/code/install.md when the installer reads it"
    )


# ------------------------------------------------------------- hook events


@pytest.mark.parametrize("event", EVENTS)
def test_every_hook_event_is_on_the_hooks_reference_page(event: str) -> None:
    assert f"`{event}`" in _section("hooks-reference.md", "Events"), (
        f"a hook can be set for the event {event}; say what it does under Events in "
        "docs/code/hooks-reference.md"
    )


# ------------------------------------------------- providers of a sign-in


def _assigned(path: Path, name: str) -> ast.AST:
    """The value a module gives ``name``."""
    for node in _tree(path).body:
        targets = node.targets if isinstance(node, ast.Assign) else []
        if any(isinstance(target, ast.Name) and target.id == name for target in targets):
            return node.value
    raise AssertionError(f"{path.name} no longer assigns {name}")


def _providers() -> list[str]:
    """What ``locus login <name>`` takes: the engine's own providers, the SDK's, and the usual words."""
    source = ENGINE / "engine" / "connections.py"
    reserved = set(_strings(_assigned(source, "RESERVED")))
    own = [
        str(word.value.value)
        for node in ast.walk(_tree(source))
        if isinstance(node, ast.Call) and _called(node) == "Provider"
        for word in node.keywords
        if word.arg == "id" and isinstance(word.value, ast.Constant)
    ]
    sdk = [entry.prefix for entry in COMPATIBLE_PROVIDERS if entry.prefix not in reserved]
    words = [
        str(key.value)
        for key in getattr(_assigned(source, "ALIASES"), "keys", [])
        if isinstance(key, ast.Constant)
    ]
    return sorted({*own, *sdk, *words})


def test_the_source_still_lists_its_providers_where_this_test_looks() -> None:
    assert {"oci", "anthropic", "openai", "openrouter", "custom", "ollama", "claude"} <= set(
        _providers()
    )


@pytest.mark.parametrize("name", _providers())
def test_every_provider_a_sign_in_takes_is_on_the_models_page(name: str) -> None:
    assert f"`{name}`" in _page("models.md"), (
        f"`locus login {name}` connects a provider; list the name under Providers by name "
        "in docs/code/models.md"
    )


# --------------------------------------------------- connecting a model --


def _own_providers() -> dict[str, dict[str, str]]:
    """The providers the engine describes itself: name to the words it gives each."""
    found: dict[str, dict[str, str]] = {}
    for node in ast.walk(_tree(ENGINE / "engine" / "connections.py")):
        if not (isinstance(node, ast.Call) and _called(node) == "Provider"):
            continue
        words = {
            word.arg: str(word.value.value)
            for word in node.keywords
            if word.arg and isinstance(word.value, ast.Constant)
        }
        if "id" in words:
            found[words["id"]] = words
    return found


def _on_this_machine(address: str | None) -> bool:
    return bool(address) and "//localhost" in str(address)


def _connected_by_name() -> list[str]:
    """Every provider with a name of its own: the engine's and the SDK's, without the usual words."""
    reserved = set(_strings(_assigned(ENGINE / "engine" / "connections.py", "RESERVED")))
    sdk = [entry.prefix for entry in COMPATIBLE_PROVIDERS if entry.prefix not in reserved]
    return sorted({*_own_providers(), *sdk})


def _hosted_keys() -> list[tuple[str, str]]:
    """``(name, variable)`` of each hosted provider a key connects."""
    sdk = [
        (entry.prefix, entry.env_key)
        for entry in COMPATIBLE_PROVIDERS
        if entry.requires_key and entry.base_url and not _on_this_machine(entry.base_url)
    ]
    own = [
        (name, words["key_env"]) for name, words in _own_providers().items() if "key_env" in words
    ]
    return sorted({*sdk, *own})


def _local_servers() -> list[tuple[str, str]]:
    """``(name, address)`` of each model server expected on this machine without a key."""
    return sorted(
        (entry.prefix, str(entry.base_url).rstrip("/"))
        for entry in COMPATIBLE_PROVIDERS
        if not entry.requires_key and _on_this_machine(entry.base_url)
    )


def _start_models() -> list[str]:
    """``provider:model`` a sign-in with a key starts on, where the engine names one."""
    return sorted(
        f"{name}:{words['default_model']}"
        for name, words in _own_providers().items()
        if words.get("default_model") and words.get("key_env")
    )


#: What the connect page quotes from the sign-in, each inside one string of the source.
_SIGN_IN_WORDS = (
    "Nothing is sent anywhere until you choose.",
    "Connected OCI Generative AI with the profile",
    "OCI did not accept the sign-in: the session has expired, or the credentials are",
    "did not accept that key. Try again.",
    "The key could not be tried:",
    "could not be reached",
    "to a request for its model list",
    "Neither was found.",
    "The Oracle Cloud sign-in did not finish",
    "A compartment is named by its OCID, which starts with ocid1.",
    "An endpoint is named by its OCID, which starts with",
    "No active endpoint was found in",
    "The provider did not accept the API key in",
    "signing in asks questions and needs a terminal",
    "from the environment",
    "key ending",
    "New browser sign-in",
    "The tenancy",
    "No key",
    "OpenAI-compatible",
)


def _sign_in_source() -> str:
    files = [
        *sorted((ENGINE / "engine" / "login").glob("*.py")),
        ENGINE / "engine" / "connections.py",
        ENGINE / "engine" / "models.py",
        *sorted((ENGINE / "cli").glob("*.py")),
    ]
    return "\n".join(path.read_text(encoding="utf-8") for path in files)


def _flat(text: str) -> str:
    return " ".join(text.split())


def test_the_source_still_describes_its_providers_where_this_test_looks() -> None:
    assert {"oci", "anthropic", "openai"} <= set(_own_providers())
    assert ("openrouter", "OPENROUTER_API_KEY") in _hosted_keys()
    assert ("anthropic", "ANTHROPIC_API_KEY") in _hosted_keys()
    assert ("ollama", "http://localhost:11434/v1") in _local_servers()
    assert "anthropic:claude-opus-5-5" in _start_models()


@pytest.mark.parametrize("name", _connected_by_name())
def test_every_provider_is_on_the_connect_page(name: str) -> None:
    page = _page("connect.md")
    assert f"`{name}`" in page or f"locus login {name}" in page, (
        f"`locus login {name}` connects a provider; say how in docs/code/connect.md"
    )


@pytest.mark.parametrize(("name", "variable"), _hosted_keys())
def test_the_connect_page_names_the_variable_of_a_hosted_provider(name: str, variable: str) -> None:
    assert f"`{variable}`" in _page("connect.md") or f"export {variable}=" in _page("connect.md"), (
        f"a key for {name} can come from {variable}; say so in docs/code/connect.md"
    )


@pytest.mark.parametrize(("name", "address"), _local_servers())
def test_the_connect_page_gives_the_address_of_a_local_server(name: str, address: str) -> None:
    assert f"`{address}`" in _page("connect.md"), (
        f"`locus login {name}` expects the server at {address}; say so in docs/code/connect.md"
    )


@pytest.mark.parametrize("model", _start_models())
def test_the_connect_page_names_the_model_a_sign_in_starts_on(model: str) -> None:
    assert model in _page("connect.md"), (
        f"a sign-in with a key starts sessions on {model}; say so in docs/code/connect.md"
    )


@pytest.mark.parametrize("words", _SIGN_IN_WORDS)
def test_the_connect_page_quotes_the_sign_in_as_the_source_words_it(words: str) -> None:
    assert words in _flat(_page("connect.md")), f"docs/code/connect.md no longer says {words!r}"
    assert words in _sign_in_source(), (
        f"the sign-in no longer says {words!r}: read the source and correct docs/code/connect.md"
    )


# ---------------------------------------------------------------------- keys


def _help_keys() -> list[str]:
    """The keys ``/help`` lists, one name each: ``pgup / pgdn`` is two."""
    text = (CLIENT / "app" / "commands.ts").read_text(encoding="utf-8")
    block = text[text.index("HELP_KEYS") :]
    rows = re.findall(r'\[\s*"([^"]+)",', block)
    return sorted({key.strip() for row in rows for key in row.split(" / ")})


def test_the_source_still_lists_its_keys_where_this_test_looks() -> None:
    assert {"enter", "shift+tab", "ctrl+o", "pgup", "@"} <= set(_help_keys())


@pytest.mark.parametrize("key", _help_keys())
def test_every_key_of_the_help_is_on_the_keys_page(key: str) -> None:
    assert key in _page("keys.md").lower(), (
        f"/help lists the key {key}; add it to a key table of docs/code/keys.md"
    )


# ------------------------------------------------------ a run without the UI


def _function(path: Path, name: str) -> ast.AST:
    for node in ast.walk(_tree(path)):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name == name:
            return node
    raise AssertionError(f"{path.name} no longer has {name}")


def _result_keys() -> list[str]:
    """The keys of the object ``--output-format json`` prints."""
    source = ENGINE / "engine" / "headless.py"
    keys = {
        str(key.value)
        for name in ("result_object", "_effort_of")
        for node in ast.walk(_function(source, name))
        if isinstance(node, ast.Dict)
        for key in node.keys
        if isinstance(key, ast.Constant)
    }
    return sorted(keys - {"type"})


def _event_types() -> list[str]:
    """The ``type`` of every event ``--output-format stream-json`` prints."""
    types = {
        str(word.value.value)
        for node in ast.walk(_tree(ENGINE / "engine" / "headless.py"))
        if isinstance(node, ast.Call) and _called(node) == "_emit"
        for word in node.keywords
        if word.arg == "type" and isinstance(word.value, ast.Constant)
    }
    return sorted(types | {"result"})


def test_the_source_still_builds_its_result_where_this_test_looks() -> None:
    assert {"result", "stopReason", "sessionId", "costUsd", "effort"} <= set(_result_keys())
    assert {"init", "text", "tool", "notice", "result"} <= set(_event_types())


@pytest.mark.parametrize("key", _result_keys())
def test_every_key_of_the_result_object_is_on_the_output_page(key: str) -> None:
    assert f"`{key}`" in _section("output.md", "The result object"), (
        f"the result object of `locus -p --output-format json` has the key {key}; "
        "describe it under The result object in docs/code/output.md"
    )


@pytest.mark.parametrize("kind", _event_types())
def test_every_event_of_a_stream_is_on_the_output_page(kind: str) -> None:
    assert f"| `{kind}` |" in _section("output.md", "One event per line"), (
        f"`locus -p --output-format stream-json` prints events of type {kind}; "
        "add a row under One event per line in docs/code/output.md"
    )


# ------------------------------------- what is refused, and what stops a turn


def _section(page: str, heading: str) -> str:
    text = _page(page)
    start = text.index(f"\n## {heading}\n")
    end = text.find("\n## ", start + 1)
    return text[start : end if end != -1 else len(text)]


def test_the_never_run_list_has_a_row_for_each_reason() -> None:
    """One row per reason the SDK refuses a command for, whatever the mode."""
    reasons = set(labels._NEVER_TAGS)
    assert {"recursive delete", "force-push without lease", "fork bomb"} <= reasons
    rows = [
        line
        for line in _section("permissions.md", "Commands that never run").splitlines()
        if line.startswith("| ") and not line.startswith(("| Refused", "|---"))
    ]
    assert len(rows) == len(reasons), (
        "the SDK's never-run list and the table under Commands that never run in "
        "docs/code/permissions.md no longer have the same number of entries"
    )


def _stop_titles() -> list[str]:
    """The notices of a turn that ended by itself, where a session can reach them."""
    events = ENGINE / "engine" / "session" / "events.py"
    notices = _assigned(events, "_STOP_NOTICES")
    titles = [
        str(value.elts[0].value)
        for key, value in zip(notices.keys, notices.values, strict=True)  # type: ignore[attr-defined]
        # A session is given no time or cost limit, so those two are never shown.
        if isinstance(key, ast.Constant) and not str(key.value).endswith("_budget")
    ]
    turns = (ENGINE / "engine" / "session" / "turns.py").read_text(encoding="utf-8")
    titles += re.findall(r'notice\(\s*"(?:warning|error)",\s*"([^"]+)"', turns)
    return sorted(set(titles))


def test_the_source_still_words_its_stops_where_this_test_looks() -> None:
    assert {"Out of context", "The turn failed", "The model was going in circles"} <= set(
        _stop_titles()
    )


@pytest.mark.parametrize("title", _stop_titles())
def test_every_stop_of_a_turn_is_on_the_troubleshooting_page(title: str) -> None:
    assert f"`{title}`" in _page("troubleshooting.md"), (
        f"a turn can end with the notice {title!r}; add a row for it, under A turn that "
        "stops by itself unless another table fits, in docs/code/troubleshooting.md"
    )


# -------------------------------------------------- every page is reachable


def _nav_pages(node: Any) -> list[str]:
    if isinstance(node, str):
        return [node]
    if isinstance(node, list):
        return [page for item in node for page in _nav_pages(item)]
    return [page for value in node.values() for page in _nav_pages(value)]


def test_the_release_notes_open_with_the_version_in_the_tree() -> None:
    """A release that moves the version writes its section, or this fails."""
    project = (CODE / "pyproject.toml").read_text(encoding="utf-8")
    version = re.search(r'^version = "([^"]+)"', project, re.MULTILINE)
    newest = re.search(r"^## (\S+)$", _page("releases.md"), re.MULTILINE)
    assert version and newest
    assert newest.group(1) == version.group(1), (
        f"Locus Code is at {version.group(1)}; docs/code/releases.md opens with {newest.group(1)}"
    )


def test_every_page_of_the_site_is_in_a_sidebar() -> None:
    """Locus Code's pages are a site of their own (mkdocs.code.yml); its landing page has no sidebar."""
    text = (ROOT / "mkdocs.code.yml").read_text(encoding="utf-8")
    nav = yaml.safe_load(text[text.index("\nnav:") :])["nav"]
    listed = set(_nav_pages(nav)) | {"index.md"}
    written = {path.name for path in PAGES.glob("*.md")}
    assert written - listed == set()
