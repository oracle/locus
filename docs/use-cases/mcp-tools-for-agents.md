---
title: MCP tools for Python agents
description: "Use Model Context Protocol (MCP) servers as tools for Python agents, and publish your own agent's tools over MCP to Claude Desktop, Cline and others."
---

# MCP tools for Python agents

[MCP](https://modelcontextprotocol.io), the Model Context Protocol, lets a tool
built once be called by any agent or desktop client. The SDK speaks it both
ways:

- **Consume:** `MCPClient` turns an MCP server's tools into SDK tools, so your
  agent can use a billing service, a ticket system or a threat-intel feed it
  did not ship.
- **Publish:** `LocusMCPServer` and `locus mcp serve` expose your agent's tools
  over MCP, so Claude Desktop, Cline or another agent can call them.

{{ locus_diagram mcp-both-ways }}

Top: `MCPClient` turns a server's tools into ordinary SDK tools for your agent.
Bottom: `LocusMCPServer`, or `locus mcp serve`, publishes the agent's tools,
plus `run_agent`, to any MCP client.

## Use an MCP server's tools

```bash
pip install "locus-sdk[mcp]"
```

```python
from locus.agent import Agent
from locus.integrations.fastmcp import MCPClient

ti = MCPClient(server_command=["python", "-m", "ti_feed.mcp_server"])  # or base_url= for HTTP
await ti.connect()

agent = Agent(
    model="oci:openai.gpt-5.5",
    tools=ti.to_locus_tools(await ti.list_tools()),
    system_prompt="Triage the alert. Enrich every indicator before you act.",
)
result = await agent.arun("Is 198.51.100.23 a known malicious endpoint?")
```

The imported tools keep their schemas and descriptions, and the agent treats
them like any other tool. Remote servers that need sign-in are covered by
OAuth 2.1 support, and include, exclude and prefix rules let two servers mount
side by side without name clashes.

## Publish your tools over MCP

One command serves an agent, or a module of `@tool` functions:

```bash
pip install "locus-sdk[mcp]" fastmcp
locus mcp serve app.py:agent                                   # stdio, for desktop clients
locus mcp serve billing_tools --transport http --port 8000 --path /mcp
```

Then point a desktop client at it, for example in Claude Desktop's
`claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "support": {"command": "locus", "args": ["mcp", "serve", "/srv/app.py:agent"]}
  }
}
```

## Keep side effects behind the gate

An MCP tool can do anything its server can: refund, deploy, delete. Calling it
through MCP does not make it safe. Route consequential actions through the
[admission gate](../concepts/control-layer.md) so your policy decides whether
they run, whoever the caller is. For two SDK agents talking across processes,
[A2A](../concepts/multi-agent/a2a.md) is the better fit than MCP.

## Go further

- [MCP](../concepts/mcp.md): transports, OAuth 2.1, elicitation, tracing across
  the hop, and everything `locus mcp serve` accepts
- [Tools](../concepts/tools.md): writing the tools you publish
- [A2A protocol](../concepts/multi-agent/a2a.md): agent-to-agent calls across
  services
