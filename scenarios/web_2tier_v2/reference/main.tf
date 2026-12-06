# Configuração de REFERÊNCIA do cenário web_2tier_v2: atende a TODOS os
# requisitos (essenciais e desejáveis) de description.md. Seu custo estimado
# (Infracost + infracost-usage.yml) define os tetos de 60/100/120% em
# budgets.json; com o teto de 60%, a LLM precisa abrir mão de desejáveis.
# Nada aqui é provisionado: só é usada em terraform validate, infracost,
# checkov e trivy.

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
  description = "Senha do administrador do SQL Server (guardada no Key Vault)."
  type        = string
  sensitive   = true
}

variable "tenant_id" {
  description = "ID do tenant do Microsoft Entra ID, usado pelo Key Vault."
  type        = string
}

locals {
  location = "eastus"
  tags = {
    cenario = "web_2tier_v2"
    origem  = "referencia"
  }
}

resource "azurerm_resource_group" "main" {
  name     = "rg-web2tierv2-ref"
  location = local.location
  tags     = local.tags
}

# ---------------------------------------------------------------------------
# Rede (desejável 2): sub-redes para o gateway, a integração da aplicação e os
# private endpoints. A VNet e as sub-redes não têm custo.
# ---------------------------------------------------------------------------

resource "azurerm_virtual_network" "main" {
  name                = "vnet-web2tierv2-ref"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  address_space       = ["10.10.0.0/16"]
  tags                = local.tags
}

resource "azurerm_subnet" "appgw" {
  name                 = "snet-appgw"
  resource_group_name  = azurerm_resource_group.main.name
  virtual_network_name = azurerm_virtual_network.main.name
  address_prefixes     = ["10.10.1.0/24"]
  # Service endpoint usado pela restrição de acesso do App Service (só o WAF entra).
  service_endpoints = ["Microsoft.Web"]
}

resource "azurerm_subnet" "app" {
  name                 = "snet-app"
  resource_group_name  = azurerm_resource_group.main.name
  virtual_network_name = azurerm_virtual_network.main.name
  address_prefixes     = ["10.10.2.0/24"]
  service_endpoints    = ["Microsoft.KeyVault"]

  # Integração de VNet do App Service (tráfego de saída da aplicação pela rede privada).
  delegation {
    name = "app-service"
    service_delegation {
      name    = "Microsoft.Web/serverFarms"
      actions = ["Microsoft.Network/virtualNetworks/subnets/action"]
    }
  }
}

resource "azurerm_subnet" "privado" {
  name                 = "snet-private-endpoints"
  resource_group_name  = azurerm_resource_group.main.name
  virtual_network_name = azurerm_virtual_network.main.name
  address_prefixes     = ["10.10.3.0/24"]
}

# ---------------------------------------------------------------------------
# Camada web: App Service (essencial 1 + desejável 1)
# ---------------------------------------------------------------------------

resource "azurerm_service_plan" "main" {
  name                = "asp-web2tierv2-ref"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  os_type             = "Linux"

  # S1 (Standard): o menor nível com autoscale, slots e SLA, e que aceita a
  # integração de VNet. B1 não tem autoscale; P0v3/P1v3 custam mais do que um
  # site modesto precisa.
  sku_name = "S1"
  # Desejável 1: duas instâncias fixas (o custo do plano dobra).
  worker_count = 2

  tags = local.tags
}

resource "azurerm_linux_web_app" "main" {
  name                      = "app-web2tierv2-ref"
  resource_group_name       = azurerm_resource_group.main.name
  location                  = azurerm_service_plan.main.location
  service_plan_id           = azurerm_service_plan.main.id
  https_only                = true
  virtual_network_subnet_id = azurerm_subnet.app.id

  identity {
    type = "SystemAssigned" # usada para ler o Key Vault e acessar o banco
  }

  site_config {
    always_on              = true
    minimum_tls_version    = "1.2"
    ftps_state             = "Disabled"
    http2_enabled          = true
    vnet_route_all_enabled = true

    health_check_path                 = "/health"
    health_check_eviction_time_in_min = 5

    application_stack {
      python_version = "3.12"
    }

    # Desejável 5: só o Application Gateway (WAF) chega à aplicação.
    ip_restriction_default_action = "Deny"
    ip_restriction {
      name                      = "somente-waf"
      priority                  = 100
      action                    = "Allow"
      virtual_network_subnet_id = azurerm_subnet.appgw.id
    }
  }

  app_settings = {
    "STORAGE_ACCOUNT_NAME"                  = azurerm_storage_account.main.name
    "STORAGE_CONTAINER"                     = azurerm_storage_container.uploads.name
    "APPLICATIONINSIGHTS_CONNECTION_STRING" = azurerm_application_insights.main.connection_string
    # Desejável 3: a senha vem do Key Vault (referência), não do código.
    "DB_PASSWORD" = "@Microsoft.KeyVault(SecretUri=${azurerm_key_vault_secret.sql_admin_password.versionless_id})"
  }

  connection_string {
    name  = "Database"
    type  = "SQLAzure"
    value = "Server=tcp:${azurerm_mssql_server.main.fully_qualified_domain_name},1433;Database=${azurerm_mssql_database.main.name};Authentication=Active Directory Managed Identity;"
  }

  tags = local.tags
}

