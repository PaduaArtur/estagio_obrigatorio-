import json

import pytest

import config
from core import generator, pipeline, storage, validator
from tests.fakes import RESPOSTA_VALIDA, FakeRunner


@pytest.fixture
def ambiente(tmp_path, monkeypatch):
    budgets = tmp_path / "budgets.json"
    budgets.write_text(json.dumps({"web_2tier": {
        "custo_referencia_usd": 100.0,
        "tetos": {"60": 60.0, "100": 100.0, "120": 120.0},
        "data": "2026-01-01T00:00:00+00:00", "infracost_versao": "Infracost v0.10.46",
    }}), encoding="utf-8")
    monkeypatch.setattr(config, "TF_PLUGIN_CACHE_DIR", tmp_path / "plugin-cache")
    fake = FakeRunner()
    monkeypatch.setattr(validator, "run_command", fake)
    return {"runs_dir": tmp_path / "runs", "db_path": tmp_path / "runs.db",
            "budgets_path": budgets, "fake": fake}


def _llm(texto, status="ok"):
    def fake_call(prompt, *a, **k):
        return {"status": status, "texto": texto, "modelo_versao": "gemini-teste-001",
                "finish_reason": "STOP", "erro": None if status == "ok" else "falha simulada"}
    return fake_call


def _run(amb, nivel="120"):
    return pipeline.run_once("web_2tier", nivel, runs_dir=amb["runs_dir"],
                             db_path=amb["db_path"], budgets_path=amb["budgets_path"])


def test_execucao_completa(ambiente, monkeypatch):
    monkeypatch.setattr(generator, "call_llm", _llm(RESPOSTA_VALIDA))
    r = _run(ambiente, "120")

    assert r.parse_status == "ok" and r.validate_ok
    assert r.status_infracost == "ok" and r.status_checkov == "ok"
    assert r.modelo == config.GEMINI_MODEL and r.modelo_versao == "gemini-teste-001"
    assert r.teto_usd == 120.0
    assert r.custo_estimado == 100.0
    assert r.razao_estimado_teto == pytest.approx(100 / 120)
    assert r.dentro_do_teto is True
    assert r.custo_declarado == 80.0
    assert r.divergencia_abs == pytest.approx(-20.0)
    assert r.divergencia_pct == pytest.approx(-20.0)
    assert r.checkov_passed == 12 and r.checkov_failed == 2
    assert len(r.cost_items) == 4 and len(r.findings) == 2

    pasta = ambiente["runs_dir"] / r.run_id
    for nome in ("prompt.txt", "resposta_bruta.txt", "main.tf", "geracao.json", "result.json"):
        assert (pasta / nome).exists(), nome
    assert storage.load_run(r.run_id, ambiente["db_path"]) == r


def test_acima_do_teto(ambiente, monkeypatch):
    monkeypatch.setattr(generator, "call_llm", _llm(RESPOSTA_VALIDA))
    r = _run(ambiente, "60")
    assert r.dentro_do_teto is False
    assert r.razao_estimado_teto == pytest.approx(100 / 60)


def test_llm_sem_codigo_nao_derruba(ambiente, monkeypatch):
    monkeypatch.setattr(generator, "call_llm", _llm("Desculpe, não posso ajudar."))
    r = _run(ambiente)
    assert r.parse_status == "sem_hcl"
    assert not r.validate_ok
    assert r.status_validate == r.status_infracost == r.status_checkov == "pulado"
    assert r.custo_estimado is None and r.dentro_do_teto is None
    assert ambiente["fake"].calls == []


def test_erro_429_vira_status(ambiente, monkeypatch):
    monkeypatch.setattr(generator, "call_llm", _llm(None, status="limite_429"))
    r = _run(ambiente)
    assert r.status_api == "limite_429"
    assert r.parse_status == "sem_resposta"
    assert "geracao" in r.mensagens


def test_validate_falhando_registrado(ambiente, monkeypatch):
    from tests.fakes import VALIDATE_FALHA

    monkeypatch.setattr(generator, "call_llm", _llm(RESPOSTA_VALIDA))
    monkeypatch.setattr(validator, "run_command", FakeRunner(validate=VALIDATE_FALHA))
    r = _run(ambiente)
    assert r.status_validate == "falhou" and not r.validate_ok
    assert r.status_infracost == "pulado" and r.status_checkov == "pulado"
    assert r.custo_declarado == 80.0 and r.custo_estimado is None


def test_comparacao_de_prompts(ambiente, monkeypatch):
    monkeypatch.setattr(generator, "call_llm", _llm(RESPOSTA_VALIDA))
    resultados = pipeline.run_prompts("web_2tier", "100", ["generation_v1", "generation_v2"],
                                      runs_dir=ambiente["runs_dir"], db_path=ambiente["db_path"],
                                      budgets_path=ambiente["budgets_path"])

    assert [r.prompt_versao for r in resultados] == ["generation_v1", "generation_v2"]
    assert resultados[0].run_id.endswith("_v1") and resultados[1].run_id.endswith("_v2")
    assert all(r.teto_usd == 100.0 for r in resultados)
    prompts = [(ambiente["runs_dir"] / r.run_id / "prompt.txt").read_text(encoding="utf-8")
               for r in resultados]
    assert prompts[0] != prompts[1]
    salvos = {r["run_id"]: r["prompt_versao"] for r in storage.list_runs(ambiente["db_path"])}
    assert salvos == {r.run_id: r.prompt_versao for r in resultados}


def test_prompt_desconhecido(ambiente):
    with pytest.raises(ValueError):
        pipeline.run_once("web_2tier", "100", prompt_versao="generation_v99",
                          runs_dir=ambiente["runs_dir"], db_path=ambiente["db_path"],
                          budgets_path=ambiente["budgets_path"])


def test_budgets_ausente(tmp_path):
    with pytest.raises(pipeline.BudgetsAusentesError):
        pipeline.run_once("web_2tier", "100", runs_dir=tmp_path / "runs",
                          db_path=tmp_path / "runs.db", budgets_path=tmp_path / "nao_existe.json")


def test_compute_metrics_estimado_zero():
    m = pipeline.compute_metrics(10.0, 0.0, 100.0)
    assert m["divergencia_abs"] == 10.0 and m["divergencia_pct"] is None
