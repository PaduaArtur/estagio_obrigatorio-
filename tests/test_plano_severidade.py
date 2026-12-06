"""Plano com provider simulado (terraform test) e mapeamento de severidade do Checkov."""
import json
import shutil
from pathlib import Path

import pytest

import config
from core import runner, validator
from core.ferramentas import checkov, severidade, terraform
from tests.fakes import CHECKOV, PLANO_FALHA, PLANO_OK, FakeRunner

REFERENCIA = config.SCENARIOS_DIR / "web_2tier_v2" / "reference"

HCL_COM_VARIAVEIS = """
terraform {
  required_providers {
    azurerm = { source = "hashicorp/azurerm" }
    random  = { source = "hashicorp/random" }
  }
}
provider "azurerm" {
  features {}
}
provider "azurerm" {
  alias = "secundario"
  features {}
}
variable "sql_admin_password" {
  type      = string
  sensitive = true
}
variable "tenant_id" {}
variable "instancias" { type = number }
variable "tags" { type = map(string) }
variable "regiao" { default = "eastus" }
resource "random_string" "s" { length = 4 }
"""


def test_arquivo_de_teste_tem_mocks_e_variaveis_ficticias(tmp_path):
    (tmp_path / "main.tf").write_text(HCL_COM_VARIAVEIS, encoding="utf-8")
    variaveis, providers, aliases, dados = terraform._ler_configuracao(tmp_path)
    assert dados == set()
    assert providers == {"azurerm", "random"}
    assert aliases == {("azurerm", "secundario")}
    assert set(variaveis) == {"sql_admin_password", "tenant_id", "instancias", "tags"}  # regiao tem default

    texto = terraform.arquivo_teste_plano(variaveis, providers, aliases)
    assert 'mock_provider "azurerm" {}' in texto and 'mock_provider "random" {}' in texto
    assert 'alias = "secundario"' in texto
    assert "instancias = 1" in texto and "tags = {}" in texto
    assert 'tenant_id = "00000000-0000-0000-0000-000000000000"' in texto
    assert "sql_admin_password = " in texto
    assert "command = plan" in texto


HCL_COM_DADOS = """
terraform {
  required_providers {
    azurerm = { source = "hashicorp/azurerm" }
    azuread = { source = "hashicorp/azuread" }
  }
}
provider "azurerm" {
  features {}
}
data "azurerm_client_config" "atual" {}
data "azurerm_subscription" "atual" {}
data "azuread_client_config" "atual" {}
data "azurerm_resource_group" "existente" { name = "rg" }
resource "azurerm_resource_group" "rg" {
  name     = "rg"
  location = "eastus"
}
"""


def test_data_sources_de_identidade_recebem_valores_no_formato_certo(tmp_path):
    """Sem isto o provider simulado inventa 'z3jex5r2' e o azurerm recusa o tenant_id (caso real)."""
    (tmp_path / "main.tf").write_text(HCL_COM_DADOS, encoding="utf-8")
    variaveis, providers, aliases, dados = terraform._ler_configuracao(tmp_path)
    assert dados == {"azurerm_client_config", "azurerm_subscription", "azuread_client_config",
                     "azurerm_resource_group"}
    texto = terraform.arquivo_teste_plano(variaveis, providers, aliases, dados)
    bloco_azurerm = texto.split('mock_provider "azurerm" {')[1].split("\n}")[0]
    assert 'mock_data "azurerm_client_config"' in bloco_azurerm
    assert 'tenant_id = "00000000-0000-0000-0000-000000000001"' in bloco_azurerm
    assert 'id = "/subscriptions/00000000-0000-0000-0000-000000000002"' in bloco_azurerm
    assert 'mock_data "azurerm_resource_group"' not in texto  # sem valores conhecidos: fica com o padrão
    assert 'mock_data "azuread_client_config"' in texto.split('mock_provider "azuread" {')[1]
    assert 'mock_data "http"' not in texto  # só para data sources usados


def test_erro_causado_por_valor_simulado_e_inconclusivo(tmp_path):
    (tmp_path / "main.tf").write_text('resource "x" "y" { sku = "standard" }', encoding="utf-8")
    diags = [
        {"severity": "error", "summary": 'expected "tenant_id" to be a valid UUID, got z3jex5r2'},
        {"severity": "error", "summary": "cannot parse Azure ID", "detail": 'parse "f7j1y2p7": invalid URI'},
        {"severity": "error", "summary": 'expected sku to be one of [a b], got standard'},  # está no código
        {"severity": "warning", "summary": "got q3699vpx"},  # aviso não conta
    ]
    assert terraform.valores_simulados_nos_erros(diags, tmp_path) == ["z3jex5r2", "f7j1y2p7"]
    assert terraform.valores_simulados_nos_erros(diags[2:], tmp_path) == []


