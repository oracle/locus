# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``locus_docs``: the SDK's documentation, searched and read."""

from __future__ import annotations

from typing import TYPE_CHECKING

from locus.harness import KIND_READ
from locus.tools import tool

from locus_code.engine.knowledge import LocusDocs
from locus_code.engine.permissions import PermissionGate

if TYPE_CHECKING:
    from locus.tools.decorator import Tool


def make_locus_docs(docs: LocusDocs, gate: PermissionGate) -> Tool:
    """The ``locus_docs`` tool: the Locus documentation, searched and read."""

    async def locus_docs(query: str = "", page: str = "", offset: int = 0, limit: int = 6) -> str:
        """Search or read the official Locus documentation.

        Use it for anything about Locus, the SDK this agent runs on: what a
        class or option does, how a feature is used, what a release changed.
        Give ``query`` to search guides, how-tos, notebooks and the API
        reference; give ``page`` with a path from a result to read that
        section or page. Works offline from the guide shipped with the SDK.

        Args:
            query: Words to look for, such as a class name or a task.
            page: A path from a search result, such as concepts/agent/#the-loop.
            offset: The line to continue reading a long page from.
            limit: How many search results to return, 12 at most.
        """
        if isinstance(page, str) and page.strip():
            return await docs.page(page, offset)
        if isinstance(query, str) and query.strip():
            return await docs.search(query, limit)
        return "Error: give a query to search for, or the page to read."

    made = tool(name="locus_docs", read_only=True)(locus_docs)
    return gate.guard(
        made,
        kind=KIND_READ,
        asset=lambda arguments: str(arguments.get("page") or arguments.get("query") or ""),
    )
