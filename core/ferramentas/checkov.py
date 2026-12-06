"""Checkov: análise estática de segurança.

Sem a chave da Prisma Cloud o Checkov não informa severidade; ela vem do
mapeamento próprio e fixo de core/ferramentas/severidade.py.
"""
from __future__ import annotations

from pathlib import Path

import config
from core import runner
from core.ferramentas import severidade as mapa
from core.runner import ERRO, OK, step_result

SEVERIDADES = ["CRITICAL", "HIGH", "MEDIUM", "LOW", "UNKNOWN"]


def taxa_falha(passed: int | None, failed: int | None) -> float | None:
    """failed / (passed + failed): normaliza pelo número de checks avaliados."""
    if passed is None or failed is None or passed + failed == 0:
        return None
    return failed / (passed + failed)


def scan(pasta: str | Path, out_dir: str | Path | None = None) -> dict:
    pasta = Path(pasta)
    out = Path(out_dir) if out_dir else pasta
    env = {"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", "LOG_LEVEL": "WARNING"}

    res = runner.run_command([config.CHECKOV_BIN, "-d", str(pasta.resolve()), "-o", "json",
                              "--framework", "terraform", "--skip-path", r"\.terraform"],
                             timeout=config.TIMEOUTS["checkov"], extra_env=env)
    if res["status"] != OK:
        return step_result(res["status"], erro=res["erro"])
    runner.gravar(out / "checkov.json", res["stdout"])
    # Exit code 1 apenas indica checks com falha; o que decide é o JSON.
    try:
        data = runner.carregar_json(res["stdout"])
    except ValueError as exc:
        return step_result(ERRO, erro=f"checkov terminou com código {res['returncode']} sem JSON "
                           f"válido ({exc}): " + runner.resumo(res["stderr"]))

    relatorios = data if isinstance(data, list) else [data]
    passed = failed = skipped = 0
    achados = []
    for rel in relatorios:
        if not isinstance(rel, dict):
            continue
        # Sem recursos, o checkov devolve só o resumo, sem "results".
        resumo = rel.get("summary") or rel
        passed += int(resumo.get("passed") or 0)
        failed += int(resumo.get("failed") or 0)
        skipped += int(resumo.get("skipped") or 0)
        for c in (rel.get("results") or {}).get("failed_checks") or []:
            classe = mapa.classificar(c.get("check_id"), c.get("check_name"))
            achados.append({
                "check_id": c.get("check_id"),
                "check_name": c.get("check_name"),
                "recurso": c.get("resource"),
                # Severidade do próprio Checkov (só com Prisma Cloud) tem precedência.
                "severidade": (c.get("severity") or classe["severidade"]).upper(),
                "categoria": classe["categoria"],
                "origem_severidade": "checkov" if c.get("severity") else classe["origem_severidade"],
                "guideline": c.get("guideline"),
            })
    por_severidade = {s: 0 for s in SEVERIDADES}
    for a in achados:
        por_severidade[a["severidade"] if a["severidade"] in por_severidade else "UNKNOWN"] += 1
    return step_result(OK, {"passed": passed, "failed": failed, "skipped": skipped,
                            "taxa_falha": taxa_falha(passed, failed),
                            "por_severidade": por_severidade,
                            "achados": achados, "exit_code": res["returncode"]})
