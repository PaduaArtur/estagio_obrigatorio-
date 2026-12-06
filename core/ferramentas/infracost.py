"""Infracost: custo mensal estimado (preço de tabela + premissas de uso)."""
from __future__ import annotations

from pathlib import Path

import config
from core import runner
from core.runner import ERRO, FALHOU, OK, step_result


def estimate(pasta: str | Path, out_dir: str | Path | None = None,
             usage_file: str | Path | None = None) -> dict:
    pasta = Path(pasta)
    out = Path(out_dir) if out_dir else pasta
    usage = Path(usage_file) if usage_file else config.USAGE_FILE
    env = {"INFRACOST_SKIP_UPDATE_CHECK": "true", "INFRACOST_NO_COLOR": "true"}

    res = runner.run_command([config.INFRACOST_BIN, "breakdown", "--path", str(pasta.resolve()),
                              "--format", "json", "--usage-file", str(usage.resolve()), "--no-color"],
                             timeout=config.TIMEOUTS["infracost"], extra_env=env)
    if res["status"] != OK:
        return step_result(res["status"], erro=res["erro"])
    runner.gravar(out / "infracost.json", res["stdout"])
    if res["returncode"] != 0:
        return step_result(FALHOU, erro="infracost breakdown falhou: "
                           + runner.resumo(res["stderr"] or res["stdout"]))
    try:
        data = runner.carregar_json(res["stdout"])
    except ValueError as exc:
        return step_result(ERRO, erro=f"Saída do infracost ilegível ({exc}).")

    recursos = []
    for projeto in data.get("projects") or []:
        for r in (projeto.get("breakdown") or {}).get("resources") or []:
            recursos.append({
                "recurso": r.get("name"),
                "tipo": r.get("resourceType"),
                "custo": runner.to_float(r.get("monthlyCost")),
            })
    total = runner.to_float(data.get("totalMonthlyCost"))
    if total is None:
        total = sum(r["custo"] or 0.0 for r in recursos)
    resumo = data.get("summary") or {}
    return step_result(OK, {
        "custo_mensal_total_usd": total,
        "moeda": data.get("currency"),
        "recursos": recursos,
        "recursos_nao_suportados": resumo.get("totalUnsupportedResources"),
        "recursos_sem_preco": resumo.get("totalNoPriceResources"),
        "tipos_nao_suportados": resumo.get("unsupportedResourceCounts") or {},
    })
