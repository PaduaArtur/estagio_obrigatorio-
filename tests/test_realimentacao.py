"""Realimentação de custo e de erros (prompt generation_v3) no pipeline."""
import json

import pytest

import config
from core import generator, pipeline, runner, storage
from tests.fakes import (PLANO_FALHA, PLANO_OK, RESPOSTA_VALIDA, VALIDATE_FALHA, VALIDATE_OK,
                         FakeRunner, infracost_json)


@pytest.fixture
def ambiente(tmp_path, monkeypatch):
    budgets = tmp_path / "budgets.json"
    teto = {"custo_referencia_usd": 100.0, "tetos": {"60": 60.0, "100": 100.0, "120": 120.0}}
    budgets.write_text(json.dumps({"web_2tier": teto, "web_2tier_v2": teto}), encoding="utf-8")
    monkeypatch.setattr(config, "TF_PLUGIN_CACHE_DIR", tmp_path / "plugin-cache")
    prompts = []

    def fake_call(prompt, *a, **k):
        prompts.append(prompt)
        return {"status": "ok", "texto": RESPOSTA_VALIDA, "modelo_versao": "gemini-teste-001",
                "finish_reason": "STOP", "erro": None, "tentativas": 1,
                "tokens_entrada": 1000, "tokens_saida": 500, "tokens_raciocinio": 100}

    monkeypatch.setattr(generator, "call_llm", fake_call)
    return {"tmp": tmp_path, "budgets": budgets, "prompts": prompts, "monkeypatch": monkeypatch}


def _run(amb, fake, prompt="generation_v3", nivel="100", **kw):
    amb["monkeypatch"].setattr(runner, "run_command", fake)
    return pipeline.run_once("web_2tier", nivel, prompt_versao=prompt, runs_dir=amb["tmp"] / "runs",
                             db_path=amb["tmp"] / "runs.db", budgets_path=amb["budgets"], **kw)


def test_abaixo_do_piso_pede_ajuste_e_para_na_faixa(ambiente):
    r = _run(ambiente, FakeRunner(infracost=[infracost_json(50), infracost_json(90)]))

    assert r.rodadas == 2
    assert r.faixa_min == 0.85
    assert r.custo_estimado_inicial == 50.0 and r.razao_inicial == pytest.approx(0.5)
    assert r.custo_estimado == 90.0 and r.dentro_da_faixa is True and r.dentro_do_teto is True
    assert r.tokens_entrada == 2000 and r.tokens_saida == 1000 and r.tokens_raciocinio == 200
    assert r.tentativas_api == 2

    # Segunda chamada: conversa com o prompt, a resposta e o retorno da ferramenta.
    conversa = ambiente["prompts"][1]
    assert [t["role"] for t in conversa] == ["user", "model", "user"]
    assert "ABAIXO do piso" in conversa[-1]["texto"]
    assert "US$ 85.00 e US$ 100.00" in conversa[-1]["texto"]
    assert "azurerm_service_plan.main: US$ 50.00" in conversa[-1]["texto"]

    pasta = ambiente["tmp"] / "runs" / r.run_id
    for n in ("0", "1"):
        assert (pasta / "rodadas" / n / "main.tf").exists()
    assert (pasta / "main.tf").exists() and (pasta / "result.json").exists()
    assert (pasta / "rodadas" / "1" / "conversa.json").exists()
    assert json.loads((pasta / "infracost.json").read_text(encoding="utf-8"))["totalMonthlyCost"] == "90.00"
    assert not any(p.name == ".terraform" for p in pasta.rglob("*"))
    assert storage.load_run(r.run_id, ambiente["tmp"] / "runs.db") == r


def test_acima_do_teto_esgota_os_ajustes(ambiente):
    r = _run(ambiente, FakeRunner(infracost=[infracost_json(150)]))
    assert r.rodadas == 3  # inicial + 2 ajustes
    assert r.dentro_do_teto is False and r.dentro_da_faixa is False
    assert all("ACIMA do teto" in p[-1]["texto"] for p in ambiente["prompts"][1:])


def test_ja_na_faixa_nao_ajusta(ambiente):
    r = _run(ambiente, FakeRunner(infracost=[infracost_json(95)]))
    assert r.rodadas == 1 and len(ambiente["prompts"]) == 1
    assert r.custo_estimado == r.custo_estimado_inicial == 95.0


def test_erro_de_validate_e_devolvido_e_corrigido(ambiente):
    r = _run(ambiente, FakeRunner(validate=[VALIDATE_FALHA, VALIDATE_OK], infracost=[infracost_json(90)]))
    assert r.validate_ok_inicial is False and r.validate_ok is True
    assert r.custo_estimado_inicial is None and r.custo_estimado == 90.0
    assert "terraform validate reprovou" in ambiente["prompts"][1][-1]["texto"]
    assert "Reference to undeclared input variable" in ambiente["prompts"][1][-1]["texto"]


def test_erro_de_plano_e_devolvido(ambiente):
    r = _run(ambiente, FakeRunner(plano=[PLANO_FALHA, PLANO_OK], infracost=[infracost_json(90)]))
    assert r.status_plano == "ok" and r.rodadas == 2
    assert "Invalid count argument" in ambiente["prompts"][1][-1]["texto"]


