# Contributing

The Oracle Generative AI – Multi-Agent Locus SDK is open to everyone. The bar everywhere: *a result ships on evidence or
it abstains; a side effect runs only gated and audited.* New probes prove their
success with an observable effect, and new actions go through `admit()`.

This document covers how to set up a development environment, the
review and sign-off process, the coding standards we hold the codebase
to, and how to verify your change before opening a pull request.

Quick links for the most common drops:

- **Adding a notebook?** Jump to [Notebook authoring](#notebook-authoring).
- **Touching the README?** Jump to [README updates](#readme-updates).
- **Adding a model provider?** Jump to [Notebook authoring](#notebook-authoring) for the multi-model demo conventions, then [Coding Standards](#coding-standards) for the `ModelProtocol` interface.

## Table of Contents

- [Code of Conduct](#code-of-conduct)
- [Getting Started](#getting-started)
- [Roadmap](#roadmap)
- [Development Setup](#development-setup)
- [Notebook authoring](#notebook-authoring)
- [Making Changes](#making-changes)
- [Pull Request Process](#pull-request-process)
- [Coding Standards](#coding-standards)
- [Testing](#testing)
- [Documentation](#documentation)
- [Release checklist](#release-checklist)

## Code of Conduct

This project follows the [Contributor Covenant Code of Conduct](CODE_OF_CONDUCT.md). By participating, you agree to uphold this code.

## Getting Started

### Oracle Contributor Agreement (OCA)

Before contributing code, you must sign the [Oracle Contributor Agreement (OCA)](https://oca.opensource.oracle.com). This is required for all contributions.

All commits must include a sign-off line:

```text
Signed-off-by: Your Name <your.email@example.com>
```

Use `git commit --signoff` or `git commit -s` to add this automatically.

### Types of Contributions

We welcome:

- **Bug fixes** - Fix issues and improve stability
- **Features** - New capabilities aligned with the roadmap
- **Documentation** - Notebooks, examples, API docs
- **Tests** - Unit tests, integration tests, benchmarks
- **Performance** - Optimizations and efficiency improvements

## Roadmap

The roadmap is public and lives on the issue tracker. Every planned item
carries the [`roadmap` label](https://github.com/oracle/locus/issues?q=is%3Aissue+is%3Aopen+label%3Aroadmap),
and the pinned [tracking issue](https://github.com/oracle/locus/issues/466)
groups them into phases with the order they land in. Comment on an item to
pick it up or to argue for a different scope before you write code.

New to the codebase? The [`good first issue` label](https://github.com/oracle/locus/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22)
marks small, self-contained tasks, each with a brief that names the files
involved and the acceptance criteria.

## Development Setup

### Prerequisites

- Python 3.11 or higher
- [Hatch](https://hatch.pypa.io/) for project management
- Git

### Installation

```bash
# Clone the repository
git clone https://github.com/oracle/locus.git
cd locus

# Install Hatch if needed
pip install hatch

# Create development environment
hatch env create

# Install pre-commit hooks
hatch run pre-commit install

# Verify setup
hatch run test
```

### In a dev container

The repository ships a dev container (`.devcontainer/devcontainer.json`). Open it in
[GitHub Codespaces](https://codespaces.new/oracle/locus), or run "Dev Containers: Reopen in
Container" in VS Code. It installs `.[dev,sdk]` into a virtual environment at `~/.venv`, with
the CPU build of PyTorch and the pre-commit hooks, and sets `LOCUS_MODEL_PROVIDER=mock` so the
examples run without credentials. Run the unit tests with:

```bash
pytest tests/unit -n auto
```

### Environment Variables

For integration tests, configure these environment variables:

```bash
# OCI Generative AI (the live integration suite runs on it by default)
export OCI_PROFILE="<profile in ~/.oci/config>"      # API key or session token
export OCI_REGION="us-chicago-1"                      # any region that serves GenAI
export OCI_COMPARTMENT_ID="ocid1.compartment.oc1..."
export OCI_COMPARTMENT="$OCI_COMPARTMENT_ID"          # some suites read this name
export OCI_MODEL_ID="openai.gpt-4.1"                  # any chat model the region serves
export RUN_LIVE_OCI=1
# Leave OPENAI_API_KEY / ANTHROPIC_API_KEY unset for an OCI-only run: the
# integration conftest prefers them when present.

# OpenAI / Anthropic (optional, vendor-specific provider tests)
export OPENAI_API_KEY="sk-..."
export ANTHROPIC_API_KEY="sk-ant-..."

# Cohere (optional, for the Cohere reranker / embeddings tests)
export COHERE_API_KEY="..."

# Services (for checkpoint / vector store tests; Oracle Database 26ai via
# ORACLE_DSN / ORACLE_USER / ORACLE_PASSWORD, see tests/integration/conftest.py)
export REDIS_URL="redis://localhost:6379"
export POSTGRES_HOST="localhost"
export POSTGRES_PORT="5432"
export POSTGRES_USER="postgres"
export POSTGRES_PASSWORD="postgres"
export POSTGRES_DB="locus"
```

## Notebook authoring

`examples/notebook_NN_*.py` is the primary teaching surface — every
notebook is also a docs page, an
integration-test target, and a regression target for the matrix CI.
Treat them as production code, not throwaways.

### Where it goes

The numbering is contiguous and category-bound. Find the right track,
then take the next free number at the end of that range:

| Track | Range |
|---|---|
| Agent Foundations | 13–20 |
| Graphs & composition | 21–28 |
| Multi-agent | 29–39 |
| Reasoning & structured output | 40–42 |
| RAG | 43–45 |
| Skills, playbooks, plugins | 46–50 |
| Production | 51–56 |
| Cognitive router & observability | 57–61 |
| Real-world workflows | 62–66 |
| Server & full pipelines | 67–69 |

### File requirements

1. **Naming**: `examples/notebook_NN_short_topic.py` — two-digit
   number, snake_case slug.
2. **Header docstring**: first line is the title. Strip the leading `Notebook NN:` prefix
   if you include one — the runner cleans it. Follow with one short
   paragraph explaining what the reader gets.
3. **Multi-model demos**: if the notebook fits as a multi-model
   demonstration (orchestrator, handoff, debate, supervisor-critic),
   use `get_model_b()` and `get_model_c()` for the lighter roles —
   each falls back to slot A when `LOCUS_MODEL_ID_B` / `LOCUS_MODEL_ID_C`
   are unset, so plain CLI runs stay correct.
4. **Graceful skip**: if the notebook needs credentials the harness
   may not have (OPENAI_API_KEY, COHERE_API_KEY, etc.), check the env
   vars at the top of `main()` and print a skip banner with a one-line
   wiring snippet instead of crashing, and exit with code 77 so
   `scripts/run_notebooks.py` reports a skip. CI runs every notebook
   offline with the mock model (the `Notebooks` job, every extra
   installed); nothing is allowed to traceback on a missing optional env.
5. **`locus.core.interrupt()`**: notebooks that call `interrupt()`
   for human approval (Notebooks 24, 38, 62, 63, 64 today) need a
   terminal; say so in the header docstring so nobody runs them
   unattended.
6. **Docs page**: the docs repo
   ([oracle/locus](https://github.com/oracle/locus)) carries
   one page per `examples/notebook_*.py` — run its
   `scripts/gen_notebook_pages.py` against your SDK checkout to
   scaffold the new page, edit the prose, and open a companion PR.
7. **Real-provider check**: run it against the provider your audience
   cares about before opening the PR — CI catches regressions, but a
   manual run catches the unloved corner cases (prompt phrasing, output
   readability).

## Making Changes

### Branch Naming

Use descriptive branch names:

```
feat/add-opensearch-store
fix/memory-leak-in-checkpointer
docs/rag-notebook-improvements
test/add-swarm-integration-tests
```

### Commit Messages

Follow [Conventional Commits](https://www.conventionalcommits.org/):

```
<type>(<scope>): <description>

[optional body]

[optional footer]
Signed-off-by: Your Name <email>
```

Types:

- `feat`: New feature
- `fix`: Bug fix
- `docs`: Documentation
- `test`: Tests
- `refactor`: Code refactoring
- `perf`: Performance improvement
- `ci`: CI/CD changes
- `chore`: Maintenance

Examples:

```bash
git commit -s -m "feat(rag): add OpenSearch vector store support"
git commit -s -m "fix(memory): resolve checkpoint corruption on concurrent writes"
git commit -s -m "docs(notebooks): add RAG with Qdrant example"
```

### Code Changes

1. **Create a branch** from `main`:

   ```bash
   git checkout -b feat/my-feature
   ```

2. **Make changes** following coding standards

3. **Run checks** before committing:

   ```bash
   hatch run check          # ruff format-check + ruff lint + mypy strict + unit tests with the 95% coverage gate
   hatch run format         # auto-format with ruff format
   hatch run test           # unit tests on the active Python
   hatch run test-all       # full suite (unit + integration) on the active Python
   hatch run test-cov       # unit tests with coverage report
   hatch run test-integration  # integration tests (gated on credentials)
   ```

   When the `check` group is clean and `test` passes, your commit will sail
   through every required CI job.

4. **Commit** with sign-off:

   ```bash
   git commit -s -m "feat: add my feature"
   ```

5. **Push** to your fork:

   ```bash
   git push origin feat/my-feature
   ```

## Pull Request Process

1. **Create an issue** first to discuss the change

2. **Open a PR** with:
   - Clear title following Conventional Commits
   - Description of changes
   - Link to related issue
   - Test results

3. **PR Template** — applied automatically from
   [`.github/PULL_REQUEST_TEMPLATE.md`](.github/PULL_REQUEST_TEMPLATE.md).

4. **Review process**:
   - Maintainers will review within 1 week
   - Address feedback promptly
   - Squash commits if requested

## Documentation snippets

Every Python block in `README.md`, `examples/README.md` and the pages under
`docs/` is checked against the installed SDK by `hatch run snippets`
(`scripts/check_snippets.py`), in CI's lint job: each `from locus...
import` must resolve, and each keyword passed to a Locus callable must exist
on it. Two conventions:

- The README and `examples/README.md` show code that is pasted into a file,
  so a block there must compile as a file: no top-level `await`.
- The pages under `docs/` follow the notebook convention: a block may use
  top-level `await`, `async for` and `async with`, and may name tools or
  agents it does not define, as a notebook cell does. It is accepted when it
  compiles inside a coroutine. The complete programs are the notebooks.

A block that names something on purpose that does not exist yet carries
`<!-- docs: skip -->` on the line above its fence.

## Coding Standards

### Python Style

- **Formatter**: Ruff (line length: 100)
- **Linter**: Ruff + mypy (strict mode)
- **Type hints**: Required for all public APIs
- **Docstrings**: Google style

```python
from typing import TYPE_CHECKING

from pydantic import BaseModel, Field

if TYPE_CHECKING:
    from locus.core.state import AgentState


class MyConfig(BaseModel):
    """Configuration for MyComponent.

    Attributes:
        name: The component name.
        max_retries: Maximum retry attempts.
    """

    name: str = Field(description="Component name")
    max_retries: int = Field(default=3, ge=1, le=10)


async def process_state(state: "AgentState", config: MyConfig) -> "AgentState":
    """Process the agent state.

    Args:
        state: Current agent state.
        config: Processing configuration.

    Returns:
        Updated agent state.

    Raises:
        ValueError: If state is invalid.
    """
    if not state.messages:
        raise ValueError("State must have messages")

    # Processing logic here
    return state.with_metadata({"processed": True})
```

### Architecture Guidelines

1. **Pydantic-first**: Use Pydantic models for all data structures
2. **Immutable state**: Use frozen models, return new instances
3. **Async-native**: Prefer async functions
4. **Protocol-based**: Define interfaces with `typing.Protocol`
5. **No magic**: Explicit over implicit

### File Organization

```
src/locus/
├── __init__.py          # Public exports
├── module/
│   ├── __init__.py      # Module exports
│   ├── base.py          # Base classes/protocols
│   ├── impl.py          # Implementations
│   └── utils.py         # Utilities
```

## Testing

### Running Tests

```bash
# All unit tests
hatch run test

# Specific test file
hatch run pytest tests/unit/test_agent.py -v

# With coverage
hatch run test-cov

# Integration tests (requires services)
hatch run pytest tests/integration -v

# Specific marker
hatch run pytest -m "requires_oci" -v
```

### Writing Tests

```python
import pytest
from locus import Agent
from locus.core.messages import Message


class TestAgent:
    """Tests for Agent class."""

    @pytest.fixture
    def mock_model(self, mocker):
        """Create a mock model."""
        model = mocker.MagicMock()
        model.complete = mocker.AsyncMock(return_value=...)
        return model

    @pytest.mark.asyncio
    async def test_agent_runs_successfully(self, mock_model):
        """Agent should complete a simple task."""
        agent = Agent(model=mock_model)

        result = await agent.run("Hello")

        assert result.success
        assert result.message is not None

    @pytest.mark.asyncio
    async def test_agent_handles_tool_error(self, mock_model):
        """Agent should handle tool execution errors gracefully."""
        # Test implementation
        pass
```

### Test Categories

- `tests/unit/` - Unit tests (no external dependencies)
- `tests/integration/` - Integration tests (require services)
- Markers: `@pytest.mark.requires_oci`, `@pytest.mark.requires_redis`, etc.

## Documentation

### Code Documentation

- All public functions/classes need docstrings
- Use Google-style docstrings
- Include type hints
- Add examples for complex APIs

### Notebooks

See [Notebook authoring](#notebook-authoring) above for the full
authoring guide — numbering, naming, multi-model demo conventions,
and the graceful-skip checklist.

### README updates

For significant features, update:

- **Capability matrix** in the docs repo's `docs/FEATURES.md` and
  `docs/capabilities.md` (these are the source of truth — `README.md`
  mirrors them).
- **`README.md` hero** — the *"OpenAI · Anthropic"* provider
  strip and the *"Talk to any provider"* table only need updates when
  you add a new provider.
- **`README.md` "Vendor-neutral backends" block** — keep the backend
  table in sync with `locus.rag.stores`, `locus.rag.reranker`, and
  `locus.memory.backends`. Bump when you add a new backend.
- **`README.md` notebook track table** — the ranges must match
  the docs repo's `docs/notebooks/index.md`.
- **`README.md` Quick Start examples** — only when the feature changes
  the *five-things-that-make-locus-different* shape.
- **`README.md` Repo layout** — only when a new top-level module lands.

## Release checklist

Every release follows this checklist. Do not skip steps.

1. **Update `CHANGELOG.md`.** Move the relevant entries from
   `[Unreleased]` into a new version heading. Write the date in
   `YYYY-MM-DD`. Add `### Removed` / `### Changed` notes for anything
   breaking, with a migration snippet. A PR that merges after this
   rename with a hunk written under `[Unreleased]` lands its entries
   inside the new version's section without a conflict; after the tag
   exists, `scripts/check_release_consistency.py` fails CI on that,
   because the wheel built from the tag does not contain the change.
   Move the entries back under `[Unreleased]`.
2. **Deprecation sweep.** For every item in `[Unreleased] > Removed`,
   confirm a `LocusDeprecationWarning` has been in place for at least
   one prior minor release, or document the single-release migration
   path in the CHANGELOG entry.
3. **Version bump.** Update `__version__` in `src/locus/__init__.py`,
   the `version` field in `pyproject.toml`, and `version` in
   `.agents/plugin.json`: the Codex plugin states the release its skill
   describes. `scripts/check_release_consistency.py` fails CI when the
   three disagree.
4. **Run the full suite.** `hatch run check` locally (plus
   `hatch run test-integration` with live services available); CI runs
   the 3.11–3.14 matrix on the release PR.
5. **Tag.** `git tag -a v<version> -m 'Release v<version>'` on the
   release PR's merge commit and push the tag. The CHANGELOG section at
   the tag is the record of what the wheel contains.
6. **Triage secret-scanning alerts.** GitHub scans the merge commit
   with custom patterns that key on variable names such as `*_API_KEY`
   or `PASSWORD` rather than on the value, so a release that touches
   tests or docs raises a batch of alerts. For each one, read the
   flagged line at the merge commit. A fixture, placeholder, docstring
   or type annotation is resolved as *used in tests* or *false
   positive* with a comment naming the file and why. A real credential
   is rotated first and resolved as *revoked*. Published test material
   that has to stay in the tree is excluded by path in
   `.github/secret_scanning.yml`, not resolved alert by alert.
7. **Publish.** Build the wheel (`hatch build`), verify the wheel
   contents do not include compliance artifacts or test data, then
   upload.
8. **Announce.** CHANGELOG entry ships with the release notes; any
   deprecations are called out again in the release announcement.

See [`DEPRECATION.md`](DEPRECATION.md) for the full deprecation policy
and how `LocusDeprecationWarning` works.

## Questions?

- Open a [GitHub Discussion](https://github.com/oracle/locus/discussions): Q&A for questions,
  Ideas for proposals, Show and tell for what you built
- Check existing [Issues](https://github.com/oracle/locus/issues)
- Looking for a first contribution? Issues labelled
  [`good first issue`](https://github.com/oracle/locus/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22)
  each carry a brief
- The roadmap is the [`roadmap`](https://github.com/oracle/locus/issues?q=is%3Aissue+is%3Aopen+label%3Aroadmap)
  label on the issue tracker, with the tracking issue pinned

Thank you for contributing to the SDK!
