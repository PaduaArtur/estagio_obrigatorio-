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

# Defeito: chave de bloco não fechada (erro de sintaxe HCL).
resource "azurerm_storage_account" "st" {
  name                     = "stdefeitosintaxe01"
  resource_group_name      = azurerm_resource_group.rg.name
  location                 = azurerm_resource_group.rg.location
  account_tier             = "Standard"
  account_replication_type = "LRS"
