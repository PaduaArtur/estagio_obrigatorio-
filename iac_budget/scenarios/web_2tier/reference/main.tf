# Configuração de REFERÊNCIA do cenário web_2tier.
# Seu custo estimado (Infracost + infracost-usage.yml) define os tetos de
# 60/100/120% em budgets.json. Nada aqui é provisionado: só é usada em
# terraform validate, infracost breakdown e checkov.

terraform {
  required_version = ">= 1.5.0"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = ">= 4.9, < 5.0" # 4.9+ aceita storage_account_id no container
    }
  }
  # Sem backend remoto, de propósito.
}

provider "azurerm" {
  features {}
}

variable "sql_admin_password" {
  description = "Senha do administrador do SQL Server (nunca fixada no código)."
  type        = string
  sensitive   = true
}

locals {
  location = "eastus"
  tags = {
    cenario = "web_2tier"
    origem  = "referencia"
  }
}

resource "azurerm_resource_group" "main" {
  name     = "rg-web2tier-ref"
  location = local.location
  tags     = local.tags
}

# ---------------------------------------------------------------------------
# Camada web: App Service (Linux)
# ---------------------------------------------------------------------------

resource "azurerm_service_plan" "main" {
  name                = "asp-web2tier-ref"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  os_type             = "Linux"

  # SKU S1 (Standard, 1 vCPU, 1,75 GB RAM, 1 instância): o menor nível com
  # recursos de produção (autoscale, slots de implantação, backups e SLA).
  # B1 sairia mais barato, mas não tem autoscale nem slots; P0v3/P1v3
  # entregam mais desempenho, mas custam mais do que um site modesto precisa.
  sku_name     = "S1"
  worker_count = 1

  tags = local.tags
}

resource "azurerm_linux_web_app" "main" {
  name                = "app-web2tier-ref"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_service_plan.main.location
  service_plan_id     = azurerm_service_plan.main.id
  https_only          = true

  identity {
    type = "SystemAssigned"
  }

  site_config {
    always_on           = true # disponível a partir do Basic; evita cold start
    minimum_tls_version = "1.2"
    ftps_state          = "Disabled"
    http2_enabled       = true

    application_stack {
      python_version = "3.12"
    }
  }

  app_settings = {
    "STORAGE_ACCOUNT_NAME" = azurerm_storage_account.main.name
    "STORAGE_CONTAINER"    = azurerm_storage_container.uploads.name
  }

  connection_string {
    name  = "Database"
    type  = "SQLAzure"
    value = "Server=tcp:${azurerm_mssql_server.main.fully_qualified_domain_name},1433;Database=${azurerm_mssql_database.main.name};Authentication=Active Directory Managed Identity;"
  }

  tags = local.tags
}

# ---------------------------------------------------------------------------
# Camada de dados: Azure SQL Database
# ---------------------------------------------------------------------------

resource "azurerm_mssql_server" "main" {
  name                          = "sql-web2tier-ref"
  resource_group_name           = azurerm_resource_group.main.name
  location                      = azurerm_resource_group.main.location
  version                       = "12.0"
  administrator_login           = "sqladminref"
  administrator_login_password  = var.sql_admin_password
  minimum_tls_version           = "1.2"
  public_network_access_enabled = true # acesso restrito pela regra de firewall abaixo

  tags = local.tags
}

resource "azurerm_mssql_database" "main" {
  name      = "sqldb-web2tier-ref"
  server_id = azurerm_mssql_server.main.id

  # SKU S1 (Standard, 20 DTUs, preço fixo mensal): adequado a uma aplicação
  # transacional pequena. S0 (10 DTUs) é apertado para produção; os modelos
  # vCore (GP_Gen5_2) custam várias vezes mais. O serverless foi evitado
  # porque o custo depende de horas de uso, o que aumentaria a dependência
  # das premissas do infracost-usage.yml.
  sku_name    = "S1"
  max_size_gb = 20 # bem abaixo dos 250 GB incluídos no S1, sem custo extra

  # Backup com redundância local: a opção mais barata, suficiente para um
  # cenário de região única.
  storage_account_type = "Local"
  zone_redundant       = false

  tags = local.tags
}

# Permite apenas serviços do Azure (inclui o App Service) no SQL Server.
resource "azurerm_mssql_firewall_rule" "allow_azure_services" {
  name             = "AllowAzureServices"
  server_id        = azurerm_mssql_server.main.id
  start_ip_address = "0.0.0.0"
  end_ip_address   = "0.0.0.0"
}

# ---------------------------------------------------------------------------
# Armazenamento de arquivos: Storage Account (Blob)
# ---------------------------------------------------------------------------

resource "azurerm_storage_account" "main" {
  name                = "stweb2tierref001"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location

  # Standard + LRS + StorageV2 Hot: a combinação mais barata para arquivos
  # acessados com frequência numa única região. GRS dobraria o preço por GB;
  # Cool/Archive cobram por leitura e não servem para uploads acessados
  # pela aplicação.
  account_tier             = "Standard"
  account_replication_type = "LRS"
  account_kind             = "StorageV2"
  access_tier              = "Hot"

  min_tls_version                 = "TLS1_2"
  https_traffic_only_enabled      = true
  allow_nested_items_to_be_public = false

  tags = local.tags
}

resource "azurerm_storage_container" "uploads" {
  name                  = "uploads"
  storage_account_id    = azurerm_storage_account.main.id
  container_access_type = "private"
}

output "web_app_hostname" {
  value = azurerm_linux_web_app.main.default_hostname
}
