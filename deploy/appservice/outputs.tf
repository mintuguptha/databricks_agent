output "agent_url" {
  description = "FastAPI webhook base URL."
  value       = "https://${azurerm_linux_web_app.agent.default_hostname}"
}

output "mcp_url" {
  description = "MCP Streamable HTTP endpoint."
  value       = "https://${azurerm_linux_web_app.mcp.default_hostname}/mcp"
}
