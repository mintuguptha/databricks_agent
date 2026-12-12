variable "subscription_id" {
  description = "Azure subscription used by the AzureRM provider."
  type        = string
}

variable "resource_group_name" {
  description = "Name of the resource group Terraform creates for this test deployment."
  type        = string
  default     = "rg-databricks-self-healing-test"
}

variable "location" {
  description = "Azure region for the resource group and App Service plan."
  type        = string
  default     = "centralindia"
}

variable "app_service_plan_name" {
  description = "Name of the shared Linux App Service plan."
  type        = string
  default     = "asp-databricks-self-healing-test"
}

variable "agent_app_name" {
  description = "Globally unique name for the FastAPI agent Web App."
  type        = string

  validation {
    condition     = length(var.agent_app_name) >= 2 && length(var.agent_app_name) <= 60 && can(regex("^[A-Za-z0-9-]+$", var.agent_app_name))
    error_message = "Use 2-60 letters, numbers, or hyphens for the agent Web App name."
  }
}

variable "mcp_app_name" {
  description = "Globally unique name for the MCP server Web App."
  type        = string

  validation {
    condition     = length(var.mcp_app_name) >= 2 && length(var.mcp_app_name) <= 60 && can(regex("^[A-Za-z0-9-]+$", var.mcp_app_name))
    error_message = "Use 2-60 letters, numbers, or hyphens for the MCP Web App name."
  }
}
