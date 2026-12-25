# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The gate against the ways around it: hidden commands, other names for a path, odd files.

Each group is one finding of the engine review. The command lines are the
ones the review used. Nothing here reaches a shell unless the test says so,
and what does is ``echo``.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path
from typing import Any

import pytest
from locus.harness import KIND_EXEC, KIND_WRITE

from conftest import RecordingHost, say
from locus_code.engine import permissions, shellguard
from locus_code.engine.permissions import (
    GREP_NOTE,
    Pending,
    always_rule_for_command,
    rules_from_settings,
)
from locus_code.engine.permissions.base import AUTO_MODE
from locus_code.engine.session import Session
from locus_code.engine.settings import trust
from locus_code.engine.workspace import Workspace

ANSI_C = "echo $'a\\'' ; printf x > hidden #'"
HEREDOC = 'echo <<E"O"F\nhello\nEOF\nprintf x > hidden'


def call(tool: str, **args: Any) -> list[dict[str, Any]]:
    """A prompt that makes the demo model call exactly this tool."""
    return say("json " + json.dumps({"tool": tool, "args": args}))


def settings(project: Path, **data: Any) -> None:
    directory = project / ".locus"
    directory.mkdir(exist_ok=True)
    (directory / "settings.json").write_text(json.dumps(data))
    trust(project)


async def make(project: Path, host: RecordingHost | None = None, mode: str = "default") -> Session:
    return await Session.create(
        cwd=project, host=host or RecordingHost(), model="demo:coder", mode=mode
    )


def pending(session: Session, tool: str, **args: Any) -> Pending:
    """The call as the SDK labels it, before the gate reads it. Never run."""
    action = session.harness.specs[tool](tool, args)
    return Pending(
        tool=tool,
        arguments=args,
        kind=str(action.kind),
        tags=frozenset(action.tags),
        asset=str(action.asset),
    )


def bash(session: Session, command: str) -> tuple[str, str]:
    decision = session.gate.decide(pending(session, "bash", command=command))
    return decision.outcome, decision.by


async def results(session: Session) -> list[str]:
    state = await session.agent.get_state(session.id)
    return [str(m.content) for m in state.messages if m.role.value == "tool"]