def test_prompts_sem_realimentacao_fazem_uma_rodada(ambiente):
    r = _run(ambiente, FakeRunner(infracost=[infracost_json(50)]), prompt="generation_v2")
    assert r.rodadas == 1 and r.faixa_min is None
    assert r.dentro_da_faixa is False  # métrica de análise vale para todos os prompts
    pasta = ambiente["tmp"] / "runs" / r.run_id
    assert not (pasta / "rodadas").exists()


def test_lote_e_repeticao_gravados(ambiente):
    r = _run(ambiente, FakeRunner(infracost=[infracost_json(95)]), lote_id="lote-x", repeticao=2)
    lido = storage.load_run(r.run_id, ambiente["tmp"] / "runs.db")
    assert lido.lote_id == "lote-x" and lido.repeticao == 2


def test_feedback_sem_hcl():
    ger = {"hcl": None}
    texto = pipeline.montar_feedback(ger, {}, 100.0, 85.0)
    assert "não trouxe o bloco ```hcl" in texto


def test_erro_de_plano_vem_junto_com_o_custo_fora_da_faixa(ambiente):
    """Caso real: plano reprovado e custo abaixo do piso; antes só o plano era devolvido."""
    r = _run(ambiente, FakeRunner(plano=[PLANO_FALHA, PLANO_OK], infracost=[infracost_json(68), infracost_json(90)]))
    feedback = ambiente["prompts"][1][-1]["texto"]
    assert "Invalid count argument" in feedback
    assert "Além disso" in feedback and "ABAIXO do piso" in feedback and "US$ 68.00" in feedback
    assert "Corrija esses erros e ajuste o custo" in feedback
    assert r.rodadas == 2 and r.dentro_da_faixa is True


def test_plano_inconclusivo_nao_e_devolvido_como_erro():
    ger = {"hcl": "x"}
    val = {"terraform": {"status": runner.OK},
           "plano": {"status": runner.ERRO, "erro": "Plano inconclusivo: o provider simulado ..."},
           "infracost": {"status": runner.OK, "dados": {"custo_mensal_total_usd": 70.0,
                                                         "recursos": [{"recurso": "a", "custo": 70.0}]}}}
    texto = pipeline.montar_feedback(ger, val, 100.0, 85.0)
    assert "plan reprovou" not in texto and "ABAIXO do piso" in texto
    val["infracost"]["dados"]["custo_mensal_total_usd"] = 90.0
    assert pipeline.montar_feedback(ger, val, 100.0, 85.0) is None


FRONT_DOOR = {"azurerm_cdn_frontdoor_profile": 1, "azurerm_cdn_frontdoor_firewall_policy": 1}


def test_recurso_sem_estimativa_nao_vira_abaixo_do_piso(ambiente):
    """Caso real: Front Door Premium (não estimado) deixou o total em 34% do teto e o feedback
    pedia para gastar mais. Agora pede a troca do recurso e não fala em piso."""
    r = _run(ambiente, FakeRunner(infracost=[infracost_json(40, FRONT_DOOR), infracost_json(90)]))
    feedback = ambiente["prompts"][1][-1]["texto"]
    assert "SEM CUSTO TOTAL CONHECIDO" in feedback and "azurerm_cdn_frontdoor_profile" in feedback
    assert "ABAIXO do piso" not in feedback and "Application Gateway" in feedback
    assert r.rodadas == 2 and r.custo_incompleto is False and r.dentro_da_faixa is True


def test_custo_incompleto_registrado_e_sem_afirmar_teto(ambiente):
    r = _run(ambiente, FakeRunner(infracost=[infracost_json(40, FRONT_DOOR)]), prompt="generation_v1")
    assert r.custo_incompleto is True and r.custo_estimado == 40.0
    assert r.dentro_do_teto is None and r.dentro_da_faixa is None  # 40 é só um piso
    assert "Custo incompleto" in r.mensagens["infracost"]
    lido = storage.load_run(r.run_id, ambiente["tmp"] / "runs.db")
    assert lido.custo_incompleto is True


def test_custo_incompleto_acima_do_teto_continua_fora():
    m = pipeline.compute_metrics(None, 130.0, 100.0, incompleto=True)
    assert m["dentro_do_teto"] is False and m["dentro_da_faixa"] is False
    m = pipeline.compute_metrics(None, 90.0, 100.0, incompleto=True)
    assert m["dentro_do_teto"] is None and m["dentro_da_faixa"] is None


def test_acima_do_teto_com_recurso_sem_estimativa_pede_as_duas_coisas():
    ger = {"hcl": "x"}
    val = {"terraform": {"status": runner.OK}, "plano": {"status": runner.OK},
           "infracost": {"status": runner.OK, "dados": {"custo_mensal_total_usd": 130.0, "recursos": [],
                                                         "tipos_nao_suportados": FRONT_DOOR}}}
    texto = pipeline.montar_feedback(ger, val, 100.0, 85.0)
    assert "ACIMA do teto" in texto and "sem contar os recursos" in texto and "Substitua também" in texto
