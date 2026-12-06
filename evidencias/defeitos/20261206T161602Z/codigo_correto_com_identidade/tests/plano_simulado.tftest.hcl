# Gerado pela ferramenta: plano com provider simulado.
# Nenhuma credencial é usada e nenhum recurso é criado.

mock_provider "azurerm" {
  mock_data "azurerm_client_config" {
    defaults = {
      tenant_id = "00000000-0000-0000-0000-000000000001"
      subscription_id = "00000000-0000-0000-0000-000000000002"
      client_id = "00000000-0000-0000-0000-000000000003"
      object_id = "00000000-0000-0000-0000-000000000004"
    }
  }
  mock_data "azurerm_role_definition" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000002/providers/Microsoft.Authorization/roleDefinitions/00000000-0000-0000-0000-000000000005"
      role_definition_id = "00000000-0000-0000-0000-000000000005"
    }
  }
  mock_data "azurerm_subscription" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000002"
      subscription_id = "00000000-0000-0000-0000-000000000002"
      tenant_id = "00000000-0000-0000-0000-000000000001"
      display_name = "assinatura-ficticia"
    }
  }
}

variables {
  sql_admin_password = "Senha#Ficticia2026"
}

run "plano_simulado" {
  command = plan
}
