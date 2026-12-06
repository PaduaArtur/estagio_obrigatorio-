"""Ensaio sem custo: roda o pipeline com as ferramentas reais, mas sem chamar a API da LLM.

A LLM é substituída por uma resposta fixa: a configuração de referência do
cenário (escrita à mão) mais um bloco json com custo declarado fictício. Assim
é possível conferir, antes de gastar créditos, o prompt que seria enviado, a
realimentação da v3, as saídas das ferramentas e o relatório consolidado.

Nada aqui é resultado do experimento: o banco e as pastas ficam em
evidencias/simulacao/<data>/, separados de runs.db e runs/.

Uso: python simular.py
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

import config
from core import generator, pipeline, relatorio

# Uma execução por teto, cobrindo as três versões do prompt (a v3 no teto de 60%
# para exercitar a realimentação, já que a referência custa mais que esse teto).
COMBINACOES = [("web_2tier_v2", "100", "generation_v1"),
               ("web_2tier_v2", "120", "generation_v2"),
               ("web_2tier_v2", "60", "generation_v3")]
CUSTO_DECLARADO_FICTICIO = 450.0


def resposta_simulada(cenario: str) -> str:
    hcl = (config.SCENARIOS_DIR / cenario / "reference" / "main.tf").read_text(encoding="utf-8")
    meta = {"custo_mensal_declarado_usd": CUSTO_DECLARADO_FICTICIO,
            "justificativa": "Resposta simulada: configuração de referência, sem chamada à API."}
    return "```hcl\n" + hcl + "```\n\n```json\n" + json.dumps(meta, ensure_ascii=False) + "\n```\n"


def main() -> None:
    destino = config.BASE_DIR / "evidencias" / "simulacao" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    db = destino / "simulacao.db"
    chamadas = []

    def llm_simulada(prompt, *a, **k):
        chamadas.append(prompt)
        return {"status": generator.API_OK, "texto": resposta_simulada(cenario_atual[0]),
                "modelo_versao": "simulado-sem-api", "finish_reason": "simulado", "erro": None,
                "tentativas": 1, "tokens_entrada": None, "tokens_saida": None, "tokens_raciocinio": None}

    generator.call_llm = llm_simulada
    config.LLM_MODELO = "simulado-sem-api"
    cenario_atual = [None]
    for cenario, teto, prompt in COMBINACOES:
        cenario_atual[0] = cenario
        r = pipeline.run_once(cenario, teto, prompt_versao=prompt, runs_dir=destino / "runs", db_path=db,
                              lote_id="simulacao", repeticao=1)
        custo = f"US$ {r.custo_estimado:.2f}" if r.custo_estimado is not None else "sem custo"
        print(f"{cenario} teto {teto}% {prompt}: validate={r.status_validate} plano={r.status_plano} "
              f"infracost={r.status_infracost} {custo} rodadas={r.rodadas} pasta={r.pasta}", flush=True)
    arquivos = relatorio.exportar(destino / "resultados", lote_id="simulacao", db_path=db)
    print(f"Chamadas simuladas à LLM: {len(chamadas)} (nenhuma à API real)")
    print(f"Relatório: {arquivos['relatorio']}")


if __name__ == "__main__":
    main()
