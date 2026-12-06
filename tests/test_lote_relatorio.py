"""Lote com retomada e relatório consolidado, sobre o pipeline com ferramentas simuladas."""
import json
from pathlib import Path

import pandas as pd
import pytest

import config
from core import generator, lote, relatorio, runner, storage
from tests.fakes import RESPOSTA_VALIDA, FakeRunner, infracost_json


@pytest.fixture
def ambiente(tmp_path, monkeypatch):
    budgets = tmp_path / "budgets.json"
    teto = {"custo_referencia_usd": 100.0, "tetos": {"60": 60.0, "100": 100.0, "120": 120.0}}
    budgets.write_text(json.dumps({"web_2tier": teto, "web_2tier_v2": teto}), encoding="utf-8")
    monkeypatch.setattr(config, "TF_PLUGIN_CACHE_DIR", tmp_path / "plugin-cache")
    monkeypatch.setattr(runner, "run_command", FakeRunner(infracost=[infracost_json(90)]))
    monkeypatch.setattr(lote, "_dormir", lambda s: None)
    # Modelo e preço fictícios: as contas de custo da API não dependem do provedor padrão.
    monkeypatch.setattr(config, "LLM_MODELO", "modelo-teste")
    monkeypatch.setitem(config.PRECO_USD_POR_MILHAO, "modelo-teste", {"entrada": 0.75, "saida": 3.75})
    estado = {"falhar": set(), "chamadas": 0}

    def fake_call(prompt, *a, **k):
        estado["chamadas"] += 1
        if estado["chamadas"] in estado["falhar"]:
            return {"status": "limite_429", "texto": None, "modelo_versao": None, "finish_reason": None,
                    "erro": "429 simulado", "tentativas": 5}
        return {"status": "ok", "texto": RESPOSTA_VALIDA, "modelo_versao": "gemini-teste-001",
                "finish_reason": "STOP", "erro": None, "tentativas": 1,
                "tokens_entrada": 1_000_000, "tokens_saida": 100_000, "tokens_raciocinio": 100_000}

    monkeypatch.setattr(generator, "call_llm", fake_call)
    kw = {"runs_dir": tmp_path / "runs", "db_path": tmp_path / "runs.db", "budgets_path": budgets}
    return {"tmp": tmp_path, "estado": estado, "kw": kw}


def _cfg(tmp_path, **extra):
    caminho = tmp_path / "lote.toml"
    linhas = ['nome = "teste"', 'cenarios = ["web_2tier_v2"]', 'tetos = ["60", "100"]',
              'prompts = ["generation_v1", "generation_v2"]', "repeticoes = 2",
              *[f"{k} = {v}" for k, v in extra.items()]]
    caminho.write_text("\n".join(linhas), encoding="utf-8")
    return lote.carregar(caminho)


def test_combinacoes_com_repeticao_no_laco_externo(tmp_path):
    cfg = _cfg(tmp_path)
    combos = lote.combinacoes(cfg)
    assert len(combos) == 8
    assert [c[3] for c in combos] == [1, 1, 1, 1, 2, 2, 2, 2]


def test_config_invalida(tmp_path):
    caminho = tmp_path / "ruim.toml"
    caminho.write_text('nome = "x"\ncenarios = ["nao_existe"]\ntetos = ["60"]\n'
                       'prompts = ["generation_v1"]\nrepeticoes = 1', encoding="utf-8")
    with pytest.raises(ValueError, match="cenarios"):
        lote.carregar(caminho)


def test_lote_retoma_e_refaz_falhas_da_api(ambiente):
    cfg = _cfg(ambiente["tmp"], max_falhas_api_seguidas=5)
    ambiente["estado"]["falhar"] = {3}
    r1 = lote.executar(cfg, avisar=lambda m: None, **ambiente["kw"])
    assert len(r1["executadas"]) == 8 and r1["falhas_api"] == 1

    r2 = lote.executar(cfg, avisar=lambda m: None, **ambiente["kw"])
    assert r2["puladas"] == 7 and len(r2["executadas"]) == 1  # só a que falhou

    r3 = lote.executar(cfg, avisar=lambda m: None, **ambiente["kw"])
    assert r3["executadas"] == [] and r3["puladas"] == 8
    linhas = storage.execucoes_do_lote("teste", ambiente["kw"]["db_path"])
    assert len(linhas) == 9  # 8 combinações + a refeita


def test_lote_interrompe_com_falhas_seguidas(ambiente):
    cfg = _cfg(ambiente["tmp"], max_falhas_api_seguidas=2)
    ambiente["estado"]["falhar"] = {1, 2, 3, 4}
    r = lote.executar(cfg, avisar=lambda m: None, **ambiente["kw"])
    assert r["interrompido"] and len(r["executadas"]) == 2


