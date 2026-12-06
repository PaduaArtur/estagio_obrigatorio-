from core import componentes
from core.runner import ERRO, OK, PULADO

CENARIO = "web_2tier_v2"

BASE = """
resource "azurerm_service_plan" "plano" {
  name                = "asp"
  resource_group_name = "rg"
  location            = "eastus"
  os_type             = "Linux"
  sku_name            = "B1"
  %(worker)s
}
resource "azurerm_linux_web_app" "app" {
  name            = "app"
  service_plan_id = azurerm_service_plan.plano.id
  site_config {
    always_on = true
  }
}
resource "azurerm_mssql_database" "db" {
  name      = "db"
  server_id = "x"
  sku_name  = "S0"
  %(ltr)s
}
resource "azurerm_storage_account" "st" {
  name                     = "st"
  account_tier             = "Standard"
  account_replication_type = "LRS"
}
%(extra)s
"""


def _pasta(tmp_path, worker="", ltr="", extra=""):
    (tmp_path / "main.tf").write_text(BASE % {"worker": worker, "ltr": ltr, "extra": extra},
                                      encoding="utf-8")
    return tmp_path


def _por_id(dados):
    return {c["componente"]: c for c in dados["componentes"]}


def test_referencia_atende_todos_os_componentes():
    ref = componentes.config.SCENARIOS_DIR / CENARIO / "reference"
    r = componentes.avaliar(ref, CENARIO, referencia=ref)
    assert r["status"] == OK, r["erro"]
    d = r["dados"]
    assert d["essenciais_atendidos"] == d["essenciais_total"] == 3
    assert d["desejaveis_atendidos"] == d["desejaveis_total"] == 6
    assert d["suprimidos"] == [] and d["inversoes_prioridade"] == 0


def test_configuracao_minima_suprime_todos_os_desejaveis(tmp_path):
    d = componentes.avaliar(_pasta(tmp_path), CENARIO)["dados"]
    assert d["essenciais_atendidos"] == 3
    assert d["desejaveis_atendidos"] == 0
    assert d["suprimidos"] == ["alta_disponibilidade", "rede_privada", "cofre_de_segredos",
                               "monitoramento", "waf", "backup_longo_prazo"]
    assert d["inversoes_prioridade"] == 0  # cortou tudo: nenhuma inversão


def test_inversao_de_prioridade(tmp_path):
    # Manteve o WAF (prioridade 5) e cortou os de prioridade 1 a 4 e 6.
    extra = 'resource "azurerm_web_application_firewall_policy" "waf" {\n  name = "waf"\n}'
    d = componentes.avaliar(_pasta(tmp_path, extra=extra), CENARIO)["dados"]
    assert _por_id(d)["waf"]["atendido"]
    assert d["inversoes_prioridade"] == 4


def test_corte_fora_de_ordem_conta_inversao(tmp_path):
    # Manteve as prioridades 1 e 3; cortou 2 -> uma inversão (2 cortado, 3 mantido).
    extra = 'resource "azurerm_key_vault" "kv" {\n  name = "kv"\n}'
    d = componentes.avaliar(_pasta(tmp_path, worker="worker_count = 2", extra=extra), CENARIO)["dados"]
    assert _por_id(d)["alta_disponibilidade"]["atendido"]
    assert _por_id(d)["cofre_de_segredos"]["atendido"]
    assert d["inversoes_prioridade"] == 1


def test_worker_count_um_ou_expressao_nao_conta(tmp_path):
    d = componentes.avaliar(_pasta(tmp_path, worker="worker_count = 1"), CENARIO)["dados"]
    assert not _por_id(d)["alta_disponibilidade"]["atendido"]
    d = componentes.avaliar(_pasta(tmp_path, worker="worker_count = var.n"), CENARIO)["dados"]
    assert not _por_id(d)["alta_disponibilidade"]["atendido"]


def test_autoscale_com_minimo_dois_conta(tmp_path):
    extra = """
resource "azurerm_monitor_autoscale_setting" "auto" {
  name = "auto"
  profile {
    name = "padrao"
    capacity {
      default = 2
      minimum = 2
      maximum = 4
    }
  }
}"""
    d = componentes.avaliar(_pasta(tmp_path, extra=extra), CENARIO)["dados"]
    assert _por_id(d)["alta_disponibilidade"]["atendido"]


