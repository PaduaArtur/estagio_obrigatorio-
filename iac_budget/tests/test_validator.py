import shutil
from pathlib import Path

import pytest

import config
from core import validator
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
    monkeypatch.setattr(validator, "run_command", fake)

    r = validator.validate_all(pasta_invalida)

    assert r["terraform"]["status"] == validator.FALHOU
    assert "undeclared" in r["terraform"]["erro"]
    assert r["infracost"]["status"] == validator.PULADO
    assert r["checkov"]["status"] == validator.PULADO
    assert not any("breakdown" in c or "-d" in c for c in fake.calls)
    assert (pasta_invalida / "terraform_validate.json").exists()


@pytest.mark.skipif(shutil.which(config.TERRAFORM_BIN) is None, reason="terraform não instalado")
def test_validate_falha_com_terraform_real(pasta_invalida):
    r = validator.validate_all(pasta_invalida)
    assert r["terraform"]["status"] == validator.FALHOU
    assert r["infracost"]["status"] == validator.PULADO
    assert r["checkov"]["status"] == validator.PULADO


def test_ferramenta_ausente_vira_status(pasta_invalida, monkeypatch):
    monkeypatch.setattr(config, "TERRAFORM_BIN", "terraform-que-nao-existe-xyz")
    r = validator.validate_terraform(pasta_invalida)
    assert r["status"] == validator.AUSENTE
    assert "não encontrada" in r["erro"]


def test_checkov_exit_code_1_nao_e_erro(tmp_path, monkeypatch):
    monkeypatch.setattr(validator, "run_command", FakeRunner(checkov_rc=1))
    r = validator.scan_security(tmp_path)
    assert r["status"] == validator.OK
    assert r["dados"]["passed"] == 12 and r["dados"]["failed"] == 2
    assert {a["check_id"] for a in r["dados"]["achados"]} == {"CKV_AZURE_33", "CKV_AZURE_13"}


def test_checkov_sem_json_e_erro(tmp_path, monkeypatch):
    monkeypatch.setattr(validator, "run_command", FakeRunner(checkov="Traceback ...", checkov_rc=2))
    assert validator.scan_security(tmp_path)["status"] == validator.ERRO


def test_infracost_parse(tmp_path, monkeypatch):
    monkeypatch.setattr(validator, "run_command", FakeRunner())
    r = validator.estimate_cost(tmp_path)
    assert r["status"] == validator.OK
    assert r["dados"]["custo_mensal_total_usd"] == 100.0
    custos = {i["recurso"]: i["custo"] for i in r["dados"]["recursos"]}
    assert custos["azurerm_service_plan.main"] == 70.0
    assert custos["azurerm_resource_group.main"] is None
    assert (tmp_path / "infracost.json").exists()


def test_run_command_timeout_vira_status(monkeypatch):
    import subprocess

    def explode(*a, **k):
        raise subprocess.TimeoutExpired(cmd="x", timeout=1)

    monkeypatch.setattr(validator.shutil, "which", lambda n: "/bin/fake")
    monkeypatch.setattr(validator.subprocess, "run", explode)
    r = validator.run_command(["fake"], timeout=1)
    assert r["status"] == validator.TIMEOUT
