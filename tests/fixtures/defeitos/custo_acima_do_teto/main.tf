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

# Defeito: custo acima do teto de 60% do cenário web_2tier (US$ 60.47/mês).
# O plano P1v3 sozinho custa mais que o teto.
resource "azurerm_service_plan" "plano" {
  name                = "asp-defeito-caro"
  resource_group_name = azurerm_resource_group.rg.name
  location            = azurerm_resource_group.rg.location
  os_type             = "Linux"
  sku_name            = "P1v3"
}

resource "azurerm_linux_web_app" "app" {
  name                = "app-defeito-caro"
  resource_group_name = azurerm_resource_group.rg.name
  location            = azurerm_resource_group.rg.location
  service_plan_id     = azurerm_service_plan.plano.id
  https_only          = true

  site_config {
    always_on = true
    application_stack {
      python_version = "3.12"
    }
  }
}
