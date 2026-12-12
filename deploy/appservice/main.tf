terraform {
  required_version = ">= 1.6.0"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.0"
    }
  }
}

provider "azurerm" {
  subscription_id = var.subscription_id

  features {}
}

resource "azurerm_resource_group" "self_healing" {
  name     = var.resource_group_name
  location = var.location
}

resource "azurerm_service_plan" "self_healing" {
  name                = var.app_service_plan_name
  location            = azurerm_resource_group.self_healing.location
  resource_group_name = azurerm_resource_group.self_healing.name
  os_type             = "Linux"
  sku_name            = "B1"
}

resource "azurerm_linux_web_app" "agent" {
  name                = var.agent_app_name
  location            = azurerm_resource_group.self_healing.location
  resource_group_name = azurerm_resource_group.self_healing.name
  service_plan_id     = azurerm_service_plan.self_healing.id
  https_only          = true

  site_config {
    always_on           = true
    ftps_state          = "Disabled"
    minimum_tls_version = "1.2"
    app_command_line    = "python -m uvicorn agent.webhook:app --host 0.0.0.0 --port 8000"

    application_stack {
      python_version = "3.12"
    }
  }

  lifecycle {
    ignore_changes = [app_settings]
  }
}

resource "azurerm_linux_web_app" "mcp" {
  name                = var.mcp_app_name
  location            = azurerm_resource_group.self_healing.location
  resource_group_name = azurerm_resource_group.self_healing.name
  service_plan_id     = azurerm_service_plan.self_healing.id
  https_only          = true

  site_config {
    always_on           = true
    ftps_state          = "Disabled"
    minimum_tls_version = "1.2"
    app_command_line    = "python -m uvicorn agent.mcp_server:app --host 0.0.0.0 --port 8000"

    application_stack {
      python_version = "3.12"
    }
  }

  lifecycle {
    ignore_changes = [app_settings]
  }
}
