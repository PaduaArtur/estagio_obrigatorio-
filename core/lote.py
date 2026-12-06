"""Execução em lote: cenários × tetos × prompts × repetições, com retomada.

O lote é descrito por um arquivo TOML (ver experimentos/final.toml). Cada
execução recebe lote_id = nome do lote e o número da repetição. Ao rodar de
novo o mesmo arquivo, as combinações que já têm execução com resposta da API
(status_api = "ok") no banco são puladas; as que falharam na API são refeitas.
"""
from __future__ import annotations

import time
import tomllib
from pathlib import Path
from typing import Callable

import config
from core import generator, pipeline, storage

CHAVES_OBRIGATORIAS = ("nome", "cenarios", "tetos", "prompts", "repeticoes")
# Falhas da API que não se resolvem repetindo: interrompem o lote na hora.
FALHAS_FATAIS = {generator.API_CHAVE_AUSENTE, generator.API_SDK_AUSENTE, generator.API_AUTENTICACAO,
                 generator.API_SEM_CREDITO}

_dormir = time.sleep


def carregar(caminho: str | Path) -> dict:
    with open(caminho, "rb") as f:
        cfg = tomllib.load(f)
    faltando = [c for c in CHAVES_OBRIGATORIAS if c not in cfg]
    if faltando:
        raise ValueError(f"{caminho}: faltam as chaves {', '.join(faltando)}")
    for chave, validos in (("cenarios", config.SCENARIOS), ("tetos", config.TIERS),
                           ("prompts", config.PROMPT_VERSIONS)):
        invalidos = [v for v in cfg[chave] if v not in validos]
        if invalidos:
            raise ValueError(f"{caminho}: valores inválidos em {chave}: {', '.join(invalidos)}")
    if int(cfg["repeticoes"]) < 1:
        raise ValueError(f"{caminho}: repeticoes deve ser >= 1")
    cfg.setdefault("pausa_s", 0)
    cfg.setdefault("max_falhas_api_seguidas", 3)
    # Teto de gasto com a API (USD), conferido antes de cada execução com folga para
    # uma execução inteira (até 3 rodadas no v3). None = sem limite.
    cfg.setdefault("limite_custo_api_usd", None)
    cfg.setdefault("folga_custo_api_usd", 0.30)
    return cfg


def combinacoes(cfg: dict) -> list[tuple[str, str, str, int]]:
    """(cenário, teto, prompt, repetição), com a repetição no laço externo."""
    return [(c, t, p, rep)
            for rep in range(1, int(cfg["repeticoes"]) + 1)
            for c in cfg["cenarios"] for t in cfg["tetos"] for p in cfg["prompts"]]


def custo_api_do_lote(lote_id: str, db_path: str | Path | None = None) -> float:
    """Custo da API do lote, calculado com os tokens medidos (saída inclui raciocínio)."""
    linhas = storage.consultar(
        "SELECT modelo, COALESCE(SUM(tokens_entrada), 0) AS e, "
        "COALESCE(SUM(tokens_saida), 0) + COALESCE(SUM(tokens_raciocinio), 0) AS s "
        "FROM runs WHERE lote_id = ? GROUP BY modelo", (lote_id,), db_path)
    total = 0.0
    for linha in linhas:
        preco = config.preco_modelo(linha["modelo"])
        total += (linha["e"] * preco["entrada"] + linha["s"] * preco["saida"]) / 1e6
    return total


def concluidas(lote_id: str, db_path: str | Path | None = None) -> set[tuple[str, str, str, int]]:
    return {(r["cenario"], r["teto_nivel"], r["prompt_versao"], r["repeticao"])
            for r in storage.execucoes_do_lote(lote_id, db_path)
            if r["status_api"] == generator.API_OK}


def executar(cfg: dict, *, runs_dir: str | Path | None = None, db_path: str | Path | None = None,
             budgets_path: str | Path | None = None,
             avisar: Callable[[str], None] = print) -> dict:
    """Roda as combinações pendentes. Devolve {"executadas", "puladas", "falhas_api", "interrompido"}."""
    todas = combinacoes(cfg)
    feitas = concluidas(cfg["nome"], db_path)
    pendentes = [c for c in todas if c not in feitas]
    avisar(f"Lote '{cfg['nome']}': {len(todas)} combinações, {len(todas) - len(pendentes)} já "
           f"concluídas, {len(pendentes)} a executar.")
    resumo = {"executadas": [], "puladas": len(todas) - len(pendentes), "falhas_api": 0,
              "interrompido": None}
    seguidas = 0
    for i, (cenario, teto, prompt, rep) in enumerate(pendentes, 1):
        limite = cfg["limite_custo_api_usd"]
        if limite is not None:
            gasto = custo_api_do_lote(cfg["nome"], db_path)
            if gasto + float(cfg["folga_custo_api_usd"]) > float(limite):
                resumo["interrompido"] = (f"gasto estimado com a API (US$ {gasto:.2f}) + folga chegaria "
                                          f"ao limite de US$ {float(limite):.2f}")
                break
        inicio = time.monotonic()
        r = pipeline.run_once(cenario, teto, prompt_versao=prompt, runs_dir=runs_dir, db_path=db_path,
                              budgets_path=budgets_path, lote_id=cfg["nome"], repeticao=rep)
        resumo["executadas"].append(r.run_id)
        custo = f"US$ {r.custo_estimado:.2f}" if r.custo_estimado is not None else "sem custo"
        razao = f" ({r.razao_estimado_teto:.0%} do teto)" if r.razao_estimado_teto is not None else ""
        avisar(f"[{i}/{len(pendentes)}] {cenario} teto {teto}% {prompt} rep {rep}: api={r.status_api} "
               f"validate={r.status_validate} plano={r.status_plano} {custo}{razao} "
               f"rodadas={r.rodadas} ({time.monotonic() - inicio:.0f} s)")
        if r.status_api == generator.API_OK:
            seguidas = 0
        else:
            resumo["falhas_api"] += 1
            seguidas += 1
            avisar(f"    falha da API: {r.mensagens.get('geracao', '')[:300]}")
            if r.status_api in FALHAS_FATAIS:
                resumo["interrompido"] = f"falha que não se resolve repetindo ({r.status_api})"
                break
            if seguidas >= int(cfg["max_falhas_api_seguidas"]):
                resumo["interrompido"] = f"{seguidas} falhas seguidas da API"
                break
        if i < len(pendentes) and cfg["pausa_s"]:
            _dormir(float(cfg["pausa_s"]))
    if cfg["limite_custo_api_usd"] is not None:
        resumo["custo_api_usd"] = custo_api_do_lote(cfg["nome"], db_path)
        avisar(f"Gasto estimado com a API neste lote: US$ {resumo['custo_api_usd']:.2f}")
    if resumo["interrompido"]:
        avisar(f"Lote interrompido: {resumo['interrompido']}. Rode de novo para retomar.")
    return resumo
