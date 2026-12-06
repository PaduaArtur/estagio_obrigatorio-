# Defeito: disco gerenciado com criptografia em repouso desabilitada.
# Usa o azurerm 3.x, a última série em que encryption_settings aceita "enabled".
terraform {
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 3.117"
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

resource "azurerm_managed_disk" "dados" {
  name                 = "disk-defeito"
  location             = azurerm_resource_group.rg.location
  resource_group_name  = azurerm_resource_group.rg.name
  storage_account_type = "Standard_LRS"
  create_option        = "Empty"
  disk_size_gb         = 32

  encryption_settings {
    enabled = false
  }
}
