import json
import os
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client


async def call_mcp_tool(
    tool_name: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    server_url = os.getenv(
        "MCP_SERVER_URL",
        "http://127.0.0.1:8001/mcp",
    )
    access_token = os.getenv("MCP_ACCESS_TOKEN")
    if not access_token:
        raise ValueError("MCP_ACCESS_TOKEN is not configured")

    async with streamablehttp_client(
        server_url,
        headers={"Authorization": f"Bearer {access_token}"},
    ) as (read_stream, write_stream, _):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            result = await session.call_tool(tool_name, arguments)

    if result.isError:
        messages = [
            item.text
            for item in result.content
            if getattr(item, "text", None)
        ]
        raise RuntimeError(
            f"MCP tool {tool_name!r} failed: "
            + ("; ".join(messages) or "unspecified tool error")
        )

    structured_content = result.structuredContent
    if structured_content is not None:
        if not isinstance(structured_content, dict):
            raise TypeError(
                f"MCP tool {tool_name!r} returned a non-object result"
            )
        return structured_content

    text = "\n".join(
        item.text
        for item in result.content
        if getattr(item, "text", None)
    )
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as error:
        raise ValueError(
            f"MCP tool {tool_name!r} did not return a JSON object"
        ) from error
    if not isinstance(parsed, dict):
        raise TypeError(f"MCP tool {tool_name!r} returned a non-object result")
    return parsed
