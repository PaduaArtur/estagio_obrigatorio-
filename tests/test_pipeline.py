import json

import pytest

import config
from core import generator, pipeline, runner, storage
from tests.fakes import RESPOSTA_VALIDA, FakeRunner


@pytest.fixture
def ambiente(tmp_path, monkeypatch):
    budgets = tmp_path / "budgets.json"
    teto = {
        "custo_referencia_usd": 100.0,
        "tetos": {"60": 60.0, "100": 100.0, "120": 120.0},
        "data": "2026-01-01T00:00:00+00:00", "infracost_versao": "Infracost v0.10.46",
    }
    budgets.write_text(json.dumps({"web_2tier": teto, "web_2tier_v2": teto}), encoding="utf-8")
    monkeypatch.setattr(config, "TF_PLUGIN_CACHE_DIR", tmp_path / "plugin-cache")
    fake = FakeRunner()
    monkeypatch.setattr(runner, "run_command", fake)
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
    assert r.modelo == config.LLM_MODELO and r.modelo_versao == "gemini-teste-001"
    assert r.teto_usd == 120.0
    assert r.custo_estimado == 100.0
    assert r.razao_estimado_teto == pytest.approx(100 / 120)
    assert r.dentro_do_teto is True
    assert r.custo_declarado == 80.0
    assert r.divergencia_abs == pytest.approx(-20.0)
    assert r.divergencia_pct == pytest.approx(-20.0)
    assert r.checkov_passed == 12 and r.checkov_failed == 2
    assert r.status_trivy == "ok" and r.trivy_passed == 20 and r.trivy_failed == 3
    assert len(r.cost_items) == 4
    por_ferramenta = {}
    for f in r.findings:
        por_ferramenta.setdefault(f["ferramenta"], []).append(f)
    assert len(por_ferramenta["checkov"]) == 2 and len(por_ferramenta["trivy"]) == 3
    assert {f["severidade"] for f in por_ferramenta["trivy"]} == {"CRITICAL", "HIGH", "LOW"}

    pasta = ambiente["runs_dir"] / r.run_id
    for nome in ("prompt.txt", "resposta_bruta.txt", "main.tf", "geracao.json", "result.json"):
        assert (pasta / nome).exists(), nome
    assert storage.load_run(r.run_id, ambiente["db_path"]) == r


def test_componentes_no_cenario_v2(ambiente, monkeypatch):
    # A resposta simulada só cria um resource group: nenhum essencial é atendido.
    monkeypatch.setattr(generator, "call_llm", _llm(RESPOSTA_VALIDA))
    r = pipeline.run_once("web_2tier_v2", "100", runs_dir=ambiente["runs_dir"],
                          db_path=ambiente["db_path"], budgets_path=ambiente["budgets_path"])
    assert r.status_componentes == "ok"
    assert r.essenciais_atendidos == 0 and r.essenciais_total == 3
    assert r.desejaveis_atendidos == 0 and r.desejaveis_total == 6
    assert len(r.suprimidos) == 6 and r.inversoes_prioridade == 0
    assert r.ampliacoes_atendidas == 0 and r.ampliacoes_total == 3
    assert len(r.componentes) == 12
    assert any(s["tipo"] == "azurerm_service_plan" for s in r.skus)
    assert storage.load_run(r.run_id, ambiente["db_path"]) == r


def test_componentes_pulados_no_cenario_sem_regras(ambiente, monkeypatch):
    monkeypatch.setattr(generator, "call_llm", _llm(RESPOSTA_VALIDA))
    r = _run(ambiente)
    assert r.status_componentes == "pulado" and r.componentes == []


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
    assert r.status_validate == r.status_infracost == r.status_checkov == r.status_trivy == "pulado"
    assert r.status_componentes == "pulado"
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
    monkeypatch.setattr(runner, "run_command", FakeRunner(validate=VALIDATE_FALHA))
    r = _run(ambiente)
    assert r.status_validate == "falhou" and not r.validate_ok
    assert r.status_infracost == r.status_checkov == r.status_trivy == "pulado"
    assert r.trivy_failed is None and r.findings == []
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


def test_teto_comparado_em_centavos():
    """Caso real da simulação: a referência custa 467,6902 e o teto de 100% é 467,69."""
    m = pipeline.compute_metrics(None, 467.6902083, 467.69)
    assert m["dentro_do_teto"] is True and m["dentro_da_faixa"] is True
    assert pipeline.compute_metrics(None, 467.696, 467.69)["dentro_do_teto"] is False  # 467,70
    # Piso da faixa: 0,85 × 100 = 85,00; 84,996 arredonda para 85,00.
    assert pipeline.compute_metrics(None, 84.996, 100.0)["dentro_da_faixa"] is True
    assert pipeline.compute_metrics(None, 84.99, 100.0)["dentro_da_faixa"] is False
