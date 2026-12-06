"""Figuras do relatório: diagramas (arquitetura, fluxo) e gráficos a partir de resultados/<lote>/.

Uso: python figuras.py [--lote final]
Saída: resultados/<lote>/figuras/*.png (os diagramas vão para resultados/diagramas/).
Os gráficos leem só os CSVs exportados por relatorio.py: nenhum número é digitado aqui.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

import config  # noqa: E402

# Paleta categórica de referência (slots 1-3 validados para todos os pares) e tintas de texto.
SERIES = {"generation_v1": "#257de0", "generation_v2": "#f47230", "generation_v3": "#00b894"}
TEXTO, TEXTO_2, GRADE, SUPERFICIE = "#191919", "#666666", "#e5e5e5", "#ffffff"
CAIXA = {"ui": "#dbe9fa", "core": "#f1f1f1", "ext": "#fde3d4", "dados": "#d9f3ec"}
ROTULO_PROMPT = {"generation_v1": "v1", "generation_v2": "v2", "generation_v3": "v3"}
TETOS = list(config.TIERS)

plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 10, "axes.edgecolor": GRADE, "axes.labelcolor": TEXTO,
    "xtick.color": TEXTO_2, "ytick.color": TEXTO_2, "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "grid.color": GRADE, "grid.linewidth": 0.8, "axes.axisbelow": True,
    "savefig.dpi": 200, "savefig.bbox": "tight", "figure.facecolor": SUPERFICIE,
})


# ---------------------------------------------------------------------------
# Diagramas
# ---------------------------------------------------------------------------

def _caixa(ax, x, y, w, h, texto, tipo="core", fonte=9):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02,rounding_size=0.08",
                                facecolor=CAIXA[tipo], edgecolor="#9a9a9a", linewidth=0.8))
    ax.text(x + w / 2, y + h / 2, texto, ha="center", va="center", fontsize=fonte, color=TEXTO,
            linespacing=1.25)


def _seta(ax, a, b, texto=None, estilo="-|>", cor="#555555", lado=0.0, pos_texto=None):
    ax.add_patch(FancyArrowPatch(a, b, arrowstyle=estilo, mutation_scale=10, color=cor, linewidth=1,
                                 connectionstyle=f"arc3,rad={lado}"))
    if texto:
        x, y = pos_texto or ((a[0] + b[0]) / 2 + 0.05, (a[1] + b[1]) / 2)
        ax.text(x, y, texto, fontsize=7.5, color=TEXTO_2, ha="left", va="center")


def diagrama_arquitetura(caminho: Path) -> None:
    fig, ax = plt.subplots(figsize=(10, 6.2))
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 6.2)
    ax.axis("off")
    _caixa(ax, 0.2, 5.1, 2.6, 0.8, "Interface web\n(app.py, Streamlit)", "ui")
    _caixa(ax, 3.2, 5.1, 3.6, 0.8, "Linha de comando\nlote.py · relatorio.py · figuras.py", "ui")
    _caixa(ax, 7.2, 5.1, 2.6, 0.8, "compute_reference.py\nvalidar_defeitos.py", "ui")

    _caixa(ax, 2.6, 3.7, 4.8, 0.9, "core/pipeline.py — run_once\n(rodadas de realimentação, métricas)")
    _caixa(ax, 0.2, 3.7, 2.1, 0.9, "core/lote.py\n(retomada)")
    _caixa(ax, 7.7, 3.7, 2.1, 0.9, "core/relatorio.py\n(agregação, conferência)")

    _caixa(ax, 0.2, 2.1, 2.3, 0.9, "core/generator.py\nprompt → modelo → blocos")
    _caixa(ax, 2.8, 2.1, 2.3, 0.9, "core/validator.py\ncusto · segurança")
    _caixa(ax, 5.4, 2.1, 2.1, 0.9, "core/componentes.py\n(python-hcl2)")
    _caixa(ax, 7.8, 2.1, 2.0, 0.9, "core/storage.py\n(SQLite)")

    api = "API Claude" if config.LLM_PROVEDOR == "anthropic" else "API Gemini"
    _caixa(ax, 0.2, 0.3, 2.3, 1.1, f"{api}\n({config.LLM_MODELO})", "ext")
    _caixa(ax, 2.8, 0.3, 4.7, 1.1, "core/ferramentas/\nTerraform (validate, test com mock_provider)\n"
                                   "Infracost · Checkov (+ severidade.py) · Trivy", "ext")
    _caixa(ax, 7.8, 0.3, 2.0, 1.1, "runs.db\nruns/<execução>/\nresultados/", "dados")

    for a, b in [((1.5, 5.1), (4.2, 4.6)), ((5.0, 5.1), (5.0, 4.6)), ((5.0, 5.1), (1.25, 4.6)),
                 ((5.0, 5.1), (8.75, 4.6)), ((8.5, 5.1), (6.8, 4.6))]:
        _seta(ax, a, b)
    _seta(ax, (2.3, 4.15), (2.6, 4.15))
    for x in (1.35, 3.95, 6.45):
        _seta(ax, (min(max(x, 3.0), 7.0), 3.7), (x, 3.0))
    _seta(ax, (7.2, 3.7), (8.3, 3.0))
    _seta(ax, (8.75, 3.7), (8.75, 3.0), lado=0.0)
    _seta(ax, (1.35, 2.1), (1.35, 1.4), "HTTPS")
    _seta(ax, (3.95, 2.1), (3.95, 1.4), "subprocess")
    _seta(ax, (8.8, 2.1), (8.8, 1.4))
    ax.text(0.2, 6.05, "Camadas: entrada (azul) · núcleo (cinza) · ferramentas externas (laranja) · dados (verde)",
            fontsize=8, color=TEXTO_2)
    fig.savefig(caminho)
    plt.close(fig)


def diagrama_fluxo(caminho: Path) -> None:
    fig, ax = plt.subplots(figsize=(10, 7.8))
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 7.8)
    ax.axis("off")
    passos = [
        (6.6, "Cenário (description.md) + teto (60/100/120% da referência)\n+ versão do prompt", "ui"),
        (5.75, "1. Monta o prompt e chama o modelo (novas tentativas em 429/5xx)", "ext"),
        (4.9, "2. Extrai o bloco hcl (main.tf) e o bloco json (custo declarado)", "core"),
        (4.05, "3. terraform init -backend=false + validate", "ext"),
        (3.2, "4. Plano: terraform test, command = plan, mock_provider", "ext"),
        (2.35, "5. Infracost: custo mensal estimado (preço de tabela + premissas)", "ext"),
        (1.5, "6. Checkov e Trivy (segurança) + aderência ao cenário", "ext"),
        (0.4, "7. Métricas → SQLite (runs.db) + arquivos brutos em runs/<execução>/", "dados"),
    ]
    w, h, x = 6.2, 0.62, 0.3
    for y, texto, tipo in passos:
        _caixa(ax, x, y, w, h, texto, tipo, fonte=8.6)
    for (y1, _, _), (y2, _, _) in zip(passos, passos[1:]):
        _seta(ax, (x + w / 2, y1), (x + w / 2, y2 + h))
    _caixa(ax, 7.0, 2.6, 2.8, 1.5, "v3: custo entre 85% e\n100% do teto e sem\nerro de validate/plano?\n"
                                   "(máx. 2 ajustes)", "core", fonte=8.4)
    _seta(ax, (x + w, 2.35 + h / 2), (7.0, 3.1))
    _seta(ax, (8.4, 4.1), (x + w, 5.75 + h / 2), "não: devolve ao modelo, na\nmesma conversa, os erros\n"
          "e o custo por recurso", lado=0.25, pos_texto=(8.55, 5.0))
    _seta(ax, (8.4, 2.6), (x + w, 1.5 + h / 2), "sim (ou prompt v1/v2)", lado=-0.2, pos_texto=(8.5, 2.1))
    ax.text(x, 7.7, "Falhas viram status registrado (ex.: validate reprovado → etapas seguintes 'pulado'); "
                     "a execução não é interrompida.", fontsize=7.8, color=TEXTO_2, va="top")
    fig.savefig(caminho)
    plt.close(fig)


# ---------------------------------------------------------------------------
# Gráficos (dados reais do lote)
# ---------------------------------------------------------------------------

def _posicoes(prompts):
    largura = 0.8 / max(len(prompts), 1)
    return {p: (i - (len(prompts) - 1) / 2) * largura for i, p in enumerate(prompts)}, largura


def grafico_uso_do_teto(ex: pd.DataFrame, caminho: Path) -> None:
    """Cada execução é um ponto; o traço é a média. Faixa 85–100% sombreada."""
    ok = ex[ex["razao_estimado_teto"].notna()]
    prompts = [p for p in SERIES if p in set(ok["prompt_versao"])]
    desloc, larg = _posicoes(prompts)
    fig, ax = plt.subplots(figsize=(8, 4.6))
    ax.axhspan(config.FAIXA_ANALISE * 100, 100, color="#00b894", alpha=0.08, linewidth=0)
    ax.axhline(100, color=TEXTO_2, linewidth=1, linestyle="--")
    ax.text(len(TETOS) - 0.5, 100, " teto", va="bottom", ha="right", fontsize=8, color=TEXTO_2)
    for p in prompts:
        for i, t in enumerate(TETOS):
            v = ok[(ok["prompt_versao"] == p) & (ok["teto_nivel"].astype(str) == t)]["razao_estimado_teto"] * 100
            if v.empty:
                continue
            xs = [i + desloc[p] + (j - (len(v) - 1) / 2) * larg * 0.18 for j in range(len(v))]
            ax.scatter(xs, v, s=34, color=SERIES[p], edgecolor=SUPERFICIE, linewidth=1.2, zorder=3,
                       label=ROTULO_PROMPT[p] if i == 0 else None)
            ax.hlines(v.mean(), i + desloc[p] - larg * 0.4, i + desloc[p] + larg * 0.4, color=SERIES[p],
                      linewidth=2, zorder=2)
    ax.set_xticks(range(len(TETOS)), [f"Teto {t}%" for t in TETOS])
    ax.set_ylabel("Custo estimado ÷ teto (%)")
    ax.set_ylim(bottom=0)
    ax.legend(title="Prompt", frameon=False, loc="upper left", bbox_to_anchor=(1, 1))
    ax.set_title("Uso do teto por execução (traço = média; faixa sombreada = 85–100%)",
                 fontsize=10, color=TEXTO, loc="left")
    fig.savefig(caminho)
    plt.close(fig)


def grafico_custo_absoluto(ex: pd.DataFrame, caminho: Path) -> None:
    ok = ex[ex["custo_estimado"].notna()]
    prompts = [p for p in SERIES if p in set(ok["prompt_versao"])]
    desloc, larg = _posicoes(prompts)
    fig, ax = plt.subplots(figsize=(8, 4.6))
    for i, t in enumerate(TETOS):
        tetos = ex[ex["teto_nivel"].astype(str) == t]["teto_usd"]
        if not tetos.empty:
            ax.hlines(tetos.iloc[0], i - 0.45, i + 0.45, color=TEXTO_2, linestyle="--", linewidth=1)
            ax.text(i + 0.45, tetos.iloc[0] + 4, f"teto US$ {tetos.iloc[0]:.0f}", fontsize=7.5, color=TEXTO_2,
                    va="bottom", ha="right")
    for p in prompts:
        for i, t in enumerate(TETOS):
            v = ok[(ok["prompt_versao"] == p) & (ok["teto_nivel"].astype(str) == t)]["custo_estimado"]
            if v.empty:
                continue
            xs = [i + desloc[p] + (j - (len(v) - 1) / 2) * larg * 0.18 for j in range(len(v))]
            ax.scatter(xs, v, s=34, color=SERIES[p], edgecolor=SUPERFICIE, linewidth=1.2, zorder=3,
                       label=ROTULO_PROMPT[p] if i == 0 else None)
    ax.set_xticks(range(len(TETOS)), [f"Teto {t}%" for t in TETOS])
    ax.set_ylabel("Custo mensal estimado (US$)")
    ax.set_ylim(bottom=0)
    ax.legend(title="Prompt", frameon=False, loc="upper left", bbox_to_anchor=(1, 1))
    ax.set_title("Custo estimado (Infracost) por execução; tracejado = teto", fontsize=10, color=TEXTO, loc="left")
    fig.savefig(caminho)
    plt.close(fig)


def grafico_realimentacao(ex: pd.DataFrame, caminho: Path) -> bool:
    """Todas as execuções da v3: 1ª resposta -> final. 1ª resposta inválida (sem custo) fica na faixa de baixo."""
    v3 = ex[(ex["prompt_versao"] == "generation_v3") & ex["razao_estimado_teto"].notna()]
    if v3.empty:
        return False
    Y_INVALIDA = 7  # posição da 1ª resposta sem custo (validate falhou)
    cor = SERIES["generation_v3"]
    fig, ax = plt.subplots(figsize=(8, 4.6))
    ax.axhspan(config.FAIXA_ANALISE * 100, 100, color=cor, alpha=0.08, linewidth=0)
    ax.axhspan(0, 14, color=GRADE, alpha=0.6, linewidth=0)
    legenda = {"valida": True, "invalida": True, "final": True}
    for i, t in enumerate(TETOS):
        sub = v3[v3["teto_nivel"].astype(str) == t].sort_values("repeticao").reset_index(drop=True)
        for j, r in sub.iterrows():
            x = i + (j - (len(sub) - 1) / 2) * 0.2
            final = r["razao_estimado_teto"] * 100
            valida = bool(r["validate_ok_inicial"]) and pd.notna(r["razao_inicial"])
            y0 = r["razao_inicial"] * 100 if valida else Y_INVALIDA
            if abs(final - y0) > 0.5:
                ax.annotate("", xy=(x, final), xytext=(x, y0),
                            arrowprops={"arrowstyle": "-|>", "color": TEXTO_2, "lw": 1,
                                        "shrinkA": 4, "shrinkB": 4})
            if valida:
                # anel maior quando a 1ª resposta já foi a final (sem realimentação), para não sumir sob o ponto
                ax.scatter([x], [y0], s=34 if abs(final - y0) > 0.5 else 110, facecolor=SUPERFICIE,
                           edgecolor=cor, linewidth=1.5, zorder=3,
                           label="1ª resposta válida" if legenda["valida"] else None)
                legenda["valida"] = False
            else:
                ax.scatter([x], [y0], s=40, marker="x", color=TEXTO, linewidth=1.5, zorder=3,
                           label="1ª resposta inválida" if legenda["invalida"] else None)
                legenda["invalida"] = False
            ax.scatter([x], [final], s=38, color=cor, edgecolor=SUPERFICIE, linewidth=1.2, zorder=4,
                       label="resposta final" if legenda["final"] else None)
            legenda["final"] = False
    ax.axhline(100, color=TEXTO_2, linewidth=1, linestyle="--")
    ax.text(len(TETOS) - 0.5, 100.5, "teto", fontsize=8, color=TEXTO_2, ha="right", va="bottom")
    ax.set_xticks(range(len(TETOS)), [f"Teto {t}%" for t in TETOS])
    ax.set_xlim(-0.5, len(TETOS) - 0.5)
    ax.set_ylim(0, 110)
    ax.set_yticks([Y_INVALIDA, 20, 40, 60, 80, 85, 100],
                  ["1ª resp.\ninválida", "20", "40", "60", "80", "85", "100"])
    ax.set_ylabel("Custo estimado ÷ teto (%)")
    ax.legend(frameon=False, loc="upper left", bbox_to_anchor=(1, 1))
    ax.set_title(f"Prompt v3 ({len(v3)} execuções): 1ª resposta → resposta final após a realimentação",
                 fontsize=10, color=TEXTO, loc="left")
    fig.savefig(caminho)
    plt.close(fig)
    return True


# Nomes curtos, em português, dos requisitos de scenarios/<cenário>/componentes.json (só rótulos de exibição).
NOME_REQUISITO = {
    "app_web": "Aplicação web", "banco_relacional": "Banco relacional",
    "armazenamento_arquivos": "Armazenamento de arquivos", "alta_disponibilidade": "Alta disponibilidade",
    "rede_privada": "Rede privada", "cofre_de_segredos": "Cofre de segredos", "monitoramento": "Monitoramento",
    "waf": "WAF", "backup_longo_prazo": "Retenção de backup", "armazenamento_georredundante": "Redundância geográfica",
    "capacidade_web_adicional": "Capacidade web adicional", "banco_com_folga": "Folga no banco",
}
GRUPOS_REQUISITO = (("essenciais", "E"), ("desejaveis", "D"), ("ampliacoes", "A"))


def _requisitos(cenario: str) -> list[tuple[str, str]]:
    """(id, rótulo) na ordem do cenário: essenciais (E), desejáveis (D1, D2...) e ampliações (A1, A2...)."""
    defs = json.loads((config.BASE_DIR / "scenarios" / cenario / "componentes.json").read_text(encoding="utf-8"))
    saida = []
    for grupo, sigla in GRUPOS_REQUISITO:
        for n, c in enumerate(defs.get(grupo, []), 1):
            codigo = sigla if grupo == "essenciais" else f"{sigla}{n}"
            saida.append((c["id"], f"{codigo} · {NOME_REQUISITO.get(c['id'], c['id'])}"))
    return saida


def grafico_componentes(comp: pd.DataFrame, caminho: Path) -> bool:
    if comp.empty:
        return False
    comp = comp.copy()
    assert comp["cenario"].nunique() == 1, "a figura compara um único cenário"
    comp["coluna"] = comp["prompt_versao"].map(ROTULO_PROMPT) + " / " + comp["teto_nivel"].astype(str) + "%"
    ordem_col = [f"{ROTULO_PROMPT[p]} / {t}%" for p in SERIES for t in TETOS
                 if f"{ROTULO_PROMPT[p]} / {t}%" in set(comp["coluna"])]
    requisitos = _requisitos(comp["cenario"].iloc[0])
    assert {i for i, _ in requisitos} == set(comp["componente"]), "requisitos do CSV ≠ componentes.json"
    piv = comp.pivot_table(index="componente", columns="coluna", values="proporcao_atendido")
    piv = piv.reindex(index=[i for i, _ in requisitos], columns=ordem_col)
    fig, ax = plt.subplots(figsize=(1.0 + 0.62 * len(ordem_col), 0.42 * len(piv) + 1.6))
    im = ax.imshow(piv.values * 100, cmap="Blues", vmin=0, vmax=100, aspect="auto")
    ax.set_xticks(range(len(ordem_col)), ordem_col, rotation=45, ha="right")
    ax.set_yticks(range(len(requisitos)), [r for _, r in requisitos])
    ax.grid(False)
    for (i, j), v in pd.DataFrame(piv.values).stack().items():
        ax.text(j, i, f"{v * 100:.0f}", ha="center", va="center", fontsize=8.5,
                color=SUPERFICIE if v > 0.6 else TEXTO)
    fig.colorbar(im, ax=ax, label="% das configurações válidas em que foi atendido", shrink=0.8)
    nd, na = (sum(r.startswith(s) for _, r in requisitos) for s in ("D", "A"))
    ax.set_title(f"E = essencial; D1–D{nd} = desejáveis e A1–A{na} = ampliações, em ordem de prioridade",
                 fontsize=9, color=TEXTO_2, loc="left")
    fig.savefig(caminho)
    plt.close(fig)
    return True


def grafico_seguranca(ex: pd.DataFrame, caminho: Path) -> bool:
    ok = ex[ex["checkov_taxa_falha"].notna() | ex["trivy_taxa_falha"].notna()]
    if ok.empty:
        return False
    prompts = [p for p in SERIES if p in set(ok["prompt_versao"])]
    desloc, larg = _posicoes(prompts)
    fig, eixos = plt.subplots(1, 2, figsize=(10, 4), sharey=True)
    for ax, (col, nome) in zip(eixos, (("checkov_taxa_falha", "Checkov"), ("trivy_taxa_falha", "Trivy"))):
        for p in prompts:
            for i, t in enumerate(TETOS):
                v = ok[(ok["prompt_versao"] == p) & (ok["teto_nivel"].astype(str) == t)][col].dropna() * 100
                if v.empty:
                    continue
                xs = [i + desloc[p] + (j - (len(v) - 1) / 2) * larg * 0.18 for j in range(len(v))]
                ax.scatter(xs, v, s=30, color=SERIES[p], edgecolor=SUPERFICIE, linewidth=1.2, zorder=3,
                           label=ROTULO_PROMPT[p] if i == 0 else None)
                ax.hlines(v.mean(), i + desloc[p] - larg * 0.4, i + desloc[p] + larg * 0.4,
                          color=SERIES[p], linewidth=2)
        ax.set_xticks(range(len(TETOS)), [f"{t}%" for t in TETOS])
        ax.set_title(f"{nome}: reprovadas ÷ total de verificações", fontsize=10, color=TEXTO, loc="left")
        ax.set_ylim(0, 100)
    eixos[0].set_ylabel("Taxa de falha (%)")
    eixos[1].legend(title="Prompt", frameon=False, loc="upper left", bbox_to_anchor=(1, 1))
    fig.savefig(caminho)
    plt.close(fig)
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lote", default="final")
    args = parser.parse_args(argv)

    diag = config.BASE_DIR / "resultados" / "diagramas"
    diag.mkdir(parents=True, exist_ok=True)
    diagrama_arquitetura(diag / "arquitetura.png")
    diagrama_fluxo(diag / "fluxo_pipeline.png")
    print(f"Diagramas em {diag}")

    pasta = config.BASE_DIR / "resultados" / args.lote
    if not (pasta / "execucoes.csv").exists():
        print(f"Sem {pasta / 'execucoes.csv'}: rode o lote ou relatorio.py antes.")
        return 0
    ex = pd.read_csv(pasta / "execucoes.csv")
    if ex.empty:
        print("Lote sem execuções.")
        return 0
    comp = (pd.read_csv(pasta / "componentes_por_grupo.csv")
            if (pasta / "componentes_por_grupo.csv").stat().st_size > 5 else pd.DataFrame())
    fig = pasta / "figuras"
    fig.mkdir(exist_ok=True)
    grafico_uso_do_teto(ex, fig / "uso_do_teto.png")
    grafico_custo_absoluto(ex, fig / "custo_estimado.png")
    grafico_realimentacao(ex, fig / "realimentacao_v3.png")
    grafico_componentes(comp, fig / "componentes.png")
    grafico_seguranca(ex, fig / "seguranca.png")
    print(f"Gráficos em {fig}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
