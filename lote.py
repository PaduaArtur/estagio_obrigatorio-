"""Executa um lote de experimentos descrito em TOML e, ao final, exporta o relatório.

Uso:
    python lote.py experimentos/final.toml          # executa (ou retoma) o lote
    python lote.py experimentos/final.toml --so-relatorio
O relatório vai para resultados/<nome do lote>/.
"""
from __future__ import annotations

import argparse
import sys

import config
from core import lote, relatorio
from core.pipeline import BudgetsAusentesError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("arquivo", help="arquivo TOML do lote")
    parser.add_argument("--so-relatorio", action="store_true", help="não executa; só exporta o relatório")
    args = parser.parse_args(argv)

    cfg = lote.carregar(args.arquivo)
    codigo = 0
    if not args.so_relatorio:
        try:
            resumo = lote.executar(cfg)
        except BudgetsAusentesError as exc:
            print(exc)
            return 2
        print(f"Executadas: {len(resumo['executadas'])}; já concluídas antes: {resumo['puladas']}; "
              f"falhas da API: {resumo['falhas_api']}.")
        codigo = 1 if resumo["interrompido"] else 0
    destino = config.BASE_DIR / "resultados" / cfg["nome"]
    arquivos = relatorio.exportar(destino, lote_id=cfg["nome"])
    print(f"Relatório: {arquivos['relatorio']}")
    return codigo


if __name__ == "__main__":
    sys.exit(main())
