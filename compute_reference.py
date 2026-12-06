"""Calcula o custo estimado da configuração de referência e grava budgets.json.

Uso: python compute_reference.py [--cenario web_2tier]
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone

import config
from core import componentes, runner
from core.ferramentas import checkov, infracost, terraform, trivy


def _remover_teste_do_plano(ref) -> None:
    """O arquivo de teste é gerado a cada execução; não fica na pasta versionada."""
    arquivo = ref / terraform.ARQUIVO_TESTE_PLANO
    arquivo.unlink(missing_ok=True)
    try:
        arquivo.parent.rmdir()
    except OSError:
        pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cenario", default=config.SCENARIOS[0], choices=config.SCENARIOS)
    args = parser.parse_args(argv)

    ref = config.SCENARIOS_DIR / args.cenario / "reference"
    out = ref / "outputs"
    print(f"Referência: {ref}")

    print("[1/6] terraform init -backend=false + validate ...")
    tf = terraform.validate(ref, out)
    if tf["status"] != runner.OK:
        print(f"  ERRO ({tf['status']}): {tf['erro']}")
        return 1
    print("  ok: validado estaticamente")

    print("[2/6] plano com provider simulado (terraform test) ...")
    pl = terraform.plano_simulado(ref, out)
    _remover_teste_do_plano(ref)
    if pl["status"] != runner.OK:
        terraform.limpar(ref)
        print(f"  ERRO ({pl['status']}): {pl['erro']}")
        return 1
    print("  ok: plano gerado sem erros")

    print("[3/6] componentes do cenário (a referência deve atender a todos) ...")
    cp = componentes.avaliar(ref, args.cenario, referencia=ref)
    if cp["status"] == runner.PULADO:
        print(f"  {cp['erro']}")
    elif cp["status"] != runner.OK:
        print(f"  ERRO ({cp['status']}): {cp['erro']}")
        return 1
    else:
        # A referência atende a essenciais e desejáveis; ampliações ficam de fora de propósito
        # (são o que o teto de 120% permite comprar além dela).
        faltando = [c["componente"] for c in cp["dados"]["componentes"]
                    if not c["atendido"] and c.get("grupo") != "ampliacao"]
        print(f"  essenciais {cp['dados']['essenciais_atendidos']}/{cp['dados']['essenciais_total']}, "
              f"desejáveis {cp['dados']['desejaveis_atendidos']}/{cp['dados']['desejaveis_total']}")
        if faltando:
            print(f"  ERRO: a referência não atende a {', '.join(faltando)}. Corrija o main.tf "
                  "de referência ou as regras em componentes.json antes de calcular os tetos.")
            return 1

    print("[4/6] infracost breakdown ...")
    ic = infracost.estimate(ref, out)
    if ic["status"] != runner.OK or ic["dados"].get("custo_mensal_total_usd") is None:
        print(f"  ERRO ({ic['status']}): {ic['erro']}")
        print("  Dica: rode `infracost auth login` antes.")
        return 1
    custo = ic["dados"]["custo_mensal_total_usd"]

    print("[5/6] checkov (informativo) ...")
    ck = checkov.scan(ref, out)
    if ck["status"] == runner.OK:
        print(f"  passed={ck['dados']['passed']} failed={ck['dados']['failed']}")
    else:
        print(f"  aviso ({ck['status']}): {ck['erro']}")

    print("[6/6] trivy (informativo) ...")
    tv = trivy.scan(ref, out)
    if tv["status"] == runner.OK:
        sev = ", ".join(f"{s}={n}" for s, n in tv["dados"]["por_severidade"].items() if n)
        print(f"  passed={tv['dados']['passed']} failed={tv['dados']['failed']}"
              + (f" ({sev})" if sev else ""))
    else:
        print(f"  aviso ({tv['status']}): {tv['erro']}")

    terraform.limpar(ref)  # cópia do provider (~230 MB) não fica na pasta versionada

    budgets = {}
    if config.BUDGETS_PATH.exists():
        budgets = json.loads(config.BUDGETS_PATH.read_text(encoding="utf-8"))
    budgets[args.cenario] = {
        "custo_referencia_usd": round(custo, 2),
        "tetos": {nivel: round(custo * fator, 2) for nivel, fator in config.TIERS.items()},
        "data": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "infracost_versao": runner.tool_version(config.INFRACOST_BIN),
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