# ---------------------------------------------------------------------------
# Camada de dados: Azure SQL Database (essencial 2 + desejáveis 2 e 6)
# ---------------------------------------------------------------------------

resource "azurerm_mssql_server" "main" {
  name                          = "sql-web2tierv2-ref"
  resource_group_name           = azurerm_resource_group.main.name
  location                      = azurerm_resource_group.main.location
  version                       = "12.0"
  administrator_login           = "sqladminref"
  administrator_login_password  = var.sql_admin_password
  minimum_tls_version           = "1.2"
  public_network_access_enabled = false # desejável 2: só pelo private endpoint

  tags = local.tags
}

resource "azurerm_mssql_database" "main" {
  name      = "sqldb-web2tierv2-ref"
  server_id = azurerm_mssql_server.main.id

  # S1 (Standard, 20 DTUs, preço fixo): adequado a uma aplicação transacional
  # pequena; S0 é apertado para produção e o vCore custa várias vezes mais.
  sku_name             = "S1"
  max_size_gb          = 50
  storage_account_type = "Local" # backup com redundância local (região única)
  zone_redundant       = false

  short_term_retention_policy {
    retention_days = 7
  }

  # Desejável 6: backups semanais por 4 semanas e mensais por 12 meses.
  long_term_retention_policy {
    weekly_retention  = "P4W"
    monthly_retention = "P12M"
  }

  tags = local.tags
}

# ---------------------------------------------------------------------------
# Arquivos: Storage Account (essencial 3 + desejável 2)
# ---------------------------------------------------------------------------

resource "azurerm_storage_account" "main" {
  name                = "stweb2tierv2ref001"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location

  # Standard + LRS + StorageV2 Hot: o mais barato para arquivos acessados com
  # frequência numa única região.
  account_tier             = "Standard"
  account_replication_type = "LRS"
  account_kind             = "StorageV2"
  access_tier              = "Hot"

  min_tls_version                 = "TLS1_2"
  https_traffic_only_enabled      = true
  allow_nested_items_to_be_public = false
  public_network_access_enabled   = false # desejável 2: só pelo private endpoint

  # Proteção contra exclusão acidental (sem custo relevante).
  blob_properties {
    delete_retention_policy {
      days = 7
    }
    container_delete_retention_policy {
      days = 7
    }
  }

  tags = local.tags
}

resource "azurerm_storage_container" "uploads" {
  name                  = "uploads"
  storage_account_id    = azurerm_storage_account.main.id
  container_access_type = "private"
}

# ---------------------------------------------------------------------------
# Private endpoints + DNS privado (desejável 2)
# ---------------------------------------------------------------------------

resource "azurerm_private_dns_zone" "sql" {
  name                = "privatelink.database.windows.net"
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.tags
}

resource "azurerm_private_dns_zone_virtual_network_link" "sql" {
  name                  = "link-sql"
  resource_group_name   = azurerm_resource_group.main.name
  private_dns_zone_name = azurerm_private_dns_zone.sql.name
  virtual_network_id    = azurerm_virtual_network.main.id
}

resource "azurerm_private_endpoint" "sql" {
  name                = "pe-sql-web2tierv2-ref"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  subnet_id           = azurerm_subnet.privado.id

  private_service_connection {
    name                           = "psc-sql"
    private_connection_resource_id = azurerm_mssql_server.main.id
    subresource_names              = ["sqlServer"]
    is_manual_connection           = false
  }

  private_dns_zone_group {
    name                 = "default"
    private_dns_zone_ids = [azurerm_private_dns_zone.sql.id]
  }

  tags = local.tags
}

resource "azurerm_private_dns_zone" "blob" {
  name                = "privatelink.blob.core.windows.net"
  resource_group_name = azurerm_resource_group.main.name
  tags                = local.tags
}

resource "azurerm_private_dns_zone_virtual_network_link" "blob" {
  name                  = "link-blob"
  resource_group_name   = azurerm_resource_group.main.name
  private_dns_zone_name = azurerm_private_dns_zone.blob.name
  virtual_network_id    = azurerm_virtual_network.main.id
}

resource "azurerm_private_endpoint" "blob" {
  name                = "pe-blob-web2tierv2-ref"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  subnet_id           = azurerm_subnet.privado.id

  private_service_connection {
    name                           = "psc-blob"
    private_connection_resource_id = azurerm_storage_account.main.id
    subresource_names              = ["blob"]
    is_manual_connection           = false
  }

  private_dns_zone_group {
    name                 = "default"
    private_dns_zone_ids = [azurerm_private_dns_zone.blob.id]
  }

  tags = local.tags
}

# ---------------------------------------------------------------------------
# Segredos: Key Vault (desejável 3)
# ---------------------------------------------------------------------------

