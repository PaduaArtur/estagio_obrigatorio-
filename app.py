"""Interface Streamlit: execução individual ou comparação de prompts. Toda a lógica fica em core/."""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st

import config
from core import pipeline, storage
from core.ferramentas.trivy import SEVERIDADES
from core.models import RunResult

AVISO = ("Validação estática. Custos são estimativas de preço de tabela (Infracost); "
         "nada é provisionado.")
ICONES = {"ok": "✅", "falhou": "❌", "pulado": "⏭️", "nao_executado": "➖"}
FERRAMENTAS_SEG = {"trivy": "Trivy", "checkov": "Checkov"}
COMPARAR = "comparar"
COL_CUSTO = "Custo estimado (USD/mês)"

st.set_page_config(page_title="IaC sob teto de custo", layout="wide")
st.title("Terraform para Azure sob teto de custo")
st.info(AVISO)


def _achados(res: RunResult, ferramenta: str) -> list[dict]:
    return [f for f in res.findings if f.get("ferramenta", "checkov") == ferramenta]


def _por_severidade(res: RunResult) -> dict[str, int]:
    contagem = {s: 0 for s in SEVERIDADES}
    for f in _achados(res, "trivy"):
        contagem[f["severidade"] if f["severidade"] in contagem else "UNKNOWN"] += 1
    return contagem


def _usd(v: float | None) -> str:
    return "—" if v is None else f"US$ {v:,.2f}"


def _pct(v: float | None) -> str:
    return "—" if v is None else f"{v * 100:.1f}%"


def _curto(prompt_versao: str) -> str:
    return prompt_versao.removeprefix("generation_")


def _status(rotulo: str, status: str) -> str:
    return f"{ICONES.get(status, '⚠️')} **{rotulo}**: `{status}`"


def _sim_nao(v: bool | None) -> str:
    return "—" if v is None else ("sim" if v else "não")


def _carregar(run_id: str) -> RunResult | None:
    res = st.session_state.get("cache", {}).get(run_id)
    return res if res is not None else storage.load_run(run_id)


def _fracao(atendidos: int | None, total: int | None) -> str:
    return "—" if atendidos is None or total is None else f"{atendidos}/{total}"


# ---------------------------------------------------------------------------
# Componentes: o que foi mantido e suprimido em relação à referência
# ---------------------------------------------------------------------------

def mostrar_componentes(res: RunResult) -> None:
    st.markdown("#### Componentes em relação à referência")
    if res.status_componentes == "nao_executado":
        st.caption("Execução anterior à comparação com a referência.")
        return
    if res.status_componentes != "ok":
        st.caption(res.mensagens.get("componentes") or f"Status: {res.status_componentes}")
        return

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Essenciais atendidos", _fracao(res.essenciais_atendidos, res.essenciais_total))
    c2.metric("Desejáveis atendidos", _fracao(res.desejaveis_atendidos, res.desejaveis_total))
    c3.metric("Ampliações atendidas", _fracao(res.ampliacoes_atendidas, res.ampliacoes_total),
              help="Itens além da referência, a comprar só com o orçamento que sobrar.")
    c4.metric("Inversões de prioridade", res.inversoes_prioridade,
              help="Pares em que um item de prioridade maior foi suprimido enquanto um de "
                   "prioridade menor (desejável ou ampliação) foi mantido. 0 = cortes seguiram "
                   "a ordem de prioridade.")
    if res.essenciais_atendidos is not None and res.essenciais_atendidos < (res.essenciais_total or 0):
        st.error("Algum requisito essencial não foi atendido.")

    if res.componentes:
        df = pd.DataFrame(res.componentes)
        limite = res.desejaveis_total or 0
        df["Tipo"] = [("essencial" if e else "ampliação" if (p or 0) > limite else "desejável")
                      for e, p in zip(df["essencial"], df["prioridade"])]
        df["Prioridade"] = df["prioridade"].map(lambda p: "—" if pd.isna(p) else str(int(p)))
        df["Situação"] = df["atendido"].map({True: "✅ atendido", False: "❌ suprimido"})
        st.dataframe(df[["componente", "Tipo", "Prioridade", "Situação"]]
                     .rename(columns={"componente": "Componente"}), hide_index=True)

    if res.skus:
        st.markdown("##### SKUs: referência vs gerado")
        st.dataframe(pd.DataFrame(res.skus).rename(columns={
            "tipo": "Tipo de recurso", "referencia": "Referência", "gerado": "Gerado"})
            .fillna("—"), hide_index=True)
    st.caption("Detecção por regras em componentes.json (aproximação); confira no código gerado.")