def test_relatorio_exporta_e_agrega(ambiente):
    cfg = _cfg(ambiente["tmp"])
    lote.executar(cfg, avisar=lambda m: None, **ambiente["kw"])
    destino = ambiente["tmp"] / "resultados"
    arquivos = relatorio.exportar(destino, lote_id="teste", db_path=ambiente["kw"]["db_path"])

    agg = pd.read_csv(arquivos["agregado"])
    assert len(agg) == 4 and set(agg["execucoes"]) == {2}
    linha = agg[(agg["teto_nivel"] == 60) & (agg["prompt_versao"] == "generation_v1")].iloc[0]
    assert linha["custo_medio"] == pytest.approx(90.0)
    assert linha["dentro_do_teto"] == 0.0  # 90 > 60
    linha100 = agg[(agg["teto_nivel"] == 100) & (agg["prompt_versao"] == "generation_v1")].iloc[0]
    assert linha100["dentro_da_faixa"] == 1.0
    # 2 execuções × (1M entrada × 0,75 + 0,2M saída × 3,75) / 1M = 2 × 1,50
    assert linha["custo_api_usd"] == pytest.approx(3.0)

    for nome in ("execucoes", "achados", "custos", "componentes", "severidades", "componentes_por_grupo"):
        assert arquivos[nome].exists(), nome
    md = arquivos["relatorio"].read_text(encoding="utf-8")
    assert "Custo estimado (Infracost)" in md and "Componentes atendidos" in md
    # Uma linha por componente (12), sem cruzar componente × prioridade.
    secao = md.split("## Componentes atendidos")[1].split("## Consumo da API")[0]
    linhas = [l for l in secao.splitlines() if l.startswith("| ") and not l.startswith("| Componente")]
    nomes = [l.split("|")[1].strip() for l in linhas]
    assert len(nomes) == 12 and len(set(nomes)) == 12
    assert sum("| essencial |" in l for l in linhas) == 3
    assert len(pd.read_csv(arquivos["execucoes"])) == 8


def test_relatorio_de_banco_vazio(tmp_path):
    arquivos = relatorio.exportar(tmp_path / "r", db_path=tmp_path / "vazio.db")
    assert "Sem execuções" in arquivos["relatorio"].read_text(encoding="utf-8")


def test_conferencia_banco_x_arquivos_brutos(ambiente):
    cfg = _cfg(ambiente["tmp"])
    lote.executar(cfg, avisar=lambda m: None, **ambiente["kw"])
    dados = relatorio.carregar("teste", ambiente["kw"]["db_path"])
    conf = relatorio.conferir(dados["execucoes"])
    assert not conf.empty and conf["confere"].all()
    assert {"custo_estimado", "checkov_failed", "trivy_failed", "validate_ok", "custo_declarado"} <= set(conf["campo"])

    # Adulterar um arquivo bruto precisa aparecer como divergência.
    pasta = Path(dados["execucoes"].iloc[0]["pasta"])
    bruto = json.loads((pasta / "infracost.json").read_text(encoding="utf-8"))
    bruto["totalMonthlyCost"] = "999.00"
    (pasta / "infracost.json").write_text(json.dumps(bruto), encoding="utf-8")
    conf = relatorio.conferir(dados["execucoes"])
    assert len(conf[~conf["confere"]]) == 1


def test_relatorio_com_todas_as_chamadas_falhando(ambiente):
    """Caso real do piloto no nível gratuito: 503 em todas as tentativas."""
    cfg = _cfg(ambiente["tmp"], max_falhas_api_seguidas=1)
    ambiente["estado"]["falhar"] = {1}
    lote.executar(cfg, avisar=lambda m: None, **ambiente["kw"])
    arquivos = relatorio.exportar(ambiente["tmp"] / "r", lote_id="teste", db_path=ambiente["kw"]["db_path"])
    agg = pd.read_csv(arquivos["agregado"])
    assert len(agg) == 1 and agg.iloc[0]["respostas_api"] == 0
    assert "Validade sintática" in arquivos["relatorio"].read_text(encoding="utf-8")


def test_lote_para_no_limite_de_gasto(ambiente):
    # Cada execução custa US$ 1,50 (1M entrada + 0,2M saída). Limite 4,00 e folga 0,30:
    # antes da 1ª: 0 + 0,3; da 2ª: 1,5 + 0,3; da 3ª: 3,0 + 0,3 (todas <= 4, rodam);
    # antes da 4ª: 4,5 + 0,3 > 4, para. O limite só segura se a folga cobrir uma execução.
    cfg = _cfg(ambiente["tmp"], limite_custo_api_usd=4.0)
    r = lote.executar(cfg, avisar=lambda m: None, **ambiente["kw"])
    assert len(r["executadas"]) == 3
    assert "limite" in r["interrompido"]
    assert r["custo_api_usd"] == pytest.approx(4.5)
