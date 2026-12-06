# Gerado pela ferramenta: plano com provider simulado.
# Nenhuma credencial é usada e nenhum recurso é criado.

mock_provider "azurerm" {}

variables {
  sql_admin_password = "Senha#Ficticia2026"
}

run "plano_simulado" {
  command = plan
}
