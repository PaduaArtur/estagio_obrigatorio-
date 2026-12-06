# Gerado pela ferramenta: plano com provider simulado.
# Nenhuma credencial é usada e nenhum recurso é criado.

mock_provider "azurerm" {}

run "plano_simulado" {
  command = plan
}
