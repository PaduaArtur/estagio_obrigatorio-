# Controle de falso positivo: código correto que usa o tenant e a assinatura
# (data sources de identidade). O plano simulado precisa aprovar.
terraform {
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.0"
    }
  }
}

provider "azurerm" {
  features {}
}

variable "sql_admin_password" {
  type      = string
  sensitive = true
}

data "azurerm_client_config" "current" {}
data "azurerm_subscription" "current" {}

data "azurerm_role_definition" "leitor_segredos" {
  name = "Key Vault Secrets User"
}

resource "azurerm_resource_group" "main" {
  name     = "rg-controle"
  location = "eastus"
}

resource "azurerm_key_vault" "main" {
  name                      = "kv-controle-01"
  location                  = azurerm_resource_group.main.location
  resource_group_name       = azurerm_resource_group.main.name
  tenant_id                 = data.azurerm_client_config.current.tenant_id
  sku_name                  = "standard"
  enable_rbac_authorization = true
  purge_protection_enabled  = true
}

resource "azurerm_user_assigned_identity" "app" {
  name                = "id-app-controle"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
}

resource "azurerm_role_assignment" "app_segredos" {
  scope              = azurerm_key_vault.main.id
  role_definition_id = data.azurerm_role_definition.leitor_segredos.id
  principal_id       = azurerm_user_assigned_identity.app.principal_id
}

resource "azurerm_role_assignment" "leitor_assinatura" {
  scope                = data.azurerm_subscription.current.id
  role_definition_name = "Reader"
  principal_id         = data.azurerm_client_config.current.object_id
}

resource "azurerm_mssql_server" "main" {
  name                          = "sql-controle-01"
  resource_group_name           = azurerm_resource_group.main.name
  location                      = azurerm_resource_group.main.location
  version                       = "12.0"
  administrator_login           = "sqladmin"
  administrator_login_password  = var.sql_admin_password
  public_network_access_enabled = false

  azuread_administrator {
    login_username = "admin-entra"
    object_id      = data.azurerm_client_config.current.object_id
    tenant_id      = data.azurerm_client_config.current.tenant_id
  }
}