def test_plano_com_valor_simulado_vira_erro_e_nao_falha(tmp_path, monkeypatch):
    from tests.fakes import _linhas
    (tmp_path / "main.tf").write_text(HCL_COM_VARIAVEIS, encoding="utf-8")
    monkeypatch.setattr(config, "TF_PLUGIN_CACHE_DIR", tmp_path / "cache")
    saida = _linhas(
        {"@level": "error", "type": "diagnostic",
         "diagnostic": {"severity": "error", "summary": 'expected "tenant_id" to be a valid UUID, got bhkfshd9'}},
        {"@level": "info", "type": "test_summary",
         "test_summary": {"status": "fail", "passed": 0, "failed": 1, "errored": 0, "skipped": 0}})
    monkeypatch.setattr(runner, "run_command", FakeRunner(plano=saida))
    r = validator.validate_custo(tmp_path)
    assert r["plano"]["status"] == runner.ERRO
    assert "inconclusivo" in r["plano"]["erro"] and r["plano"]["dados"]["valores_simulados"] == ["bhkfshd9"]
    assert r["infracost"]["status"] == runner.OK


def test_interpreta_saida_do_terraform_test():
    assert terraform.interpretar_saida_teste(PLANO_OK)["resumo"]["status"] == "pass"
    falha = terraform.interpretar_saida_teste(PLANO_FALHA)
    assert falha["resumo"]["status"] == "error"
    assert falha["diagnostics"][0]["summary"] == "Invalid count argument"


