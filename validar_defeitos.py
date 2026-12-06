"""Valida as verificações da ferramenta com configurações defeituosas conhecidas.

Cada pasta em tests/fixtures/defeitos/ tem um defeito plantado; as expectativas
estão em tests/fixtures/defeitos/esperado.json e foram escritas antes da
execução. O script roda as ferramentas reais (terraform, plano simulado,
Infracost, Checkov, Trivy) sobre uma cópia de cada pasta, compara o resultado
com o esperado e grava as saídas brutas em evidencias/defeitos/<data>/.

Uso: python validar_defeitos.py [--defeito NOME ...]
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

import config
from core import pipeline, validator
from core.ferramentas import terraform

FIXTURES = config.BASE_DIR / "tests" / "fixtures" / "defeitos"
EVIDENCIAS = config.BASE_DIR / "evidencias" / "defeitos"
ORDEM_SEVERIDADE = ["LOW", "MEDIUM", "HIGH", "CRITICAL"]


def _checar(nome: str, esperado: dict, r: dict) -> list[tuple[str, bool, str]]:
    """Lista de (verificação, passou, detalhe)."""
    checagens = []
    for etapa, status in esperado.get("status", {}).items():
        obtido = r[etapa]["status"]
        checagens.append((f"{etapa} = {status}", obtido == status, f"obtido: {obtido}"))
    for etapa, trecho in esperado.get("erro_contem", {}).items():
        erro = r[etapa].get("erro") or ""
        checagens.append((f"erro de {etapa} cita '{trecho}'", trecho in erro, erro[:200]))
    if "checkov_falha" in esperado:
        ids = {a["check_id"] for a in r["checkov"]["dados"].get("achados", [])}
        for cid in esperado["checkov_falha"]:
            checagens.append((f"checkov reprova {cid}", cid in ids, f"{len(ids)} checks reprovados"))
    if "trivy_falha_em" in esperado:
        achados = r["trivy"]["dados"].get("achados", [])
        minimo = esperado.get("trivy_severidade_minima")
        for recurso in esperado["trivy_falha_em"]:
            doRecurso = [a for a in achados if a["recurso"] == recurso]
            if minimo:
                doRecurso = [a for a in doRecurso if a["severidade"] in ORDEM_SEVERIDADE
                             and ORDEM_SEVERIDADE.index(a["severidade"]) >= ORDEM_SEVERIDADE.index(minimo)]
            rotulo = f"trivy reprova {recurso}" + (f" com severidade >= {minimo}" if minimo else "")
            checagens.append((rotulo, bool(doRecurso),
                              ", ".join(f"{a['check_id']} ({a['severidade']})" for a in doRecurso) or "nenhum"))
    if "custo_acima_de" in esperado:
        alvo = esperado["custo_acima_de"]
        teto = pipeline.get_teto_usd(pipeline.load_budgets(), alvo["cenario"], alvo["nivel"])
        custo = (r["infracost"]["dados"] or {}).get("custo_mensal_total_usd")
        checagens.append((f"custo > teto {alvo['cenario']}/{alvo['nivel']}% (US$ {teto:.2f})",
                          custo is not None and custo > teto, f"custo estimado: US$ {custo}"))
    return checagens


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--defeito", nargs="*", help="só estes defeitos (padrão: todos)")
    args = parser.parse_args(argv)

    esperados = json.loads((FIXTURES / "esperado.json").read_text(encoding="utf-8"))
    nomes = args.defeito or [n for n in esperados if not n.startswith("_")]
    destino = EVIDENCIAS / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    destino.mkdir(parents=True)

    relatorio = {"data": datetime.now(timezone.utc).isoformat(timespec="seconds"), "defeitos": {}}
    linhas = ["| Defeito | Detecta | Verificação | Resultado | Detalhe |", "|---|---|---|---|---|"]
    total = falhas = 0
    for nome in nomes:
        esperado = esperados[nome]
        pasta = destino / nome
        shutil.copytree(FIXTURES / nome, pasta)
        print(f"== {nome}: {esperado['descricao']}")
        try:
            r = validator.validate_all(pasta)
        finally:
            terraform.limpar(pasta)
        checagens = _checar(nome, esperado, r)
        for rotulo, ok, detalhe in checagens:
            total += 1
            falhas += not ok
            print(f"   [{'ok' if ok else 'FALHOU'}] {rotulo} — {detalhe}")
            linhas.append(f"| {nome} | {esperado['detecta']} | {rotulo} | "
                          f"{'conforme' if ok else 'NÃO conforme'} | {detalhe.replace('|', '/')} |")
        relatorio["defeitos"][nome] = {
            "esperado": esperado,
            "status": {e: v["status"] for e, v in r.items()},
            "erros": {e: v["erro"] for e, v in r.items() if v.get("erro")},
            "checagens": [{"verificacao": c, "conforme": ok, "detalhe": d} for c, ok, d in checagens],
        }

    relatorio["resumo"] = {"verificacoes": total, "conformes": total - falhas}
    (destino / "resultado.json").write_text(json.dumps(relatorio, ensure_ascii=False, indent=2),
                                            encoding="utf-8")
    (destino / "resultado.md").write_text(
        f"# Validação com defeitos plantados ({relatorio['data']})\n\n"
        f"{total - falhas} de {total} verificações conformes ao esperado.\n\n" + "\n".join(linhas) + "\n",
        encoding="utf-8")
    print(f"\n{total - falhas}/{total} verificações conformes. Evidências em {destino}")
    return 0 if falhas == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
