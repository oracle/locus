# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The engine as an Agent Client Protocol agent.

This is the adapter between the wire and :class:`~locus_code.engine.session.Session`:
it turns protocol requests into session calls and what a session reports into
``session/update`` notifications. The contract it implements is
``docs/code/protocol.md``. Nothing here decides anything about the agent's work.
"""

from locus_code.engine.acp_agent.agent import LocusCodeAgent
from locus_code.engine.acp_agent.content import _block, _tool_meta
from locus_code.engine.acp_agent.host import AcpHost
from locus_code.engine.acp_agent.options import config_options, mode_state
from locus_code.engine.acp_agent.stdio import serve

__all__ = [
    "AcpHost",
    "LocusCodeAgent",
    "_block",
    "_tool_meta",
    "config_options",
    "mode_state",
    "serve",
]