def test_plano_falho_vira_falhou_e_nao_bloqueia_infracost(tmp_path, monkeypatch):
    (tmp_path / "main.tf").write_text(HCL_COM_VARIAVEIS, encoding="utf-8")
    monkeypatch.setattr(config, "TF_PLUGIN_CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(runner, "run_command", FakeRunner(plano=PLANO_FALHA))
    r = validator.validate_custo(tmp_path)
    assert r["plano"]["status"] == runner.FALHOU
    assert "Invalid count argument" in r["plano"]["erro"]
    assert r["infracost"]["status"] == runner.OK
    assert (tmp_path / "terraform_plan.jsonl").exists()
    assert (tmp_path / terraform.ARQUIVO_TESTE_PLANO).exists()


def test_limpar_remove_so_o_diretorio_do_provider(tmp_path):
    (tmp_path / ".terraform" / "providers").mkdir(parents=True)
    (tmp_path / ".terraform.lock.hcl").write_text("# lock", encoding="utf-8")
    terraform.limpar(tmp_path)
    assert not (tmp_path / ".terraform").exists()
    assert (tmp_path / ".terraform.lock.hcl").exists()


@pytest.mark.skipif(shutil.which(config.TERRAFORM_BIN) is None, reason="terraform não instalado")
@pytest.mark.skipif(not (config.TF_PLUGIN_CACHE_DIR).exists(), reason="sem cache do provider")
def test_plano_real_pega_count_desconhecido(tmp_path):
    """Erro que o validate aceita e só o plano detecta (fixture de defeito)."""
    fixture = Path(__file__).parent / "fixtures" / "defeitos" / "count_desconhecido"
    if not fixture.exists():
        pytest.skip("fixture de defeito ausente")
    destino = tmp_path / "run"
    shutil.copytree(fixture, destino)
    try:
        assert terraform.validate(destino)["status"] == runner.OK
        r = terraform.plano_simulado(destino)
        assert r["status"] == runner.FALHOU
        assert "Invalid count argument" in r["erro"]
    finally:
        terraform.limpar(destino)


@pytest.mark.skipif(shutil.which(config.TERRAFORM_BIN) is None, reason="terraform não instalado")
@pytest.mark.skipif(not (config.TF_PLUGIN_CACHE_DIR).exists(), reason="sem cache do provider")
def test_plano_real_aprova_codigo_correto_com_identidade(tmp_path):
    """Controle de falso positivo com o Terraform real (tenant_id, object_id, id da assinatura)."""
    fixture = Path(__file__).parent / "fixtures" / "defeitos" / "codigo_correto_com_identidade"
    destino = tmp_path / "run"
    shutil.copytree(fixture, destino)
    try:
        assert terraform.validate(destino)["status"] == runner.OK
        r = terraform.plano_simulado(destino)
        assert r["status"] == runner.OK, r.get("erro")
    finally:
        terraform.limpar(destino)


# --- Severidade ------------------------------------------------------------------

@pytest.mark.parametrize("check_id,nome,categoria,sev", [
    ("CKV_SECRET_6", "Base64 High Entropy String", "credenciais_no_codigo", "CRITICAL"),
    ("CKV_X_1", "Ensure that SQL server disables public network access", "exposicao_publica", "HIGH"),
    ("CKV_X_2", "Ensure Azure SQL Server firewall rules allow 0.0.0.0/0", "exposicao_publica", "HIGH"),
    ("CKV_X_3", "Ensure that Azure Front Door enables WAF", "waf", "HIGH"),
    ("CKV_X_4", "Ensure web app redirects all HTTP traffic to HTTPS", "criptografia_em_transito", "HIGH"),
    ("CKV_X_5", "Ensure storage uses customer managed key for encryption", "criptografia_em_repouso", "MEDIUM"),
    ("CKV_X_6", "Ensure that App Service enables HTTP logging", "registro_e_auditoria", "MEDIUM"),
    ("CKV_X_7", "Ensure storage account replication is geo-redundant", "disponibilidade_e_resiliencia", "LOW"),
    ("CKV_X_8", "Ensure resource name follows naming rules", "boas_praticas", "LOW"),
    ("CKV_X_9", "Algo que nenhuma regra cobre", "nao_mapeado", "UNKNOWN"),
])
def test_regras_de_severidade(check_id, nome, categoria, sev):
    assert severidade.por_regra(check_id, nome) == (categoria, sev)


def test_tabela_fixa_tem_precedencia_e_e_coerente_com_as_regras():
    t = severidade.tabela()["checks"]
    assert len(t) >= 50
    for check_id, reg in t.items():
        assert reg["severidade"] in ("CRITICAL", "HIGH", "MEDIUM", "LOW", "UNKNOWN"), check_id
        c = severidade.classificar(check_id, "nome qualquer")
        assert c["origem_severidade"] == "tabela" and c["severidade"] == reg["severidade"]


def test_checkov_preenche_severidade_categoria_e_taxa(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "run_command", FakeRunner())
    r = checkov.scan(tmp_path)
    assert r["status"] == runner.OK
    dados = r["dados"]
    assert dados["taxa_falha"] == pytest.approx(2 / 14)
    por_id = {a["check_id"]: a for a in dados["achados"]}
    # Severidade informada pelo próprio Checkov é mantida; sem ela, vem do mapeamento.
    assert por_id["CKV_AZURE_13"]["severidade"] == "MEDIUM"
    assert por_id["CKV_AZURE_13"]["origem_severidade"] == "checkov"
    assert por_id["CKV_AZURE_33"]["severidade"] in ("MEDIUM", "LOW", "HIGH")
    assert por_id["CKV_AZURE_33"]["origem_severidade"] in ("tabela", "regra")
    assert sum(dados["por_severidade"].values()) == 2
    assert json.loads(CHECKOV)["summary"]["failed"] == 2


def test_taxa_de_falha():
    assert checkov.taxa_falha(8, 2) == pytest.approx(0.2)
    assert checkov.taxa_falha(0, 0) is None
    assert checkov.taxa_falha(None, 3) is None


@pytest.mark.parametrize("nome,tipo,esperado", [
    ("admin_ip", "string", '"203.0.113.10"'),
    ("allowed_ips", "list(string)", '["203.0.113.10"]'),
    ("vnet_cidr", "string", '"10.0.0.0/16"'),
    ("address_space", "list(string)", '["10.0.0.0/16"]'),
    ("location", "string", '"eastus"'),
    ("alert_email", "string", '"ficticio@example.com"'),
    ("tenant_id", None, '"00000000-0000-0000-0000-000000000000"'),
    ("zip", "string", '"ficticio-zip"'),  # "zip" não é IP
    ("tls_pfx_base64", "string", '"ZmljdGljaW8="'),  # caso real: ssl_certificate.data exige base64
    ("tls_pfx_password", "string", '"Senha#Ficticia2026"'),
    ("ssl_certificate", "string", '"ZmljdGljaW8="'),
    ("ssl_certificate_name", "string", '"ficticio-ssl-certificate-name"'),
    ("tags", "map(string)", "{}"),
])
def test_valores_ficticios_no_formato_validado_pelo_provider(nome, tipo, esperado):
    assert terraform._valor_ficticio(nome, tipo) == esperado


def test_erro_citando_valor_ficticio_da_ferramenta_e_inconclusivo(tmp_path):
    (tmp_path / "main.tf").write_text("", encoding="utf-8")
    diags = [{"severity": "error",
              "summary": "expected start_ip_address to contain a valid IP, got: ficticio-admin-ip"}]
    assert terraform.valores_simulados_nos_erros(diags, tmp_path) == ["ficticio-admin-ip"]
