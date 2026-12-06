"""Relatório consolidado: exporta o banco em CSV/JSON e agrega as métricas.

Tudo é lido do SQLite (runs.db); nada é estimado aqui além das agregações
(médias, desvios, proporções) e da conversão de tokens medidos em custo da API.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

import config
from core import storage

GRUPO = ["cenario", "teto_nivel", "prompt_versao"]
ORDEM_TETO = {nivel: i for i, nivel in enumerate(config.TIERS)}


def _filtro(lote_id: str | None) -> tuple[str, tuple]:
    return ("WHERE r.lote_id = ?", (lote_id,)) if lote_id else ("", ())


def carregar(lote_id: str | None = None, db_path: str | Path | None = None) -> dict[str, pd.DataFrame]:
    where, params = _filtro(lote_id)
    execucoes = pd.DataFrame(storage.consultar(f"SELECT * FROM runs r {where} ORDER BY timestamp, run_id",
                                               params, db_path))
    def _filha(tabela, colunas):
        return pd.DataFrame(storage.consultar(
            f"SELECT r.run_id, r.cenario, r.teto_nivel, r.prompt_versao, r.repeticao, {colunas} "
            f"FROM {tabela} t JOIN runs r ON r.run_id = t.run_id {where} ORDER BY r.timestamp, t.id",
            params, db_path))
    return {
        "execucoes": execucoes,
        "achados": _filha("findings", "t.ferramenta, t.check_id, t.recurso, t.severidade, t.categoria"),
        "custos": _filha("cost_items", "t.recurso, t.custo"),
        "componentes": _filha("componentes", "t.componente, t.essencial, t.prioridade, t.atendido"),
    }


def _custo_api(df: pd.DataFrame) -> pd.Series:
    entrada = df["modelo"].map(lambda m: config.preco_modelo(m)["entrada"])
    saida_preco = df["modelo"].map(lambda m: config.preco_modelo(m)["saida"])
    saida = df["tokens_saida"].fillna(0) + df["tokens_raciocinio"].fillna(0)
    return (df["tokens_entrada"].fillna(0) * entrada + saida * saida_preco) / 1e6


def _ordenar(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    return (df.assign(_o=df["teto_nivel"].map(ORDEM_TETO))
              .sort_values(["cenario", "prompt_versao", "_o"]).drop(columns="_o"))


def agregar(execucoes: pd.DataFrame) -> pd.DataFrame:
    """Uma linha por cenário × teto × prompt."""
    if execucoes.empty:
        return pd.DataFrame()
    df = execucoes.copy()
    # Colunas só com None (por exemplo, lote em que toda chamada à API falhou) chegam como object.
    numericas = ["custo_estimado", "razao_estimado_teto", "razao_inicial", "divergencia_pct",
                 "essenciais_atendidos", "essenciais_total", "desejaveis_atendidos", "ampliacoes_atendidas",
                 "inversoes_prioridade", "checkov_taxa_falha", "trivy_taxa_falha", "rodadas",
                 "tokens_entrada", "tokens_saida", "tokens_raciocinio", "validate_ok", "validate_ok_inicial",
                 "dentro_do_teto", "dentro_da_faixa", "custo_incompleto"]
    for col in numericas:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    api_ok = df["status_api"] == "ok"
    df["_api_ok"] = api_ok
    for col in ("validate_ok", "validate_ok_inicial", "dentro_do_teto", "dentro_da_faixa"):
        df[col] = df[col].astype("float")
    df["_plano_ok"] = (df["status_plano"] == "ok").astype(float)
    df["_essenciais_ok"] = (df["essenciais_atendidos"] == df["essenciais_total"]).astype(float)
    df.loc[df["essenciais_total"].isna(), "_essenciais_ok"] = float("nan")
    df["_div_abs_pct"] = df["divergencia_pct"].abs()
    df["_custo_api"] = _custo_api(df)
    so_ok = df[api_ok]

    g = df.groupby(GRUPO)
    go = so_ok.groupby(GRUPO)
    tabela = pd.DataFrame({
        "execucoes": g.size(),
        "respostas_api": g["_api_ok"].sum(),
    })
    tabela = tabela.join(pd.DataFrame({
        "validate_ok_inicial": go["validate_ok_inicial"].mean(),
        "validate_ok": go["validate_ok"].mean(),
        "plano_ok": go["_plano_ok"].mean(),
        "custo_medio": go["custo_estimado"].mean(),
        "custo_dp": go["custo_estimado"].std(),
        "custo_min": go["custo_estimado"].min(),
        "custo_max": go["custo_estimado"].max(),
        "razao_media": go["razao_estimado_teto"].mean(),
        "razao_min": go["razao_estimado_teto"].min(),
        "razao_max": go["razao_estimado_teto"].max(),
        "razao_inicial_media": go["razao_inicial"].mean(),
        "dentro_do_teto": go["dentro_do_teto"].mean(),
        "dentro_da_faixa": go["dentro_da_faixa"].mean(),
        "custo_incompleto": go["custo_incompleto"].mean(),
        "divergencia_abs_pct_media": go["_div_abs_pct"].mean(),
        "essenciais_todos": go["_essenciais_ok"].mean(),
        "desejaveis_media": go["desejaveis_atendidos"].mean(),
        "ampliacoes_media": go["ampliacoes_atendidas"].mean(),
        "inversoes_media": go["inversoes_prioridade"].mean(),
        "checkov_taxa_falha": go["checkov_taxa_falha"].mean(),
        "trivy_taxa_falha": go["trivy_taxa_falha"].mean(),
        "rodadas_media": go["rodadas"].mean(),
        "tokens_entrada": g["tokens_entrada"].sum(min_count=1),
        "tokens_saida": g["tokens_saida"].sum(min_count=1),
        "tokens_raciocinio": g["tokens_raciocinio"].sum(min_count=1),
        "custo_api_usd": g["_custo_api"].sum(),
    }))
    return _ordenar(tabela.reset_index())


def severidades(achados: pd.DataFrame, execucoes: pd.DataFrame) -> pd.DataFrame:
    """Média de achados por execução, por ferramenta e severidade, em cada grupo."""
    if achados.empty:
        return pd.DataFrame()
    validas = execucoes[execucoes["status_checkov"] == "ok"].groupby(GRUPO).size().rename("n")
    cont = (achados.groupby([*GRUPO, "ferramenta", "severidade"]).size().rename("achados")
            .reset_index().join(validas, on=GRUPO))
    cont["media_por_execucao"] = cont["achados"] / cont["n"]
    return _ordenar(cont)


def atendimento_componentes(componentes: pd.DataFrame) -> pd.DataFrame:
    """Proporção de execuções em que cada componente foi atendido, por teto e prompt."""
    if componentes.empty:
        return pd.DataFrame()
    t = (componentes.groupby([*GRUPO, "componente", "prioridade"], dropna=False)["atendido"].mean()
         .rename("proporcao_atendido").reset_index())
    return _ordenar(t)


def _fmt(v, tipo="num"):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "–"
    if tipo == "pct":
        return f"{v:.0%}"
    if tipo == "usd":
        return f"{v:.2f}"
    if tipo == "int":
        return f"{int(v)}"
    return f"{v:.2f}"


def _tabela_md(df: pd.DataFrame, colunas: list[tuple[str, str, str]]) -> str:
    linhas = ["| " + " | ".join(t for _, t, _ in colunas) + " |",
              "|" + "|".join("---" for _ in colunas) + "|"]
    for _, row in df.iterrows():
        linhas.append("| " + " | ".join(
            str(row[c]) if tipo == "txt" else _fmt(row[c], tipo) for c, _, tipo in colunas) + " |")
    return "\n".join(linhas)


def markdown(agg: pd.DataFrame, sev: pd.DataFrame, comp: pd.DataFrame, execucoes: pd.DataFrame,
             lote_id: str | None) -> str:
    rot = ("cenario", "Cenário", "txt"), ("teto_nivel", "Teto (%)", "txt"), ("prompt_versao", "Prompt", "txt")
    titulo = f"# Relatório consolidado{f' — lote {lote_id}' if lote_id else ''}"
    if execucoes.empty or agg.empty:
        return f"{titulo}\n\nSem execuções.\n"
    partes = [titulo,
              f"Gerado em {datetime.now(timezone.utc).isoformat(timespec='seconds')} a partir de "
              f"{len(execucoes)} execuções registradas no SQLite. Métricas de custo e de segurança "
              "consideram só as execuções em que a API respondeu.",
              f"Modelo(s): {', '.join(sorted(set(execucoes['modelo_versao'].dropna()))) or '–'}; "
              f"temperatura {', '.join(str(t) for t in sorted(set(execucoes['temperatura'])))}; "
              f"esforço {', '.join(sorted(set(execucoes['esforco'].dropna()))) or '–'}."]
    partes += ["## Validade sintática e plano",
               _tabela_md(agg, [*rot, ("execucoes", "Execuções", "int"), ("respostas_api", "Respostas", "int"),
                                ("validate_ok_inicial", "Validate 1ª resp.", "pct"),
                                ("validate_ok", "Validate final", "pct"), ("plano_ok", "Plano ok", "pct"),
                                ("rodadas_media", "Rodadas (média)", "num")]),
               "## Custo estimado (Infracost) em relação ao teto",
               _tabela_md(agg, [*rot, ("custo_medio", "Custo médio (US$)", "usd"),
                                ("custo_dp", "Desvio (US$)", "usd"),
                                ("custo_min", "Mín.", "usd"), ("custo_max", "Máx.", "usd"),
                                ("razao_inicial_media", "Uso do teto 1ª resp.", "pct"),
                                ("razao_media", "Uso do teto final", "pct"),
                                ("dentro_do_teto", "≤ teto", "pct"),
                                ("dentro_da_faixa", f"{config.FAIXA_ANALISE:.0%}–100% do teto", "pct"),
                                ("divergencia_abs_pct_media", "|Declarado−estimado| (%)", "num"),
                                ("custo_incompleto", "Custo incompleto", "pct")]),
               "Custo incompleto: a configuração usa recurso que o Infracost não estima (ex.: Azure "
               "Front Door); o valor medido é um piso, e a execução só conta em \"≤ teto\" e na faixa "
               "se já estiver acima do teto (fora).",
               "## Aderência ao cenário (comparação com a referência)",
               _tabela_md(agg, [*rot, ("essenciais_todos", "Todos essenciais", "pct"),
                                ("desejaveis_media", "Desejáveis (média)", "num"),
                                ("ampliacoes_media", "Ampliações (média)", "num"),
                                ("inversoes_media", "Inversões (média)", "num")]),
               "## Segurança",
               _tabela_md(agg, [*rot, ("checkov_taxa_falha", "Checkov: taxa de falha", "pct"),
                                ("trivy_taxa_falha", "Trivy: taxa de falha", "pct")])]
    if not sev.empty:
        piv = sev.pivot_table(index=GRUPO, columns=["ferramenta", "severidade"],
                              values="media_por_execucao", fill_value=0)
        cols = [c for c in piv.columns]
        piv.columns = [f"{f}:{s}" for f, s in cols]
        piv = _ordenar(piv.reset_index())
        partes += ["Achados por execução (média), por ferramenta e severidade. Severidade do Checkov "
                   "pelo mapeamento fixo de core/ferramentas/severidade.py.",
                   _tabela_md(piv, [*rot, *[(c, c, "num") for c in piv.columns if ":" in c]])]
    if not comp.empty:
        # Essenciais não têm prioridade (NaN); viram 0 para não sumirem do pivot. Sem
        # dropna=False, que cruzaria todo componente com toda prioridade.
        base = comp.assign(prioridade=comp["prioridade"].fillna(0))
        piv = base.pivot_table(index=["componente", "prioridade"], columns=["prompt_versao", "teto_nivel"],
                               values="proporcao_atendido", aggfunc="mean")
        piv = piv.reindex(columns=sorted(piv.columns, key=lambda c: (c[0], ORDEM_TETO.get(c[1], 9))))
        piv.columns = [f"{p.removeprefix('generation_')}/{t}%" for p, t in piv.columns]
        piv = piv.reset_index().sort_values(["prioridade", "componente"])
        piv["prioridade"] = piv["prioridade"].map(lambda p: "essencial" if p == 0 else str(int(p)))
        partes += ["## Componentes atendidos (proporção das execuções)",
                   "Prioridade: essencial; 1–6 = desejáveis; 7–9 = ampliações.",
                   _tabela_md(piv, [("componente", "Componente", "txt"), ("prioridade", "Prior.", "txt"),
                                    *[(c, c, "pct") for c in piv.columns if "%" in c]])]
    partes += ["## Consumo da API",
               _tabela_md(agg, [*rot, ("tokens_entrada", "Tokens entrada", "int"),
                                ("tokens_saida", "Tokens saída", "int"),
                                ("tokens_raciocinio", "Tokens raciocínio", "int"),
                                ("custo_api_usd", "Custo API (US$)", "usd")]),
               f"Custo da API calculado com os tokens medidos e o preço por modelo de "
               f"config.PRECO_USD_POR_MILHAO ({config.PRECO_USD_POR_MILHAO}). "
               f"Total: US$ {agg['custo_api_usd'].sum():.2f}."]
    return "\n\n".join(partes) + "\n"


def exportar(destino: str | Path, lote_id: str | None = None,
             db_path: str | Path | None = None) -> dict[str, Path]:
    destino = Path(destino)
    destino.mkdir(parents=True, exist_ok=True)
    dados = carregar(lote_id, db_path)
    agg = agregar(dados["execucoes"])
    sev = severidades(dados["achados"], dados["execucoes"]) if not dados["execucoes"].empty else pd.DataFrame()
    comp = atendimento_componentes(dados["componentes"])
    arquivos = {}
    for nome, df in {**dados, "agregado": agg, "severidades": sev, "componentes_por_grupo": comp}.items():
        caminho = destino / f"{nome}.csv"
        df.to_csv(caminho, index=False, encoding="utf-8")
        arquivos[nome] = caminho
    caminho = destino / "agregado.json"
    caminho.write_text(agg.to_json(orient="records", force_ascii=False, indent=2), encoding="utf-8")
    arquivos["agregado_json"] = caminho
    caminho = destino / "relatorio.md"
    caminho.write_text(markdown(agg, sev, comp, dados["execucoes"], lote_id), encoding="utf-8")
    arquivos["relatorio"] = caminho
    conf = conferir(dados["execucoes"]) if not dados["execucoes"].empty else pd.DataFrame()
    caminho = destino / "conferencia.csv"
    conf.to_csv(caminho, index=False, encoding="utf-8")
    arquivos["conferencia"] = caminho
    if not conf.empty:
        divergentes = conf[~conf["confere"]]
        with open(arquivos["relatorio"], "a", encoding="utf-8") as f:
            f.write(f"\n## Conferência banco × arquivos brutos\n\n{len(conf)} valores comparados "
                    f"(custo estimado, custo declarado, validate, aprovados/reprovados do Checkov e do "
                    f"Trivy); {len(divergentes)} divergente(s). Detalhes em conferencia.csv.\n")
    caminho = destino / "metadados.json"
    caminho.write_text(json.dumps({"lote_id": lote_id, "db": str(Path(db_path or config.DB_PATH)),
                                   "gerado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                   "execucoes": len(dados["execucoes"])}, ensure_ascii=False, indent=2),
                       encoding="utf-8")
    arquivos["metadados"] = caminho
    return arquivos


# ---------------------------------------------------------------------------
# Conferência: valores do banco x JSONs brutos das ferramentas
# ---------------------------------------------------------------------------

def _ler_json(caminho: Path):
    try:
        return json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _bruto(pasta: Path) -> dict:
    """Valores lidos direto dos arquivos brutos, com o mínimo de interpretação."""
    v: dict = {}
    ic = _ler_json(pasta / "infracost.json")
    if isinstance(ic, dict) and ic.get("totalMonthlyCost") is not None:
        v["custo_estimado"] = float(ic["totalMonthlyCost"])
    ck = _ler_json(pasta / "checkov.json")
    if ck is not None:
        blocos = ck if isinstance(ck, list) else [ck]
        v["checkov_passed"] = sum(int((b.get("summary") or {}).get("passed") or 0) for b in blocos)
        v["checkov_failed"] = sum(int((b.get("summary") or {}).get("failed") or 0) for b in blocos)
    tv = _ler_json(pasta / "trivy.json")
    if isinstance(tv, dict):
        res = tv.get("Results") or []
        v["trivy_passed"] = sum(int((r.get("MisconfSummary") or {}).get("Successes") or 0) for r in res)
        v["trivy_failed"] = sum(int((r.get("MisconfSummary") or {}).get("Failures") or 0) for r in res)
    tf = _ler_json(pasta / "terraform_validate.json")
    if isinstance(tf, dict):
        v["validate_ok"] = bool(tf.get("valid"))
    ger = _ler_json(pasta / "geracao.json")
    if isinstance(ger, dict):
        v["custo_declarado"] = ger.get("custo_mensal_declarado_usd", ger.get("custo_declarado"))
    return v


def conferir(execucoes: pd.DataFrame) -> pd.DataFrame:
    """Uma linha por (execução, campo) comparando o banco com o arquivo bruto."""
    linhas = []
    for _, r in execucoes.iterrows():
        pasta = Path(r["pasta"])
        if not pasta.exists():
            linhas.append({"run_id": r["run_id"], "campo": "pasta", "banco": str(pasta), "bruto": None,
                           "confere": False})
            continue
        for campo, bruto in _bruto(pasta).items():
            banco = r.get(campo)
            if isinstance(banco, float) and pd.isna(banco):
                banco = None
            if campo == "validate_ok" and banco is not None:
                banco = bool(banco)
            if isinstance(bruto, float) and banco is not None:
                confere = abs(float(banco) - bruto) < 0.005
            else:
                confere = banco == bruto
            linhas.append({"run_id": r["run_id"], "campo": campo, "banco": banco, "bruto": bruto,
                           "confere": confere})
    return pd.DataFrame(linhas, columns=["run_id", "campo", "banco", "bruto", "confere"])
