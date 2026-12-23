# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The tools Locus Code adds to the SDK's coding harness.

The harness brings the file, search, shell and task-list tools. These are the
ones that need a person or a session: asking a question, presenting a plan,
fetching a page through the gate, delegating to a subagent, and reading the
files a skill comes with.
"""

from locus_code.engine.tools.ask import answer_lines, make_ask_user
from locus_code.engine.tools.base import MAIN_ONLY
from locus_code.engine.tools.docs import make_locus_docs
from locus_code.engine.tools.extra import EXPLAINED, UNSANDBOXED, Extra, extend
from locus_code.engine.tools.plan import make_enter_plan_mode, make_exit_plan_mode
from locus_code.engine.tools.schemas import inline_refs, make_portable
from locus_code.engine.tools.skills import make_skill_file
from locus_code.engine.tools.subagents import (
    SUBAGENT_STEPS,
    agent_effort,
    make_list_agents,
    make_task,
    subagent_specs,
)
from locus_code.engine.tools.web import make_web_fetch, make_web_search

__all__ = [
    "EXPLAINED",
    "MAIN_ONLY",
    "SUBAGENT_STEPS",
    "UNSANDBOXED",
    "Extra",
    "agent_effort",
    "answer_lines",
    "extend",
    "inline_refs",
    "make_ask_user",
    "make_enter_plan_mode",
    "make_exit_plan_mode",
    "make_list_agents",
    "make_locus_docs",
    "make_portable",
    "make_skill_file",
    "make_task",
    "make_web_fetch",
    "make_web_search",
    "subagent_specs",
]