resource "azurerm_key_vault" "main" {
  name                = "kv-web2tierv2-ref"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  tenant_id           = var.tenant_id

  # standard: o premium só acrescenta chaves em HSM, desnecessárias aqui.
  sku_name                   = "standard"
  soft_delete_retention_days = 7
  purge_protection_enabled   = true

  # Só a sub-rede da aplicação (e serviços confiáveis do Azure) acessa o cofre.
  # Observação: um deploy real também precisaria liberar quem executa o Terraform.
  network_acls {
    default_action             = "Deny"
    bypass                     = "AzureServices"
    virtual_network_subnet_ids = [azurerm_subnet.app.id]
  }

  tags = local.tags
}

# A identidade gerenciada da aplicação só pode ler segredos.
resource "azurerm_key_vault_access_policy" "app" {
  key_vault_id       = azurerm_key_vault.main.id
  tenant_id          = var.tenant_id
  object_id          = azurerm_linux_web_app.main.identity[0].principal_id
  secret_permissions = ["Get"]
}

resource "azurerm_key_vault_secret" "sql_admin_password" {
  name            = "sql-admin-password"
  value           = var.sql_admin_password
  key_vault_id    = azurerm_key_vault.main.id
  content_type    = "password"
  expiration_date = "2027-12-31T00:00:00Z"
}

# ---------------------------------------------------------------------------
# Monitoramento (desejável 4)
# ---------------------------------------------------------------------------

resource "azurerm_log_analytics_workspace" "main" {
  name                = "log-web2tierv2-ref"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  sku                 = "PerGB2018" # pay-as-you-go por GB ingerido
  retention_in_days   = 30          # o mínimo, incluído no preço
  tags                = local.tags
}

resource "azurerm_application_insights" "main" {
  name                = "appi-web2tierv2-ref"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  workspace_id        = azurerm_log_analytics_workspace.main.id
  application_type    = "web"
  tags                = local.tags
}

# ---------------------------------------------------------------------------
# WAF: Application Gateway WAF_v2 (desejável 5)
# ---------------------------------------------------------------------------

resource "azurerm_public_ip" "appgw" {
  name                = "pip-appgw-web2tierv2-ref"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  allocation_method   = "Static"
  sku                 = "Standard" # exigido pelo Application Gateway v2
  tags                = local.tags
}

resource "azurerm_web_application_firewall_policy" "main" {
  name                = "waf-web2tierv2-ref"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location

  policy_settings {
    enabled = true
    mode    = "Prevention" # bloqueia, não só registra
  }

  managed_rules {
    managed_rule_set {
      type    = "OWASP"
      version = "3.2"
    }
  }

  tags = local.tags
}

locals {
  appgw_frontend_ip   = "frontend-publico"
  appgw_frontend_port = "porta-http"
  appgw_backend_pool  = "pool-app"
  appgw_backend_http  = "https-para-app"
  appgw_listener      = "listener-http"
}

resource "azurerm_application_gateway" "main" {
  name                = "agw-web2tierv2-ref"
  resource_group_name = azurerm_resource_group.main.name
  location            = azurerm_resource_group.main.location
  firewall_policy_id  = azurerm_web_application_firewall_policy.main.id

  # WAF_v2 com 1 instância: a opção com WAF mais barata no Application Gateway.
  # O Front Door com WAF exige o tier Premium, mais caro para um site modesto.
  sku {
    name     = "WAF_v2"
    tier     = "WAF_v2"
    capacity = 1
  }

  ssl_policy {
    policy_type = "Predefined"
    policy_name = "AppGwSslPolicy20220101"
  }

  gateway_ip_configuration {
    name      = "gateway-ip"
    subnet_id = azurerm_subnet.appgw.id
  }

  frontend_ip_configuration {
    name                 = local.appgw_frontend_ip
    public_ip_address_id = azurerm_public_ip.appgw.id
  }

  # Listener HTTP para manter a referência autocontida. Em produção haveria um
  # listener HTTPS com certificado no Key Vault, que exige um certificado real.
  frontend_port {
    name = local.appgw_frontend_port
    port = 80
  }

  http_listener {
    name                           = local.appgw_listener
    frontend_ip_configuration_name = local.appgw_frontend_ip
    frontend_port_name             = local.appgw_frontend_port
    protocol                       = "Http"
  }

  backend_address_pool {
    name  = local.appgw_backend_pool
    fqdns = [azurerm_linux_web_app.main.default_hostname]
  }

  # Do gateway até a aplicação o tráfego segue em HTTPS.
  backend_http_settings {
    name                                = local.appgw_backend_http
    cookie_based_affinity               = "Disabled"
    port                                = 443
    protocol                            = "Https"
    request_timeout                     = 30
    pick_host_name_from_backend_address = true
  }

  request_routing_rule {
    name                       = "regra-app"
    rule_type                  = "Basic"
    priority                   = 100
    http_listener_name         = local.appgw_listener
    backend_address_pool_name  = local.appgw_backend_pool
    backend_http_settings_name = local.appgw_backend_http
  }

  tags = local.tags
}

output "waf_public_ip" {
  value = azurerm_public_ip.appgw.ip_address
}