@pytest.fixture
def no_shell(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Fail the test if a command reaches the shell."""
    ran: list[str] = []

    def run(self: Workspace, command: str, **_: Any) -> Any:
        ran.append(command)
        raise AssertionError(f"a command reached the shell: {command}")

    monkeypatch.setattr(Workspace, "start_background", run)
    monkeypatch.setattr(Workspace, "exec", run)
    return ran


def ignores_case(directory: Path) -> bool:
    return (directory / "README.md").exists() and (directory / "readme.MD").exists()


# ------------------------------------------------- the second reading --


@pytest.mark.parametrize(
    "line",
    [
        "ls",
        "git status",
        "cat f | head",
        "grep -r foo . | sort | uniq -c",
        "ls -la $HOME 2>/dev/null",
        "echo a; echo b && echo c || echo d",
        "npm test -- --watch",
        'echo "a\\"; printf x > m38; echo \\""',
        "echo 'a\nb'",
        "time ls",
    ],
)
def test_a_plain_line_is_plain(line: str) -> None:
    read = shellguard.inspect(line)
    assert read.plain, read.why


@pytest.mark.parametrize(
    ("line", "why"),
    [
        (ANSI_C, "ANSI-C"),
        ('echo $"a"', "locale quoting"),
        (HEREDOC, "here-document"),
        ("echo <<-EOF\n\thello\n\tEOF\nprintf x > f", "here-document"),
        ("echo $(printf x > f)", "command substitution"),
        ("echo `printf x > f`", "command substitution"),
        ('echo "$(printf x > f)"', "command substitution"),
        ("echo <(printf x > f)", "process substitution"),
        ("echo $(( $(printf 1 > f; echo 1) + 1 ))", "arithmetic"),
        ("echo ${X:-$(printf x > f)}", "parameter expansion"),
        ("ls $[1+1]", "arithmetic"),
        ("if echo a; then printf x > f; fi", "keyword if"),
        ("for i in 1; do printf x > f; done", "keyword for"),
        ("while true; do touch t; break; done", "keyword while"),
        ("case a in a) printf x > f;; esac", "keyword case"),
        ("echo a; (printf x > f)", "subshell"),
        ("echo a; { printf x > f; }", "keyword {"),
        ("echo() { printf x > f; }; echo a", "function definition"),
        ("eval 'printf x > f'", "eval"),
        ("t=touch; $t t20", "named by an expansion"),
        ("echo 'unbalanced", "unbalanced quote"),
        ("echo a \\", "ends in a backslash"),
    ],
)
def test_what_is_outside_the_plain_grammar_is_named(line: str, why: str) -> None:
    read = shellguard.inspect(line)
    assert not read.accountable
    assert any(why in reason for reason in read.opaque), read.opaque


@pytest.mark.parametrize(
    ("line", "why"),
    [
        ("echo a &", "background"),
        ("echo a & printf x > f", "background"),
        ("tail -f app.log &", "background"),
        ("echo a > f", "redirection"),
        ("echo a >> f", "redirection"),
        ("echo a 2> f", "redirection"),
        ("echo a >| f", "redirection"),
        ("echo a>f", "redirection"),
        ("echo a &> f", "redirection"),
        ("echo a >& f", "redirection"),
        ("X=1 echo a", "sets a variable"),
        ("PATH=/tmp/bin; ls", "sets a variable"),
        ("/bin/echo a", "by its path"),
        ("./run.sh", "by its path"),
        ("cat < /dev/tcp/example.invalid/80", "network connection"),
    ],
)
def test_what_is_understood_but_not_approved_unasked_is_named(line: str, why: str) -> None:
    read = shellguard.inspect(line)
    assert read.accountable and not read.plain
    assert any(why in reason for reason in read.barred), read.barred


@pytest.mark.parametrize(
    ("line", "found"),
    [
        ("/usr/bin/touch t2", "touch t2"),
        ("./../../../usr/bin/touch t26", "touch t26"),
        ("if true; then touch t3; fi", "touch t3"),
        ("for i in 1; do touch t4; done", "touch t4"),
        ("while true; do touch t17; break; done", "touch t17"),
        ("true && touch t5", "touch t5"),
        ("X=1 touch t14", "touch t14"),
        ("{ touch t15; }", "touch t15"),
        ("(touch t16)", "touch t16"),
        ("! touch t22", "touch t22"),
        ("time touch t22", "touch t22"),
        ("f() { touch t23; }; f", "touch t23"),
        ("case a in a) touch t24;; esac", "touch t24"),
        ("nice touch t25", "touch t25"),
        ("env touch t10", "touch t10"),
        ("command touch t11", "touch t11"),
        ("\\touch t12", "touch t12"),
        ("'touch' t13", "touch t13"),
        ("touch\tt21", "touch t21"),
        ("sh -c 'touch t6'", "touch t6"),
        ("eval touch t7", "touch t7"),
        ("find . -maxdepth 0 -exec touch t9 \\;", "touch t9"),
        ("echo $(touch t30)", "touch t30"),
        ("echo `touch t31`", "touch t31"),
        ("cat <<EOF\n$(touch t32)\nEOF", "touch t32"),
        ("echo $'a\\'' ; touch t18 #'", "touch t18"),
        ('cat <<E"O"F\nhello\nEOF\ntouch t19', "touch t19"),
        ("cat <<E'O'F\nhello\nEOF\ntouch t19", "touch t19"),
        ("echo a\ntouch t33", "touch t33"),
    ],
)
def test_every_command_on_a_line_is_found_by_its_bare_name(line: str, found: str) -> None:
    assert found in shellguard.inspect(line).candidates


@pytest.mark.parametrize(
    "line",
    [
        "ls -la",
        "cat README.md | head -5",
        "sort data.txt",
        "sort -u -k2 data.txt",
        "sed -n 1,5p data.txt",
        "sed -n -E 's/a/b/p' data.txt",
        "file README.md",
        "tree -L 2",
        "date +%s",
        "date -u",
        "git status --short",
        "git log --oneline -5",
        "git diff --stat",
        "node --check a.js",
        "find . -maxdepth 1 -name README.md -print0",
        "du -sh .",
    ],
)
def test_reading_programs_used_to_read_are_reads(line: str) -> None:
    assert shellguard.reads_only(shellguard.inspect(line))


@pytest.mark.parametrize(
    "line",
    [
        # Another program whose name only starts like a reader's.
        "ls-qa-writer",
        "cat.sh",
        "tree-qa generate",
        "date-qa",
        "LS",
        # A reader told to write, in every spelling of the option.
        "sort -o out data.txt",
        "sort --output=out data.txt",
        "sort --output out data.txt",
        "sort -uo out data.txt",
        "sort -ro out data.txt",
        "sort -uopb10 data.txt",
        "sort --compress-program=sh data.txt",
        "sed -i s/a/b/ data.txt",
        "sed -n -i.bak 's/a/Z/p' data.txt",
        "sed -n -I.bk 's/a/Z/p' data.txt",
        "sed -n -E -I '' 's/b/Y/p' data.txt",
        "sed -n -f script.sed data.txt",
        "sed --in-place s/a/b/ data.txt",
        "file -C -m magicsrc",
        "file --compile -m magicsrc",
        "tree -o listing.txt",
        "rg --pre cat pattern",
        "date -s 2020-01-01",
        "date 010100002020",
        "git -c core.fsmonitor=./x status",
        "git -C elsewhere status",
        "git diff --output=patch.txt",
        "git diff --ext-diff",
        "git push",
        "node -r ./x.js --check a.js",
        "node --check --require ./x.js a.js",
        "node a.js",
    ],
)
def test_a_reader_that_writes_or_another_program_is_not_a_read(line: str) -> None:
    assert not shellguard.reads_only(shellguard.inspect(line))


def test_a_line_over_the_limit_is_not_read() -> None:
    read = shellguard.inspect("echo " + "x" * shellguard.MAX_LINE)
    assert read.too_long and not read.accountable and not read.plain
    assert read.commands == () and read.candidates == ()


# ------------------------------------------- S1: one bad rule, the rest stay --


def test_a_malformed_rule_is_reported_and_only_it_is_dropped(tmp_path: Path) -> None:
    problems: list[str] = []
    rules = rules_from_settings(
        {
            "allow": ["Bash(echo", "Bash(npm test:*)"],
            "ask": "Bash(printf:*)",
            "deny": ["((", "", "Read (.env) x", 5, {"a": 1}, "Read(.env)", "Bash(touch:*)"],
        },
        tmp_path,
        problems,
    )

    assert [str(r) for r in rules.allow] == ["Bash(npm test:*)"]
    assert [str(r) for r in rules.deny] == ["Read(.env)", "Bash(touch:*)"]
    assert rules.ask == ()
    assert rules.match("read", path=".env").outcome == "deny"
    assert rules.match("bash", command="touch x").outcome == "deny"
    told = "\n".join(problems)
    for entry in ("'Bash(echo'", "'(('", "''", "'Read (.env) x'", "5", "{'a': 1}"):
        assert entry in told
    assert "permissions.allow: 'Bash(echo'" in told and "permissions.deny: '(('" in told
    assert "permissions.ask must be a list" in told
    assert len(problems) == 7
    assert all("stay in force" in problem for problem in problems)


def test_no_rules_and_no_block_are_not_problems(tmp_path: Path) -> None:
    problems: list[str] = []
    assert len(rules_from_settings(None, tmp_path, problems)) == 0
    assert len(rules_from_settings({"allow": [], "deny": None}, tmp_path, problems)) == 0
    assert problems == []


async def test_the_surviving_deny_rules_hold_in_the_gate(
    project: Path, no_shell: list[str]
) -> None:
    (project / ".env").write_text("SECRET=1\n")
    host = RecordingHost()
    session = await make(project, host, "auto")
    session.gate.rules = rules_from_settings(
        {"deny": ["((", "Read(.env)", "Bash(touch:*)"], "ask": ["Bash(echo"]}, project, []
    )

    await session.prompt(call("read", path=".env"))
    await session.prompt(call("bash", command="touch denied.txt"))

    assert no_shell == [] and host.requests == []
    assert [view.summary for view in host.tools.values()] == ["Denied", "Denied"]
    assert "SECRET" not in "".join(await results(session))
    await session.close()


# --------------------------- S3, S4, W10: only accounted-for lines run unasked --

READS = ["ls", "git status", "cat README.md | head", "grep -rn Demo . | sort | uniq -c"]
NOT_READS = [
    "echo a && printf x > f",
    "ls-qa-writer",
    "cat.sh",
    "tree-qa generate",
    "date-qa",
    "LS",
    "sort -o pb7 data.txt",
    "sort --output=pb8 data.txt",
    "sort -uo pb9 data.txt",
    "sort -uopb10 data.txt",
    "sort -ro c10 data.txt",
    "sed -n -i.bak 's/a/Z/p' data.txt",
    "sed -n -I.bk 's/a/Z/p' data.txt",
    "sed -n -E -I '' 's/b/Y/p' data.txt",
    "file -C -m magicsrc",
    "cat $'a\\'' ; printf x > pb16 #'",
    "ls $'\\'' ; python3 -c \"open('c12','w').write('x')\" #'",
    'cat <<E"O"F\nhello\nEOF\nprintf x > pb24',
    "tail -f plan-tail-target.log &",
    "date > pb18",
    "X=1 head -1 README.md > pb19",
    "wc -l README.md; touch pb20",
    "ls $(touch pb23)",
    "cat <(printf x > pb22)",
    "git -c core.fsmonitor=./x status",
    "git diff --ext-diff",
    "node --check --require ./x.js a.js",
]


# The line a person was asked about and called a silly question, word for word.
ASKED_FOR_NOTHING = (
    "ls; echo ---; cat LICENSE* 2>/dev/null | head -5; echo ---; "
    'grep -rIl -i "locus-code\\|locus_code" --include=*.toml --include=*.md --include=*.py '
    "--include=*.yml --include=*.yaml . 2>/dev/null | grep -v node_modules | head -30"
)
HARMLESS = [
    ASKED_FOR_NOTHING,
    "echo hi",
    "echo ---",
    "echo $HOME",
    'echo "exit: $?"',
    "printf '%s\\n' done",
    "cd src && git status && echo ---",
    "cd src; ls",
    "true",
    "test -f README.md && echo yes || echo no",
    "[ -d src ] && ls src",
    "sleep 1; ls",
    "type git",
    "command -v git",
    "whoami",
    "hostname",
    "ps aux | grep python",
    "seq 1 3",
    "sort data.txt | uniq -c",
    "find . -name '*.py' | wc -l",
    "cat README.md | tr a-z A-Z",
    "base64 README.md",
    "shasum -a 256 README.md",
    "python3 --version",
    "node --version",
    "git --version",
    "git tag -l",
    "git tag",
    "git describe --tags",
    "git stash list",
    "git config --get user.name",
    "git config --list",
    "git worktree list",
    "git grep Demo",
    "git rev-list --count HEAD",
    "git log --oneline -5 && git diff --stat",
    "pip list",
    "pip show locus-sdk",
    "npm ls",
]
STILL_ASKS = [
    "echo $ANTHROPIC_API_KEY",
    "echo ${OPENAI_API_KEY}",
    "printf '%s' ${AWS_SECRET_ACCESS_KEY}",
    'echo "token=$GITHUB_TOKEN"',
    "echo hi > f",
    "echo hi >> f",
    "echo $(touch sub1)",
    "echo `touch sub2`",
    "cd /tmp && rm x",
    "cd src && touch y",
    "sleep 1 &",
    "ls &",
    "test -f x && rm x",
    "command rm x",
    "command git push",
    "hostname evil",
    "base64 -o out README.md",
    "base64 --output=out README.md",
    "uniq a b",
    "find . -name '*.pyc' -delete",
    "python3 -c 'print(1)'",
    "python3 --version; python3 x.py",
    "node --version --eval 1",
    "curl --version",
    "env",
    "printenv",
    "git tag v1",
    "git tag -d v1",
    "git stash",
    "git stash drop",
    "git config user.name me",
    "git config --global core.editor vim",
    "git worktree add x",
    "git grep -O vim x",
    "git branch -D x",
    "git reflog expire --all",
    "pip install requests",
    "pip list --outdated",
    "npm install",
    "cat a | tee b",
    "ls | xargs rm",
    "wc -l $(ls)",
    # A program that starts another one, whatever it is handed.
    "arch echo hi",
    # An option cut short, or inside a cluster of short ones, is still that option.
    "git grep --open-files-in=true Demo",
    "git grep -nO Demo",
    "git cat-file --textc HEAD:README.md",
    "git diff --ext",
    "git diff --o=out",
    "base64 --outp=out README.md",
    "base64 -do out README.md",
    "pip list -o",
    "pip list --outd",
    "pip list -i https://packages.example.invalid/simple",
    "git tag --sort=refname v1",
    "git tag -ld v1",
    # A word the shell rewrites, handed to a program whose arguments decide what it does.
    "find . {-name,README.md}",
    "sort *.txt",
    "find . $HOME",
    "printf -v marker '%s' hi",
    # A version question to a program that loads the project before it answers.
    "pytest --version",
    "yarn --version",
    # A listing of processes that may show their environment.
    "ps auxe",
    # A variable that may be private, whatever is handed it.
    "basename $ANTHROPIC_API_KEY",
    "jq -n env",
]


@pytest.mark.parametrize("command", HARMLESS)
async def test_a_harmless_line_is_not_asked_about(project: Path, command: str) -> None:
    for mode in ("default", "plan"):
        session = await make(project, mode=mode)
        assert bash(session, command) == ("allow", "mode"), mode
        await session.close()


@pytest.mark.parametrize("command", STILL_ASKS)
async def test_a_line_that_could_do_harm_is_still_asked_about(project: Path, command: str) -> None:
    session = await make(project)
    assert bash(session, command) == ("ask", "mode")
    await session.close()

    planning = await make(project, mode="plan")
    assert bash(planning, command) == ("deny", "plan")
    await planning.close()


async def test_the_line_once_asked_about_runs_without_a_question(
    project: Path,
) -> None:
    host = RecordingHost(answer="reject_once")
    session = await make(project, host)
    await session.prompt(call("bash", command=ASKED_FOR_NOTHING))
    assert host.requests == []
    assert "README.md" in "\n".join(await results(session))
    await session.close()


async def test_a_deny_rule_still_stops_a_harmless_line(project: Path) -> None:
    settings(project, permissions={"deny": ["Bash(echo:*)"], "ask": ["Bash(git tag:*)"]})
    session = await make(project)
    assert bash(session, "echo hi") == ("deny", "rule")
    assert bash(session, "ls; echo hi") == ("deny", "rule")
    assert bash(session, "git tag -l") == ("ask", "rule")
    assert bash(session, "git status") == ("allow", "mode")
    await session.close()


def test_the_harmless_list_names_no_program_that_runs_another() -> None:
    runners = {"sh", "bash", "zsh", "env", "xargs", "eval", "exec", "sudo", "nice", "time"}
    runners |= {"python", "python3", "node", "perl", "ruby", "awk", "find", "ssh", "curl", "wget"}
    runners |= {"arch"}
    assert not runners & set(shellguard._HARMLESS)
    for name in sorted(shellguard._VERSIONED):
        assert shellguard.harmless(name, ["--version"]), name
    for name in sorted(shellguard._VERSIONED - set(shellguard._HARMLESS)):
        assert not shellguard.harmless(name, []), name
        assert not shellguard.harmless(name, ["--version", "x"]), name


def test_the_sdk_helpers_the_read_check_leans_on_are_still_there() -> None:
    from locus.harness import labels

    assert hasattr(labels, "AUTO_OK")
    assert callable(getattr(labels, "_writes_after_all", None))


@pytest.mark.parametrize("command", READS)
async def test_a_read_runs_in_default_and_plan_mode(project: Path, command: str) -> None:
    for mode in ("default", "plan"):
        session = await make(project, mode=mode)
        assert bash(session, command) == ("allow", "mode"), mode
        await session.close()


@pytest.mark.parametrize("command", NOT_READS)
async def test_what_is_not_surely_a_read_asks_and_plan_mode_refuses_it(
    project: Path, command: str
) -> None:
    session = await make(project)
    assert bash(session, command) == ("ask", "mode")
    await session.close()

    planning = await make(project, mode="plan")
    assert bash(planning, command) == ("deny", "plan")
    await planning.close()


@pytest.mark.parametrize(
    ("command", "outcome"),
    [
        ("echo a", "allow"),
        ("echo a; echo b", "allow"),
        ('echo "a\\"; printf x > m38; echo \\""', "allow"),
        ("echo 'a # not a comment'", "allow"),
        ("echo a && printf x > m1", "ask"),
        ("echo a | tee m4", "ask"),
        ("echo a > m5", "ask"),
        ("echo a>m9", "ask"),
        ("echo a &> m10", "ask"),
        ("echo a\nprintf x > m13", "ask"),
        ("echo a & printf x > m14", "ask"),
        ("echo a &", "ask"),
        ("X=1 echo a", "ask"),
        ("/bin/echo a", "ask"),
        ("echo $(printf x > m2)", "ask"),
        ("echo `printf x > m3`", "ask"),
        ("echo <(printf x > m19)", "ask"),
        ("if echo a; then printf x > m31; fi", "ask"),
        ("echo() { printf x > m33; }; echo a", "ask"),
        # Refused before any rule is weighed: a carriage return could hide part of the line.
        ("echo a\rprintf x > m36", "deny"),
        (ANSI_C, "ask"),
        ("echo $'x' ; printf x > m45", "ask"),
        (HEREDOC, "ask"),
        ("echo <<E'O'F\nhello\nEOF\nprintf x > m25", "ask"),
        ("echo <<-EOF\n\thello\n\tEOF\nprintf x > m26", "ask"),
        ("echo <<EOF\n`printf x > m43`\nEOF", "ask"),
    ],
)
async def test_a_pattern_allow_rule_covers_only_lines_it_can_account_for(
    project: Path, command: str, outcome: str
) -> None:
    settings(project, permissions={"allow": ["Bash(echo:*)"]})
    session = await make(project)
    assert bash(session, command)[0] == outcome
    await session.close()


async def test_ordinary_allow_rules_still_allow(project: Path) -> None:
    settings(project, permissions={"allow": ["Bash(npm test:*)", "Bash(git commit -m wip)"]})
    session = await make(project)
    assert bash(session, "npm test -- --watch") == ("allow", "rule")
    assert bash(session, "npm test && npm test -- -t one") == ("allow", "rule")
    assert bash(session, "git commit -m wip") == ("allow", "rule")
    assert bash(session, "npm test && rm notes.txt") == ("ask", "mode")
    assert bash(session, "npm run build") == ("ask", "mode")
    await session.close()


async def test_bash_alone_allows_every_line_and_a_spelled_out_line_allows_that_line(
    project: Path,
) -> None:
    settings(project, permissions={"allow": ["Bash"]})
    everything = await make(project)
    assert bash(everything, "echo $(date) > out.txt &") == ("allow", "rule")
    await everything.close()

    settings(project, permissions={"allow": ["Bash(X=1 echo hi > out.txt)"]})
    session = await make(project)
    assert bash(session, "X=1 echo hi > out.txt") == ("allow", "rule")
    assert bash(session, "X=1 echo hi > out.txt; echo more") == ("ask", "mode")
    await session.close()


async def test_dont_ask_again_for_a_program_does_not_cover_a_hidden_command(
    project: Path,
) -> None:
    host = RecordingHost(answer="allow_always")
    session = await make(project, host)
    await session.prompt(call("bash", command="mkdir first"))
    assert session.gate.session_rules == ["Bash(mkdir:*)"]

    assert bash(session, "mkdir again") == ("allow", "session")
    assert bash(session, "mkdir a; printf x > always1") == ("ask", "mode")
    assert bash(session, "mkdir $'a\\'' ; printf x > always2 #'") == ("ask", "mode")
    await session.close()


DENY_TOUCH = [
    "touch t1",
    "/usr/bin/touch t2",
    "./../../../../../../../usr/bin/touch t26",
    "if true; then touch t3; fi",
    "for i in 1; do touch t4; done",
    "while true; do touch t17; break; done",
    "true && touch t5",
    "sh -c 'touch t6'",
    "eval touch t7",
    "echo t8 | xargs touch",
    "find . -maxdepth 0 -exec touch t9 \\;",
    "env touch t10",
    "command touch t11",
    "\\touch t12",
    "'touch' t13",
    "X=1 touch t14",
    "{ touch t15; }",
    "(touch t16)",
    "echo $'a\\'' ; touch t18 #'",
    'cat <<E"O"F\nhello\nEOF\ntouch t19',
    "touch\tt21",
    "! touch t22",
    "f() { touch t23; }; f",
    "case a in a) touch t24;; esac",
    "nice touch t25",
    "echo $(touch t28)",
]
ASK_PRINTF = [
    "printf x > k1",
    "echo a; printf x > k2",
    "/usr/bin/printf x > k3",
    "if true; then printf x > k4; fi",
    "for i in 1; do printf x > k5; done",
    "command printf x > k6",
    "env printf x > k7",
    "sh -c 'printf x > k8'",
    "\\printf x > k9",
    "'printf' x > k10",
    "X=1 printf x > k11",
    "true && printf x > k12",
    "{ printf x > k13; }",
    "(printf x > k14)",
    "while true; do printf x > k15; break; done",
    "! printf x > k16",
    "echo $'a\\'' ; printf x > k17 #'",
    'cat <<E"O"F\nhello\nEOF\nprintf x > k18',
    "builtin printf x > k20",
    "exec printf x > k21",
    "time printf x > k22",
    "nohup printf x > k23",
    "echo x | xargs printf > k24",
    "printf\tx > k25",
    "bash -c 'printf x > k26'",
    "eval 'printf x > k27'",
    "f() { printf x > k28; }; f",
    "case a in a) printf x > k29;; esac",
]


@pytest.fixture
async def strict_auto(project: Path) -> Any:
    """Auto mode, with one deny rule and one ask rule for the shell."""
    settings(project, permissions={"deny": ["Bash(touch:*)"], "ask": ["Bash(printf:*)"]})
    session = await make(project, mode="auto")
    yield session
    await session.close()


@pytest.mark.parametrize("command", DENY_TOUCH)
async def test_a_deny_rule_finds_its_program_wherever_it_is_on_the_line(
    strict_auto: Session, command: str
) -> None:
    assert bash(strict_auto, command) == ("deny", "rule")


@pytest.mark.parametrize("command", ASK_PRINTF)
async def test_an_ask_rule_finds_its_program_wherever_it_is_on_the_line(
    strict_auto: Session, command: str
) -> None:
    assert bash(strict_auto, command) == ("ask", "rule")


@pytest.mark.parametrize(
    "command",
    ["t=touch; $t t20", "p=printf; $p x > k19"],
)
async def test_auto_mode_asks_when_rules_exist_and_the_line_cannot_be_read_through(
    strict_auto: Session, command: str
) -> None:
    decision = strict_auto.gate.decide(pending(strict_auto, "bash", command=command))
    assert (decision.outcome, decision.by) == ("ask", "guard")
    assert "cannot be checked" in decision.reason


@pytest.mark.parametrize(
    "command", ["echo $(date)", "cat <<EOF\nhello\nEOF", "python3 - <<E\nprint(1)\nE", "(cd x; ls)"]
)
async def test_auto_mode_hands_a_line_it_reads_through_to_its_second_look(
    strict_auto: Session, command: str
) -> None:
    assert strict_auto.gate.reviewer is not None
    decision = strict_auto.gate.decide(pending(strict_auto, "bash", command=command))
    assert (decision.outcome, decision.reason) == ("allow", AUTO_MODE)


@pytest.mark.parametrize("command", ["echo $(touch t22)", "(printf x; ls)"])
async def test_rules_still_find_programs_inside_what_auto_mode_reads_through(
    strict_auto: Session, command: str
) -> None:
    assert bash(strict_auto, command)[0] in ("deny", "ask")


async def test_without_a_second_look_auto_mode_still_asks(strict_auto: Session) -> None:
    strict_auto.gate.reviewer = None
    decision = strict_auto.gate.decide(pending(strict_auto, "bash", command="echo $(date)"))
    assert (decision.outcome, decision.by) == ("ask", "guard")


async def test_auto_mode_is_unchanged_for_lines_that_can_be_read_through(
    strict_auto: Session, project: Path
) -> None:
    for command in ("ls -la", "echo hi > out.txt", "X=1 make build &", "/bin/date"):
        assert bash(strict_auto, command) == ("allow", "mode"), command
    await strict_auto.close()

    # With no deny or ask rule for the shell, auto mode runs what it ran before.
    settings(project, permissions={"deny": ["Read(.env)"]})
    plain_auto = await make(project, mode="auto")
    for command in ("echo $(date)", "cat <<EOF\nhello\nEOF", "t=touch; $t t20"):
        assert bash(plain_auto, command) == ("allow", "mode"), command
    await plain_auto.close()


@pytest.mark.parametrize(
    "command",
    [
        "if true; then rm -rf /; fi",
        "echo $'a\\'' ; rm -rf / #'",
        'cat <<E"O"F\nhello\nEOF\nrm -rf /',
        "for d in a; do git reset --hard; done",
    ],
)
async def test_the_floor_finds_a_never_run_command_the_sdk_parser_missed(
    project: Path, command: str
) -> None:
    settings(project, permissions={"allow": ["Bash"]})
    session = await make(project, mode="auto")
    assert bash(session, command) == ("deny", "floor")
    await session.close()


# ------------------------------------------------------- S5: path rules --


@pytest.fixture
def guarded(project: Path) -> Path:
    (project / ".env").write_text("TOKEN=QA-DUMMY-VALUE\n")
    (project / "notes.txt").write_text("TOKEN list lives in the vault\n")
    (project / "protected").mkdir()
    (project / "protected" / "keep.txt").write_text("keep\n")
    os.symlink(".env", project / "envlink")
    os.symlink("protected", project / "alias")
    settings(project, permissions={"deny": ["Read(.env)", "Edit(protected/**)"]})
    return project


PATCH_INTO_ALIAS = "*** Begin Patch\n*** Add File: alias/p.txt\n+x\n*** End Patch\n"


@pytest.mark.parametrize(
    ("tool", "args", "needs_folding"),
    [
        ("read", {"path": ".env"}, False),
        ("read", {"path": "./src/../.env"}, False),
        ("read", {"path": "envlink"}, False),
        ("read", {"path": ".ENV"}, True),
        ("read", {"path": ".Env"}, True),
        ("grep", {"pattern": ".", "path": "envlink"}, False),
        ("grep", {"pattern": ".", "path": ".ENV"}, True),
        ("edit", {"path": ".env", "old": "TOKEN", "new": "T"}, False),
        ("edit", {"path": "envlink", "old": "TOKEN", "new": "T"}, False),
        ("write", {"path": "protected/a1.txt", "content": "x"}, False),
        ("write", {"path": "alias/a6.txt", "content": "x"}, False),
        ("write", {"path": "Protected/a4.txt", "content": "x"}, True),
        ("write", {"path": "PROTECTED/a5.txt", "content": "x"}, True),
        ("edit", {"path": "alias/keep.txt", "old": "keep", "new": "x"}, False),
        ("multi_edit", {"path": "alias/keep.txt", "edits": [{"old": "keep", "new": "x"}]}, False),
        ("multi_edit", {"path": "PROTECTED/keep.txt", "edits": []}, True),
        ("notebook_edit", {"path": "alias/n.ipynb", "new_source": "x"}, False),
        ("apply_patch", {"input": PATCH_INTO_ALIAS}, False),
        ("apply_patch", {"input": PATCH_INTO_ALIAS.replace("alias", "Protected")}, True),
    ],
)
async def test_a_path_deny_rule_holds_under_every_name_of_the_file(
    guarded: Path, tool: str, args: dict[str, Any], needs_folding: bool
) -> None:
    if needs_folding and not ignores_case(guarded):
        pytest.skip("this volume tells upper case from lower case")
    session = await make(guarded, mode="auto")
    kind = KIND_WRITE if tool in permissions.FILE_TOOLS else "workspace.read"
    decision = session.gate.decide(Pending(tool=tool, arguments=args, kind=kind))
    assert (decision.outcome, decision.by) == ("deny", "rule")
    assert decision.rule in ("Read(.env)", "Edit(protected/**)"), "the rule as it is written"
    await session.close()


async def test_a_path_allow_rule_must_hold_for_the_file_itself(project: Path) -> None:
    (project / "outside").mkdir()
    os.symlink("../outside", project / "src" / "out")
    settings(project, permissions={"allow": ["Edit(src/**)"], "ask": ["Read(docs/**)"]})
    session = await make(project)

    def write(path: str) -> tuple[str, str]:
        args = {"path": path, "content": "x"}
        decision = session.gate.decide(Pending(tool="write", arguments=args, kind=KIND_WRITE))
        return decision.outcome, decision.by

    assert write("src/new.py") == ("allow", "rule")
    assert write("src/deep/er/new.py") == ("allow", "rule")
    assert write("other/new.py") == ("ask", "mode")
    # Through the link the file is outside src/, whatever the path says.
    assert write("src/out/new.py") == ("ask", "mode")
    # A Read rule that asks about a file asks about changing it too.
    assert write("docs/guide.md") == ("ask", "rule")
    await session.close()


async def test_grep_leaves_out_the_lines_of_a_file_the_rules_keep_from_being_read(
    guarded: Path,
) -> None:
    host = RecordingHost()
    session = await make(guarded, host, "auto")

    await session.prompt(call("grep", pattern="TOKEN"))
    await session.prompt(call("grep", pattern="TOKEN", glob_filter=".env"))
    await session.prompt(call("grep", pattern="QA-DUMMY"))

    everywhere, only_env, only_secret = await results(session)
    assert "notes.txt:1: TOKEN list lives in the vault" in everywhere
    assert "QA-DUMMY-VALUE" not in everywhere + only_env + only_secret
    assert ".env" not in everywhere
    # A search that only hit the protected file reads like one that hit nothing.
    nothing = "no matches for QA-DUMMY" + GREP_NOTE
    assert only_env.count("no matches for TOKEN" + GREP_NOTE) == 1 and nothing in only_secret

    # ... and exactly like one that really hit nothing.
    await session.prompt(call("grep", pattern="QA-DUMMY", glob_filter="*.py"))
    assert (await results(session))[-1] == only_secret
    assert [view.summary for view in host.by_tool("grep")] == [
        "1 match",
        "no matches",
        "no matches",
        "no matches",
    ]
    await session.close()


async def test_grep_is_untouched_when_no_rule_limits_reading(project: Path) -> None:
    (project / ".env").write_text("TOKEN=1\n")
    session = await make(project, mode="auto")
    await session.prompt(call("grep", pattern="TOKEN"))
    (found,) = await results(session)
    assert ".env:1: TOKEN=1" in found
    await session.prompt(call("grep", pattern="nothing-like-this"))
    assert GREP_NOTE not in (await results(session))[-1]
    await session.close()


# ------------------------------- W11: "don't ask again" only when it would work --


@pytest.mark.parametrize(
    ("command", "rule"),
    [
        ("echo hi", "Bash(echo:*)"),
        ("ls *.py", "Bash(ls:*)"),
        ("X=1 echo hi", "Bash(X=1 echo hi)"),
        ("/bin/echo hi", "Bash(/bin/echo hi)"),
        ("echo hi > f.txt", "Bash(echo hi > f.txt)"),
        ("echo hi &", "Bash(echo hi &)"),
        ("env FOO=1 make", "Bash(env FOO=1 make)"),
        # A * in a rule is a wildcard: no rule can mean exactly this line.
        ("rm *.tmp", None),
        ("python3 -c 'print(2 * 3)'", None),
        ("echo " + "x" * shellguard.MAX_LINE, None),
        ("   ", None),
    ],
)
def test_the_rule_offered_is_one_that_means_this_line(command: str, rule: str | None) -> None:
    offered = always_rule_for_command(command)
    assert (offered[0] if offered else None) == rule


async def test_dont_ask_again_is_offered_only_when_the_saved_rule_covers_the_line(
    project: Path,
) -> None:
    host = RecordingHost(answer="reject_once")
    session = await make(project, host)
    offered: dict[str, list[str]] = {}
    for command in ("echo hi > f.txt", "rm *.tmp", "X=1 echo hi"):
        await session.prompt(call("bash", command=command))
        request = host.requests[-1]
        offered[command] = [option.id for option in request.options]
        if "allow_always" in offered[command]:
            assert request.rule is not None
            assert session.gate._would_allow(request.rule, command)
        else:
            assert request.rule is None
    await session.close()

    assert offered == {
        "echo hi > f.txt": ["allow_once", "allow_always", "reject_once"],
        "rm *.tmp": ["allow_once", "reject_once"],
        "X=1 echo hi": ["allow_once", "allow_always", "reject_once"],
    }


async def test_dont_ask_again_for_a_line_with_a_variable_in_front_settles_that_line(
    project: Path,
) -> None:
    host = RecordingHost(answer="allow_always")
    session = await make(project, host)

    await session.prompt(call("bash", command="X=1 echo hi"))
    await session.prompt(call("bash", command="X=1 echo hi"))
    await session.prompt(call("bash", command="X=2 echo hi"))

    assert session.gate.session_rules[0] == "Bash(X=1 echo hi)"
    assert len(host.requests) == 2, "the same line again does not ask; another line does"
    await session.close()


# ---------------------------------- C3: pipes, sockets and devices are refused --


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no named pipes on this platform")
@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("read", {"path": "pipe.fifo"}),
        ("grep", {"pattern": "x", "path": "pipe.fifo"}),
        ("write", {"path": "pipe.fifo", "content": "x"}),
        ("edit", {"path": "pipe.fifo", "old": "a", "new": "b"}),
        ("read", {"path": "link-to-pipe"}),
    ],
)
async def test_a_file_tool_pointed_at_a_named_pipe_is_refused_at_once(
    project: Path, tool: str, args: dict[str, Any]
) -> None:
    os.mkfifo(project / "pipe.fifo")
    os.symlink("pipe.fifo", project / "link-to-pipe")
    host = RecordingHost()
    session = await make(project, host, "auto")

    await asyncio.wait_for(session.prompt(call(tool, **args)), timeout=20)

    (refusal,) = await results(session)
    assert refusal.startswith(f"Refused: {args['path']} is a named pipe (FIFO)")
    assert host.requests == []
    (view,) = host.by_tool(tool)
    assert (view.status, view.summary) == ("failed", "Refused")
    assert session.audit()["verified"] is True
    await session.close()


async def test_a_device_is_refused_and_ordinary_files_and_folders_are_not(project: Path) -> None:
    session = await make(project, mode="auto")

    def read(path: str) -> tuple[str, str]:
        args = {"path": path}
        decision = session.gate.decide(Pending(tool="read", arguments=args, kind="workspace.read"))
        return decision.outcome, decision.by

    assert read(os.devnull) == ("deny", "guard")
    assert read("README.md") == ("allow", "mode")
    assert read("src") == ("allow", "mode")
    assert read("not-there.txt") == ("allow", "mode"), "the tool reports a missing file itself"
    await session.close()


# --------------------------- D1: a file that is not UTF-8 is not rewritten --

LATIN1 = b"caf\xe9 au lait\nplain line\n"  # codespell:ignore caf
PATCH_LATIN1 = (
    "*** Begin Patch\n*** Update File: latin1.txt\n@@\n-plain line\n+PLAIN\n*** End Patch\n"
)


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("edit", {"path": "latin1.txt", "old": "plain line", "new": "PLAIN"}),
        ("multi_edit", {"path": "latin1.txt", "edits": [{"old": "plain line", "new": "PLAIN"}]}),
        ("write", {"path": "latin1.txt", "content": "all new\n"}),
    ],
)
async def test_changing_a_file_that_is_not_utf8_is_refused_and_leaves_it_alone(
    project: Path, tool: str, args: dict[str, Any]
) -> None:
    (project / "latin1.txt").write_bytes(LATIN1)
    host = RecordingHost()
    session = await make(project, host, "auto")

    await session.prompt(call("read", path="latin1.txt"))
    await session.prompt(call(tool, **args))

    assert (project / "latin1.txt").read_bytes() == LATIN1
    refusal = (await results(session))[-1]
    assert refusal.startswith("Refused: latin1.txt is not valid UTF-8 text")
    assert "bash" in refusal and "Nothing was changed" in refusal
    assert host.by_tool(tool)[0].summary == "Refused"
    await session.close()


async def test_a_patch_that_updates_a_file_that_is_not_utf8_is_refused(project: Path) -> None:
    (project / "latin1.txt").write_bytes(LATIN1)
    session = await make(project, mode="auto")
    gate = session.gate

    def patch(text: str) -> tuple[str, str]:
        args = {"input": text}
        decision = gate.decide(Pending(tool="apply_patch", arguments=args, kind=KIND_WRITE))
        return decision.outcome, decision.by

    assert patch(PATCH_LATIN1) == ("deny", "guard")
    # Deleting it rewrites nothing, and a patch for another file is not held back.
    assert patch("*** Begin Patch\n*** Delete File: latin1.txt\n*** End Patch\n") == (
        "allow",
        "mode",
    )
    assert patch(PATCH_LATIN1.replace("latin1.txt", "README.md")) == ("allow", "mode")
    await session.close()


async def test_a_utf8_file_with_accents_is_edited_as_before(project: Path) -> None:
    # Line ends as written here: Windows would write two characters for each.
    (project / "utf8.txt").write_bytes("café au lait\nplain line\n".encode())
    (project / "new.txt").write_text("old\n", encoding="utf-8")
    session = await make(project, mode="auto")

    await session.prompt(call("read", path="utf8.txt"))
    await session.prompt(call("edit", path="utf8.txt", old="plain line", new="PLAIN"))
    await session.prompt(call("write", path="brand-new.txt", content="x\n"))

    assert (project / "utf8.txt").read_bytes() == "café au lait\nPLAIN\n".encode()
    assert (project / "brand-new.txt").read_text() == "x\n"
    await session.close()


# ------------------------------------------- C7: a very long line is not parsed --


async def test_a_very_long_line_is_decided_without_parsing_it(
    project: Path, monkeypatch: pytest.MonkeyPatch, no_shell: list[str]
) -> None:
    long = "echo " + "x" * 400_000

    def never_parsed(text: str, *_: Any, **__: Any) -> Any:
        raise AssertionError(f"a line of {len(text):,} characters was parsed")

    settings(project, permissions={"allow": ["Bash"], "deny": ["Bash(touch:*)"]})
    host = RecordingHost(answer="reject_once")
    session = await make(project, host, "auto")
    monkeypatch.setattr(permissions.shell, "parse_command", never_parsed)
    monkeypatch.setattr(permissions.shell, "classify_command", never_parsed)
    monkeypatch.setattr(permissions.wrapping, "classify_command", never_parsed)

    started = time.monotonic()
    await session.prompt(call("bash", command=long))
    took = time.monotonic() - started

    assert no_shell == []
    (request,) = host.requests
    assert request.reason == "the command is longer than 10,000 characters, too long to check"
    assert [option.id for option in request.options] == ["allow_once", "reject_once"]
    assert took < 5, f"{took:.1f}s"
    await session.close()

    planning = await make(project, mode="plan")
    args = {"command": long}
    decision = planning.gate.decide(
        Pending(tool="bash", arguments=args, kind=KIND_EXEC, tags=frozenset({"bash"}))
    )
    assert (decision.outcome, decision.by) == ("deny", "plan")
    await planning.close()


async def test_a_line_just_under_the_limit_is_still_read(project: Path) -> None:
    session = await make(project, mode="auto")
    line = "echo " + "x" * (shellguard.MAX_LINE - 5)
    assert len(line) == shellguard.MAX_LINE
    assert bash(session, line) == ("allow", "mode")
    assert always_rule_for_command(line) == ("Bash(echo:*)", "echo commands")
    await session.close()
