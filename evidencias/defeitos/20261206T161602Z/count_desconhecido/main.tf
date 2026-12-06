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

resource "azurerm_resource_group" "rg" {
  name     = "rg-defeito"
  location = "eastus"
}

# Defeito: count depende de um atributo que só é conhecido no apply.
# terraform validate aceita; o plano não consegue decidir quantas instâncias criar.
resource "azurerm_storage_account" "st" {
  count                    = length(azurerm_resource_group.rg.id) > 0 ? 1 : 0
  name                     = "stdefeitocount01"
  resource_group_name      = azurerm_resource_group.rg.name
  location                 = azurerm_resource_group.rg.location
  account_tier             = "Standard"
  account_replication_type = "LRS"
}
