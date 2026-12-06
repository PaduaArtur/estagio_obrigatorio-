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

# Defeito: referência a um recurso que não foi declarado.
resource "azurerm_service_plan" "plano" {
  name                = "asp-defeito"
  resource_group_name = azurerm_resource_group.inexistente.name
  location            = azurerm_resource_group.rg.location
  os_type             = "Linux"
  sku_name            = "B1"
}
