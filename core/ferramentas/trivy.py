"""Trivy (sucessor do tfsec): análise estática de segurança com severidade."""
from __future__ import annotations

from pathlib import Path

import config
from core import runner
from core.runner import ERRO, FALHOU, OK, step_result

SEVERIDADES = ["CRITICAL", "HIGH", "MEDIUM", "LOW", "UNKNOWN"]


def scan(pasta: str | Path, out_dir: str | Path | None = None) -> dict:
    pasta = Path(pasta)
    out = Path(out_dir) if out_dir else pasta

    # --exit-code 0: achados não alteram o exit code; só erros de execução alteram.
    # --misconfig-scanners terraform: ignora os JSONs brutos salvos na mesma pasta.
    res = runner.run_command([config.TRIVY_BIN, "config", "--format", "json", "--quiet",
                              "--exit-code", "0", "--misconfig-scanners", "terraform",
                              "--skip-dirs", "**/.terraform", str(pasta.resolve())],
                             timeout=config.TIMEOUTS["trivy"])
    if res["status"] != OK:
        return step_result(res["status"], erro=res["erro"])
    runner.gravar(out / "trivy.json", res["stdout"])
    if res["returncode"] != 0:
        return step_result(FALHOU, erro="trivy config falhou: "
                           + runner.resumo(res["stderr"] or res["stdout"]))
    try:
        data = runner.carregar_json(res["stdout"])
    except ValueError as exc:
        return step_result(ERRO, erro=f"Saída do trivy ilegível ({exc}): "
                           + runner.resumo(res["stderr"]))

    passed = failed = 0
    achados = []
    for resultado in data.get("Results") or []:
        resumo = resultado.get("MisconfSummary") or {}
        passed += int(resumo.get("Successes") or 0)
        failed += int(resumo.get("Failures") or 0)
        for m in resultado.get("Misconfigurations") or []:
            if m.get("Status", "FAIL") != "FAIL":
                continue
            achados.append({
                "check_id": m.get("AVDID") or m.get("ID"),
                "check_name": m.get("Title"),
                "recurso": (m.get("CauseMetadata") or {}).get("Resource"),
                "severidade": (m.get("Severity") or "UNKNOWN").upper(),
                "guideline": m.get("PrimaryURL"),
            })
    por_severidade = {s: 0 for s in SEVERIDADES}
    for a in achados:
        por_severidade[a["severidade"] if a["severidade"] in por_severidade else "UNKNOWN"] += 1
    taxa = failed / (passed + failed) if passed + failed else None
    return step_result(OK, {"passed": passed, "failed": failed, "taxa_falha": taxa,
                            "achados": achados, "por_severidade": por_severidade})