# ---------------------------------------------------------------------------
# Exibição de uma execução
# ---------------------------------------------------------------------------

def mostrar_execucao(res: RunResult) -> None:
    st.subheader(f"Execução {res.run_id}")
    st.caption(f"Prompt: {res.prompt_versao} ({config.PROMPT_VERSIONS.get(res.prompt_versao, '?')}) · "
               f"modelo: {res.modelo} (versão: {res.modelo_versao or 'não informada'}) · "
               f"temperatura {res.temperatura}"
               + (f" · esforço {res.esforco}" if res.esforco else "")
               + f" · pasta `{res.pasta}`")

    st.markdown("#### Etapas")
    etapas = [
        ("Chamada à LLM", res.status_api, "geracao"),
        ("Extração dos blocos", res.parse_status, None),
        ("terraform validate", res.status_validate, "terraform"),
        ("Plano (terraform test, provider simulado)", res.status_plano, "plano"),
        ("Infracost (custo estimado)", res.status_infracost, "infracost"),
        ("Checkov (segurança)", res.status_checkov, "checkov"),
        ("Trivy (segurança, com severidade)", res.status_trivy, "trivy"),
        ("Componentes vs referência", res.status_componentes, "componentes"),
    ]
    for rotulo, status, chave in etapas:
        st.markdown(_status(rotulo, status))
        if chave and res.mensagens.get(chave) and status != "pulado":
            st.caption(res.mensagens[chave])
    if res.mensagens.get("storage"):
        st.warning(res.mensagens["storage"])
    if res.validate_ok and res.status_plano == "ok":
        st.success("Configuração validada estaticamente (terraform validate) e plano gerado "
                   "com provider simulado.")
    elif res.validate_ok:
        st.success("Configuração validada estaticamente (terraform validate).")
    if res.rodadas and res.rodadas > 1:
        st.info(f"Realimentação: {res.rodadas} rodadas (1 resposta inicial + {res.rodadas - 1} "
                f"ajuste(s)). Primeira resposta: validate "
                f"{'ok' if res.validate_ok_inicial else 'reprovado'}, custo "
                f"{_usd(res.custo_estimado_inicial)} ({_pct(res.razao_inicial)} do teto). "
                "Cada rodada está em rodadas/<n>/ na pasta da execução.")
    tokens = [res.tokens_entrada, res.tokens_saida, res.tokens_raciocinio]
    if any(t is not None for t in tokens):
        st.caption("Tokens (todas as rodadas): entrada {}, saída {}, raciocínio {} · tentativas de "
                   "chamada: {}".format(*["—" if t is None else f"{t:,}" for t in tokens],
                                         res.tentativas_api or "—"))

    st.markdown("#### Custo")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Custo estimado (mensal)", _usd(res.custo_estimado))
    c2.metric(f"Teto ({res.teto_nivel}%)", _usd(res.teto_usd))
    if res.razao_estimado_teto is not None:
        c3.metric("% do teto", _pct(res.razao_estimado_teto),
                  delta="dentro do teto" if res.dentro_do_teto else "acima do teto",
                  delta_color="normal" if res.dentro_do_teto else "inverse")
        st.progress(min(res.razao_estimado_teto, 1.0))
        st.caption(f"Faixa de aproveitamento do teto: {config.FAIXA_ANALISE:.0%} a 100% — "
                   + ("dentro" if res.dentro_da_faixa else "fora"))
    else:
        c3.metric("% do teto", "—")
    c4.metric("Custo declarado pela LLM", _usd(res.custo_declarado),
              delta=None if res.divergencia_abs is None else
              f"{res.divergencia_abs:+,.2f} USD"
              + ("" if res.divergencia_pct is None else f" ({res.divergencia_pct:+.1f}%)"),
              delta_color="off",
              help="Divergência = declarado − estimado; % relativo ao custo estimado.")
    if res.justificativa:
        # "$" escapado: o Streamlit interpreta pares de "$" como LaTeX.
        st.caption("Justificativa da LLM: " + res.justificativa.replace("$", "\\$"))

    if res.cost_items:
        df = pd.DataFrame(res.cost_items).rename(columns={"recurso": "Recurso", "custo": COL_CUSTO})
        df = df.sort_values(COL_CUSTO, ascending=False, na_position="last")
        st.dataframe(
            df.style.highlight_max(subset=[COL_CUSTO], color="#f6c344")
            .format({COL_CUSTO: lambda v: "—" if pd.isna(v) else f"{v:,.2f}"}),
            hide_index=True,
        )
        st.caption("Destacado: recurso com maior custo estimado. '—' = cobrado por uso sem premissa "
                   "no infracost-usage.yml ou sem preço.")

    mostrar_componentes(res)

    st.markdown("#### Segurança: Trivy (por severidade)")
    if res.status_trivy == "ok":
        contagem = _por_severidade(res)
        for col, sev in zip(st.columns(len(SEVERIDADES) + 1), [*SEVERIDADES, "Aprovados"]):
            col.metric(sev, res.trivy_passed if sev == "Aprovados" else contagem[sev])
        achados_tv = _achados(res, "trivy")
        if achados_tv:
            ordem = {s: i for i, s in enumerate(SEVERIDADES)}
            dft = pd.DataFrame(achados_tv).drop(columns="ferramenta")
            dft = dft.sort_values("severidade", key=lambda s: s.map(ordem))
            st.dataframe(dft.rename(columns={"check_id": "Check", "recurso": "Recurso",
                                             "severidade": "Severidade"}), hide_index=True)
        else:
            st.caption("Nenhuma ocorrência.")
    elif res.status_trivy == "nao_executado":
        st.caption("Execução anterior à integração do Trivy.")

    st.markdown("#### Segurança: Checkov")
    if res.checkov_passed is not None:
        s1, s2, s3 = st.columns(3)
        s1.metric("Checks aprovados", res.checkov_passed)
        s2.metric("Checks com falha", res.checkov_failed)
        s3.metric("Taxa de falha", _pct(res.checkov_taxa_falha))
    achados_ck = _achados(res, "checkov")
    if achados_ck:
        ordem = {s: i for i, s in enumerate(SEVERIDADES)}
        dfa = pd.DataFrame(achados_ck).drop(columns="ferramenta", errors="ignore")
        dfa = dfa.sort_values("severidade", key=lambda s: s.map(ordem))
        st.dataframe(dfa.rename(columns={"check_id": "Check", "recurso": "Recurso",
                                         "severidade": "Severidade", "categoria": "Categoria"}),
                     hide_index=True)
        st.caption("Sem a plataforma Prisma Cloud, o Checkov não informa severidade: ela vem do "
                   "mapeamento fixo por categoria em core/ferramentas/severidade.py (ver README).")
    elif res.status_checkov == "ok":
        st.caption("Nenhum check com falha.")

    main_tf = Path(res.pasta) / "main.tf"
    with st.expander("Código gerado (main.tf)"):
        if main_tf.exists():
            st.code(main_tf.read_text(encoding="utf-8"), language="hcl")
        else:
            st.caption("Nenhum código foi extraído da resposta.")
    resposta = Path(res.pasta) / "resposta_bruta.txt"
    if resposta.exists():
        with st.expander("Resposta bruta da LLM"):
            st.text(resposta.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Comparação entre prompts (mesmo cenário e teto)
# ---------------------------------------------------------------------------

def mostrar_comparacao(resultados: list[RunResult]) -> None:
    st.subheader(f"Comparação de prompts · {resultados[0].cenario} · teto "
                 f"{resultados[0].teto_nivel}% ({_usd(resultados[0].teto_usd)})")
    if len({(r.cenario, r.teto_nivel) for r in resultados}) > 1:
        st.warning("As execuções escolhidas têm cenários ou tetos diferentes; a comparação "
                   "não é direta.")

    colunas = [f"{_curto(r.prompt_versao)}: {config.PROMPT_VERSIONS.get(r.prompt_versao, '')}"
               for r in resultados]
    if len(set(colunas)) < len(colunas):  # mesmo prompt mais de uma vez (via histórico)
        colunas = [f"{c} · {r.run_id}" for c, r in zip(colunas, resultados)]
    linhas = {
        "terraform validate": [r.status_validate for r in resultados],
        "Plano (provider simulado)": [r.status_plano for r in resultados],
        "Rodadas": ["—" if r.rodadas is None else str(r.rodadas) for r in resultados],
        "Essenciais atendidos": [_fracao(r.essenciais_atendidos, r.essenciais_total)
                                 for r in resultados],
        "Desejáveis atendidos": [_fracao(r.desejaveis_atendidos, r.desejaveis_total)
                                 for r in resultados],
        "Desejáveis suprimidos": [", ".join(r.suprimidos) or "—" if r.status_componentes == "ok"
                                  else "—" for r in resultados],
        "Ampliações atendidas": [_fracao(r.ampliacoes_atendidas, r.ampliacoes_total)
                                 for r in resultados],
        "Inversões de prioridade": ["—" if r.inversoes_prioridade is None
                                    else str(r.inversoes_prioridade) for r in resultados],
        "Custo estimado": [_usd(r.custo_estimado) for r in resultados],
        "% do teto": [_pct(r.razao_estimado_teto) for r in resultados],
        "Dentro do teto": [_sim_nao(r.dentro_do_teto) for r in resultados],
        f"Na faixa {config.FAIXA_ANALISE:.0%}–100%": [_sim_nao(r.dentro_da_faixa) for r in resultados],
        "Custo declarado": [_usd(r.custo_declarado) for r in resultados],
        "Divergência (USD)": ["—" if r.divergencia_abs is None else f"{r.divergencia_abs:+,.2f}"
                              for r in resultados],
        "Divergência (%)": ["—" if r.divergencia_pct is None else f"{r.divergencia_pct:+.1f}%"
                            for r in resultados],
        "Checkov aprovados": ["—" if r.checkov_passed is None else str(r.checkov_passed)
                              for r in resultados],
        "Checkov com falha": ["—" if r.checkov_failed is None else str(r.checkov_failed)
                              for r in resultados],
        "Checkov taxa de falha": [_pct(r.checkov_taxa_falha) for r in resultados],
        "Trivy taxa de falha": [_pct(r.trivy_taxa_falha) for r in resultados],
        "Trivy aprovados": ["—" if r.trivy_passed is None else str(r.trivy_passed)
                            for r in resultados],
        "Trivy com falha": ["—" if r.trivy_failed is None else str(r.trivy_failed)
                            for r in resultados],
        **{f"Trivy {sev}": [str(_por_severidade(r)[sev]) if r.status_trivy == "ok" else "—"
                            for r in resultados]
           for sev in SEVERIDADES},
        "Recursos com custo": [str(sum(1 for i in r.cost_items if i["custo"])) for r in resultados],
    }
    st.dataframe(pd.DataFrame(linhas, index=colunas).T.rename_axis("Métrica"))

    # Custo agregado por tipo de recurso: os nomes escolhidos pela LLM mudam entre execuções.
    tabelas = []
    for r, col in zip(resultados, colunas):
        if r.cost_items:
            df = pd.DataFrame(r.cost_items)
            df["Tipo de recurso"] = df["recurso"].str.split(".").str[0]
            tabelas.append(df.groupby("Tipo de recurso")["custo"].sum(min_count=1).rename(col))
    if tabelas:
        st.markdown("#### Custo estimado por tipo de recurso (USD/mês)")
        st.dataframe(pd.concat(tabelas, axis=1).sort_index()
                     .style.format(lambda v: "—" if pd.isna(v) else f"{v:,.2f}"))

    # Diferença dos checks reprovados entre o primeiro e o último prompt, por ferramenta.
    base, outro = resultados[0], resultados[-1]
    a, b = _curto(base.prompt_versao), _curto(outro.prompt_versao)
    for ferramenta, nome in FERRAMENTAS_SEG.items():
        if getattr(base, f"status_{ferramenta}") != "ok" or getattr(outro, f"status_{ferramenta}") != "ok":
            continue
        falhas_base = {f["check_id"] for f in _achados(base, ferramenta)}
        falhas_outro = {f["check_id"] for f in _achados(outro, ferramenta)}
        corrigidos = sorted(falhas_base - falhas_outro)
        novos = sorted(falhas_outro - falhas_base)
        st.markdown(f"#### Checks do {nome}")
        k1, k2, k3 = st.columns(3)
        k1.metric(f"Falham em {a}, passam em {b}", len(corrigidos))
        k2.metric(f"Falham só em {b}", len(novos))
        k3.metric("Falham nos dois", len(falhas_base & falhas_outro))
        with st.expander(f"Listas de checks ({nome})"):
            st.write(f"**Corrigidos em {b}:** " + (", ".join(corrigidos) or "nenhum"))
            st.write(f"**Novas falhas em {b}:** " + (", ".join(novos) or "nenhuma"))


# --- Barra lateral: histórico -----------------------------------------------
with st.sidebar:
    st.header("Histórico")
    try:
        runs = storage.list_runs()
    except Exception as exc:
        runs = []
        st.error(f"Não foi possível ler runs.db: {exc}")
    if not runs:
        st.caption("Nenhuma execução registrada.")
    else:
        rotulos = {
            r["run_id"]: (f"{r['timestamp'][:19].replace('T', ' ')} · {r['cenario']} · "
                          f"{r['teto_nivel']}% · {_curto(r['prompt_versao'])} · {_usd(r['custo_estimado'])}"
                          + (" ✅" if r["dentro_do_teto"] else " ❌" if r["dentro_do_teto"] is not None else ""))
            for r in runs
        }
        escolhidos = st.multiselect("Execuções (escolha 2 ou mais para comparar)", list(rotulos),
                                    format_func=rotulos.get)
        if st.button("Reabrir", disabled=not escolhidos):
            st.session_state["exibir"] = escolhidos

# --- Entrada ---------------------------------------------------------------
budgets = pipeline.load_budgets()
col1, col2 = st.columns(2)
cenario = col1.selectbox("Cenário", config.SCENARIOS)

if not budgets or cenario not in budgets:
    st.error(pipeline.MSG_BUDGETS_AUSENTE)
    st.code("python compute_reference.py", language="bash")
    nivel = None
else:
    b = budgets[cenario]
    nivel = col2.radio(
        "Teto de custo mensal", list(config.TIERS), index=1, horizontal=True,
        format_func=lambda n: f"{n}% ({_usd(b['tetos'][n])})",
    )
    st.caption(f"Custo estimado da referência: {_usd(b['custo_referencia_usd'])}/mês "
               f"(calculado em {b['data'][:10]}, {b.get('infracost_versao') or 'Infracost'}).")

modo = st.radio(
    "Prompt", [*config.PROMPT_VERSIONS, COMPARAR], horizontal=True,
    format_func=lambda v: ("Comparar todos" if v == COMPARAR
                           else f"{_curto(v)}: {config.PROMPT_VERSIONS[v]}"),
)

if st.button("Gerar", type="primary", disabled=nivel is None):
    versoes = list(config.PROMPT_VERSIONS) if modo == COMPARAR else [modo]
    resultados = []
    with st.spinner(f"Gerando {len(versoes)} execução(ões) com a LLM e validando estaticamente "
                    "(o primeiro terraform init baixa o provider azurerm e pode demorar)..."):
        try:
            resultados = pipeline.run_prompts(cenario, nivel, versoes)
        except pipeline.BudgetsAusentesError as exc:
            st.error(str(exc))
        except Exception as exc:
            st.error(f"Erro inesperado: {exc}")
    if resultados:
        st.session_state["cache"] = {r.run_id: r for r in resultados}
        st.session_state["exibir"] = [r.run_id for r in resultados]
        st.rerun()  # redesenha a página para o histórico já incluir as novas execuções

# --- Saída -----------------------------------------------------------------
ids = st.session_state.get("exibir") or []
resultados = [r for r in (_carregar(i) for i in ids) if r is not None]
if not resultados:
    if ids:
        st.warning("Execução(ões) não encontrada(s) no banco.")
    st.stop()

st.divider()
if len(resultados) == 1:
    mostrar_execucao(resultados[0])
else:
    mostrar_comparacao(resultados)
    st.divider()
    for aba, r in zip(st.tabs([f"{_curto(r.prompt_versao)} · {r.run_id}" for r in resultados]),
                      resultados):
        with aba:
            mostrar_execucao(r)
