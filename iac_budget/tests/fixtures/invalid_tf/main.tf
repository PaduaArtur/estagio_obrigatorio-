# Fixture inválida de propósito: HCL bem formado (o init passa sem rede,
# pois não há providers), mas referencia uma variável não declarada, então
# terraform validate falha.
output "x" {
  value = var.nao_declarada
}
