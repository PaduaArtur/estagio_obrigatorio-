"""Calcula o custo estimado da configuração de referência e grava budgets.json.

Uso: python compute_reference.py [--cenario web_2tier]
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone

import config
from core import validator


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cenario", default=config.SCENARIOS[0], choices=config.SCENARIOS)
    args = parser.parse_args(argv)

    ref = config.SCENARIOS_DIR / args.cenario / "reference"
    out = ref / "outputs"
    print(f"Referência: {ref}")

    print("[1/3] terraform init -backend=false + validate ...")
    tf = validator.validate_terraform(ref, out)
    if tf["status"] != validator.OK:
        print(f"  ERRO ({tf['status']}): {tf['erro']}")
        return 1
    print("  ok: validado estaticamente")

    print("[2/3] infracost breakdown ...")
    ic = validator.estimate_cost(ref, out)
    if ic["status"] != validator.OK or ic["dados"].get("custo_mensal_total_usd") is None:
        print(f"  ERRO ({ic['status']}): {ic['erro']}")
        print("  Dica: rode `infracost auth login` antes.")
        return 1
    custo = ic["dados"]["custo_mensal_total_usd"]

    print("[3/3] checkov (informativo) ...")
    ck = validator.scan_security(ref, out)
    if ck["status"] == validator.OK:
        print(f"  passed={ck['dados']['passed']} failed={ck['dados']['failed']}")
    else:
        print(f"  aviso ({ck['status']}): {ck['erro']}")

    budgets = {}
    if config.BUDGETS_PATH.exists():
        budgets = json.loads(config.BUDGETS_PATH.read_text(encoding="utf-8"))
    budgets[args.cenario] = {
        "custo_referencia_usd": round(custo, 2),
        "tetos": {nivel: round(custo * fator, 2) for nivel, fator in config.TIERS.items()},
        "data": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "infracost_versao": validator.tool_version(config.INFRACOST_BIN),
        "usage_file": config.USAGE_FILE.name,
    }
    config.BUDGETS_PATH.write_text(json.dumps(budgets, ensure_ascii=False, indent=2) + "\n",
                                   encoding="utf-8")

    b = budgets[args.cenario]
    print("\n=== Resumo ===")
    print("Custo estimado por recurso (USD/mês, preço de tabela):")
    for r in sorted(ic["dados"]["recursos"], key=lambda r: r["custo"] or 0, reverse=True):
        valor = f"{r['custo']:10.2f}" if r["custo"] is not None else "         -"
        print(f"  {valor}  {r['recurso']}")
    print(f"Custo estimado da referência: US$ {b['custo_referencia_usd']:.2f}/mês")
    for nivel, teto in b["tetos"].items():
        print(f"  teto {nivel:>3}%: US$ {teto:.2f}")
    if ic["dados"].get("recursos_nao_suportados"):
        print(f"Aviso: {ic['dados']['recursos_nao_suportados']} recurso(s) não suportado(s) pelo Infracost.")
    print(f"Infracost: {b['infracost_versao']}")
    print(f"Gravado em {config.BUDGETS_PATH}")
    print(f"JSONs brutos em {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
