"""Fumaça da interface: a página abre e mostra uma execução e uma comparação sem exceção."""
import json

import pytest

import config
from core import generator, pipeline, runner
from tests.fakes import FakeRunner, infracost_json

testing = pytest.importorskip("streamlit.testing.v1")

RESPOSTA = """```hcl
terraform {
  required_providers {
    azurerm = { source = "hashicorp/azurerm" }
  }
}
provider "azurerm" {
  features {}
}
resource "azurerm_resource_group" "main" {
  name     = "rg"
  location = "eastus"
}
```

```json
{"custo_mensal_declarado_usd": 90.0, "justificativa": "Custa US$ 90 e cabe no teto de US$ 100."}
```
"""


@pytest.fixture
def execucoes(tmp_path, monkeypatch):
    budgets = tmp_path / "budgets.json"
    teto = {"custo_referencia_usd": 100.0, "tetos": {"60": 60.0, "100": 100.0, "120": 120.0},
            "data": "2026-12-06T00:00:00+00:00", "infracost_versao": "Infracost teste"}
    budgets.write_text(json.dumps({"web_2tier": teto, "web_2tier_v2": teto}), encoding="utf-8")
    for nome, valor in (("TF_PLUGIN_CACHE_DIR", tmp_path / "cache"), ("DB_PATH", tmp_path / "runs.db"),
                        ("RUNS_DIR", tmp_path / "runs"), ("BUDGETS_PATH", budgets)):
        monkeypatch.setattr(config, nome, valor)
    monkeypatch.setattr(runner, "run_command", FakeRunner(infracost=[infracost_json(50), infracost_json(90)]))
    monkeypatch.setattr(generator, "call_llm", lambda p, *a, **k: {
        "status": "ok", "texto": RESPOSTA, "modelo_versao": "gemini-teste", "finish_reason": "STOP",
        "erro": None, "tentativas": 1, "tokens_entrada": 100, "tokens_saida": 50, "tokens_raciocinio": 10})
    return [pipeline.run_once("web_2tier_v2", "100", prompt_versao=v)
            for v in ("generation_v3", "generation_v1")]


def _abrir(ids):
    at = testing.AppTest.from_file(str(config.BASE_DIR / "app.py"), default_timeout=60)
    at.session_state["exibir"] = ids
    return at.run()


def test_pagina_mostra_uma_execucao(execucoes):
    at = _abrir([execucoes[0].run_id])  # v3: 50 -> ajuste -> 90
    assert not at.exception, at.exception
    textos = " ".join(c.value for c in at.caption)
    assert "Justificativa da LLM: Custa US\\$ 90" in textos  # "$" escapado
    assert any("Realimentação" in i.value for i in at.info)
    assert any("Plano (terraform test" in m.value for m in at.markdown)


def test_pagina_compara_prompts(execucoes):
    at = _abrir([r.run_id for r in execucoes])
    assert not at.exception, at.exception
    assert len(at.tabs) == 2
