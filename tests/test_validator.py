import shutil
from pathlib import Path

import pytest

import config
from core import runner, validator
from core.ferramentas import checkov, infracost, terraform, trivy
from tests.fakes import VALIDATE_FALHA, FakeRunner

FIXTURE = Path(__file__).parent / "fixtures" / "invalid_tf"


@pytest.fixture
def pasta_invalida(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "TF_PLUGIN_CACHE_DIR", tmp_path / "plugin-cache")
    destino = tmp_path / "run"
    shutil.copytree(FIXTURE, destino)
    return destino


def test_validate_falha_e_resto_pulado_mockado(pasta_invalida, monkeypatch):
    fake = FakeRunner(validate=VALIDATE_FALHA)
    monkeypatch.setattr(runner, "run_command", fake)

    r = validator.validate_all(pasta_invalida)

    assert r["terraform"]["status"] == runner.FALHOU
    assert "undeclared" in r["terraform"]["erro"]
    for etapa in ("infracost", "checkov", "trivy"):
        assert r[etapa]["status"] == runner.PULADO, etapa
    assert not any("breakdown" in c or "-d" in c or "config" in c for c in fake.calls)
    assert (pasta_invalida / "terraform_validate.json").exists()


@pytest.mark.skipif(shutil.which(config.TERRAFORM_BIN) is None, reason="terraform não instalado")
def test_validate_falha_com_terraform_real(pasta_invalida):
    r = validator.validate_all(pasta_invalida)
    assert r["terraform"]["status"] == runner.FALHOU
    for etapa in ("infracost", "checkov", "trivy"):
        assert r[etapa]["status"] == runner.PULADO, etapa


def test_validate_ok_roda_todas_as_etapas(pasta_invalida, monkeypatch):
    fake = FakeRunner()
    monkeypatch.setattr(runner, "run_command", fake)
    r = validator.validate_all(pasta_invalida)
    assert all(r[e]["status"] == runner.OK for e in ("terraform", "infracost", "checkov", "trivy"))


def test_ferramenta_ausente_vira_status(pasta_invalida, monkeypatch):
    monkeypatch.setattr(config, "TERRAFORM_BIN", "terraform-que-nao-existe-xyz")
    r = terraform.validate(pasta_invalida)
    assert r["status"] == runner.AUSENTE
    assert "não encontrada" in r["erro"]


def test_trivy_ausente_vira_status(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "TRIVY_BIN", "trivy-que-nao-existe-xyz")
    assert trivy.scan(tmp_path)["status"] == runner.AUSENTE


def test_checkov_exit_code_1_nao_e_erro(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "run_command", FakeRunner(checkov_rc=1))
    r = checkov.scan(tmp_path)
    assert r["status"] == runner.OK
    assert r["dados"]["passed"] == 12 and r["dados"]["failed"] == 2
    assert {a["check_id"] for a in r["dados"]["achados"]} == {"CKV_AZURE_33", "CKV_AZURE_13"}


def test_checkov_sem_json_e_erro(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "run_command", FakeRunner(checkov="Traceback ...", checkov_rc=2))
    assert checkov.scan(tmp_path)["status"] == runner.ERRO


def test_infracost_parse(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "run_command", FakeRunner())
    r = infracost.estimate(tmp_path)
    assert r["status"] == runner.OK
    assert r["dados"]["custo_mensal_total_usd"] == 100.0
    custos = {i["recurso"]: i["custo"] for i in r["dados"]["recursos"]}
    assert custos["azurerm_service_plan.main"] == 70.0
    assert custos["azurerm_resource_group.main"] is None
    assert (tmp_path / "infracost.json").exists()


def test_trivy_parse_com_severidade(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "run_command", FakeRunner())
    r = trivy.scan(tmp_path)
    assert r["status"] == runner.OK
    assert r["dados"]["passed"] == 20 and r["dados"]["failed"] == 3
    assert r["dados"]["por_severidade"] == {"CRITICAL": 1, "HIGH": 1, "MEDIUM": 0, "LOW": 1,
                                            "UNKNOWN": 0}
    ids = {a["check_id"]: a for a in r["dados"]["achados"]}
    assert ids["AVD-AZU-0012"]["recurso"] == "azurerm_storage_account.main"
    assert ids["AVD-AZU-0012"]["severidade"] == "CRITICAL"
    assert (tmp_path / "trivy.json").exists()


def test_trivy_sem_resultados(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "run_command", FakeRunner(trivy='{"SchemaVersion": 2}'))
    r = trivy.scan(tmp_path)
    assert r["status"] == runner.OK
    assert r["dados"]["failed"] == 0 and r["dados"]["achados"] == []


def test_trivy_exit_code_diferente_de_zero_e_falha(tmp_path, monkeypatch):
    # Com --exit-code 0, qualquer código ≠ 0 indica erro de execução, não achados.
    monkeypatch.setattr(runner, "run_command", FakeRunner(trivy="", trivy_rc=1))
    assert trivy.scan(tmp_path)["status"] == runner.FALHOU


def test_trivy_sem_json_e_erro(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "run_command", FakeRunner(trivy="panic: ..."))
    assert trivy.scan(tmp_path)["status"] == runner.ERRO


def test_run_command_timeout_vira_status(monkeypatch):
    import subprocess

    def explode(*a, **k):
        raise subprocess.TimeoutExpired(cmd="x", timeout=1)

    monkeypatch.setattr(runner.shutil, "which", lambda n: "/bin/fake")
    monkeypatch.setattr(runner.subprocess, "run", explode)
    r = runner.run_command(["fake"], timeout=1)
    assert r["status"] == runner.TIMEOUT
