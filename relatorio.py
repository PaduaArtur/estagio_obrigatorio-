"""Exporta o banco (CSV/JSON) e gera o relatório consolidado em Markdown.

Uso: python relatorio.py [--lote NOME] [--destino PASTA]
Sem --lote, considera todas as execuções do banco.
"""
from __future__ import annotations

import argparse
import sys

import config
from core import relatorio


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lote", help="lote_id a considerar (padrão: todas as execuções)")
    parser.add_argument("--destino", help="pasta de saída (padrão: resultados/<lote ou todas>)")
    args = parser.parse_args(argv)
    destino = args.destino or config.BASE_DIR / "resultados" / (args.lote or "todas")
    arquivos = relatorio.exportar(destino, lote_id=args.lote)
    for nome, caminho in arquivos.items():
        print(f"{nome}: {caminho}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