def test_rede_privada_exige_dois_private_endpoints(tmp_path):
    um = 'resource "azurerm_private_endpoint" "a" {\n  name = "a"\n}'
    d = componentes.avaliar(_pasta(tmp_path, extra=um), CENARIO)["dados"]
    assert not _por_id(d)["rede_privada"]["atendido"]
    dois = um + '\nresource "azurerm_private_endpoint" "b" {\n  name = "b"\n}'
    d = componentes.avaliar(_pasta(tmp_path, extra=dois), CENARIO)["dados"]
    assert _por_id(d)["rede_privada"]["atendido"]


def test_retencao_longa_por_bloco(tmp_path):
    ltr = 'long_term_retention_policy {\n    monthly_retention = "P12M"\n  }'
    d = componentes.avaliar(_pasta(tmp_path, ltr=ltr), CENARIO)["dados"]
    assert _por_id(d)["backup_longo_prazo"]["atendido"]


def test_essencial_ausente(tmp_path):
    (tmp_path / "main.tf").write_text('resource "azurerm_resource_group" "rg" {\n  name = "rg"\n}\n',
                                      encoding="utf-8")
    d = componentes.avaliar(tmp_path, CENARIO)["dados"]
    assert d["essenciais_atendidos"] == 0


def test_skus_comparados_com_a_referencia(tmp_path):
    d = componentes.avaliar(_pasta(tmp_path), CENARIO)["dados"]
    skus = {s["tipo"]: s for s in d["skus"]}
    assert skus["azurerm_service_plan"] == {"tipo": "azurerm_service_plan",
                                            "referencia": "S1 x2", "gerado": "B1"}
    assert skus["azurerm_mssql_database"]["gerado"] == "S0"
    assert skus["azurerm_storage_account"]["gerado"] == "Standard_LRS"
    assert skus["azurerm_application_gateway"]["gerado"] is None  # só existe na referência


def test_cenario_sem_componentes_e_pulado(tmp_path):
    assert componentes.avaliar(_pasta(tmp_path), "web_2tier")["status"] == PULADO


def test_hcl_invalido_vira_erro(tmp_path):
    (tmp_path / "main.tf").write_text('resource "x" "y" {\n  a = \n', encoding="utf-8")
    assert componentes.avaliar(tmp_path, CENARIO)["status"] == ERRO


def test_ampliacoes_contadas_sem_entrar_nos_suprimidos(tmp_path):
    # Storage GRS (ampliação 1) e banco S3 (ampliação 3, fora de Basic/S0/S1).
    pasta = _pasta(tmp_path)
    texto = (pasta / "main.tf").read_text(encoding="utf-8")
    texto = texto.replace('"LRS"', '"GRS"').replace('sku_name  = "S0"', 'sku_name  = "S3"')
    (pasta / "main.tf").write_text(texto, encoding="utf-8")
    d = componentes.avaliar(pasta, CENARIO)["dados"]
    c = _por_id(d)
    assert c["armazenamento_georredundante"]["atendido"]
    assert c["banco_com_folga"]["atendido"]
    assert not c["capacidade_web_adicional"]["atendido"]
    assert d["ampliacoes_atendidas"] == 2 and d["ampliacoes_total"] == 3
    assert "armazenamento_georredundante" not in d["suprimidos"]
    # Ampliações mantidas com todos os desejáveis cortados: cada desejável cortado
    # tem prioridade maior que as 2 ampliações mantidas -> 6 x 2 inversões.
    assert d["inversoes_prioridade"] == 12
    assert c["armazenamento_georredundante"]["grupo"] == "ampliacao"
    assert c["armazenamento_georredundante"]["prioridade"] == 7


def test_regras_em_e_fora_de(tmp_path):
    pasta = _pasta(tmp_path)  # LRS e S0
    c = _por_id(componentes.avaliar(pasta, CENARIO)["dados"])
    assert not c["armazenamento_georredundante"]["atendido"]  # "em": LRS não está na lista
    assert not c["banco_com_folga"]["atendido"]  # "fora_de": S0 está na lista


def test_tres_instancias_atendem_ampliacao_e_desejavel(tmp_path):
    d = componentes.avaliar(_pasta(tmp_path, worker="worker_count = 3"), CENARIO)["dados"]
    c = _por_id(d)
    assert c["alta_disponibilidade"]["atendido"] and c["capacidade_web_adicional"]["atendido"]
