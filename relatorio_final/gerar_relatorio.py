"""Gera o Relatório Final no modelo Word do professor, com números lidos dos resultados reais.

Uso: python gerar_relatorio.py <modelo.docx> <pasta do projeto> <saida.docx>
"""
import copy
import datetime
import json
import re
import sys
import zipfile
from pathlib import Path

import pandas as pd
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt

MODELO, PROJ, SAIDA = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
RES = PROJ / "resultados" / "final"
FIG = RES / "figuras"
DIAG = PROJ / "resultados" / "diagramas"

# ---------------------------------------------------------------------------
# Dados (tudo lido das saídas do lote final)
# ---------------------------------------------------------------------------
ag = pd.read_csv(RES / "agregado.csv")
ex = pd.read_csv(RES / "execucoes.csv")
ach = pd.read_csv(RES / "achados.csv")
budgets = json.loads((PROJ / "budgets.json").read_text(encoding="utf-8"))["web_2tier_v2"]
defeitos = (PROJ / "evidencias" / "defeitos" / "20261206T161602Z" / "resultado.md").read_text(encoding="utf-8")
log = (RES / "lote.log").read_text(encoding="utf-8")
conf = pd.read_csv(RES / "conferencia.csv")

PROMPTS = ["generation_v1", "generation_v2", "generation_v3"]
ROT = {"generation_v1": "v1", "generation_v2": "v2", "generation_v3": "v3"}
TETOS = [60, 100, 120]


def num(v, casas=2):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "–"
    s = f"{v:,.{casas}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def pct(v, casas=0):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "–"
    return num(v * 100, casas) + "%"


def inteiro(v):
    return num(v, 0)


def linha(p, t):
    r = ag[(ag.prompt_versao == p) & (ag.teto_nivel == t)]
    assert len(r) == 1, (p, t)
    return r.iloc[0]


validas = ex[ex.validate_ok == 1]
n_validas = len(validas)
n_val_prompt = validas.groupby("prompt_versao").size()
ref_custo = budgets["custo_referencia_usd"]
tetos_usd = budgets["tetos"]

# Durações por execução, do log do lote.
dur = {}
for l in log.splitlines():
    m = re.search(r"(generation_v\d).*\((\d+) s\)", l)
    if m:
        dur.setdefault(m.group(1), []).append(int(m.group(2)))
dur_total = sum(sum(v) for v in dur.values())

# Erros do terraform validate na 1ª resposta (saídas brutas da rodada 0).
def classifica(diags):
    txt = " ".join((d.get("summary") or "") + " " + (d.get("detail") or "") for d in diags)
    if "service_delegation" in txt:
        return "Ação inválida na delegação de sub-rede (service_delegation)"
    if "backup_storage_redundancy" in txt:
        return "Argumento inexistente backup_storage_redundancy em azurerm_mssql_database"
    if "Cycle" in txt:
        return "Ciclo de dependência entre recursos"
    if '"version" is required' in txt:
        return "Argumento obrigatório ausente (version)"
    if "fqdn" in txt:
        return "Atributo inexistente (fqdn)"
    if "health_check" in txt:
        return "Argumento obrigatório ausente (health_check_eviction_time_in_min)"
    return "Outro: " + txt[:80]


erros = []
for _, r in ex.iterrows():
    pasta = PROJ / "runs" / r.run_id
    r0 = pasta / "rodadas" / "0" if (pasta / "rodadas").exists() else pasta
    v = json.loads((r0 / "terraform_validate.json").read_text(encoding="utf-8"))
    diags = [d for d in v.get("diagnostics", []) if d.get("severity") == "error"]
    if diags:
        erros.append({"prompt": r.prompt_versao, "tipo": classifica(diags),
                      "pe_conn": any("azurerm_private_endpoint_connection" in (d.get("detail") or "") for d in diags)})
erros = pd.DataFrame(erros)
n_primeira_invalida = len(erros)

# Rodadas da v3: razão custo/teto em cada rodada com custo.
v3_rodadas = []
for _, r in ex[ex.prompt_versao == "generation_v3"].sort_values(["teto_nivel", "repeticao"]).iterrows():
    pasta = PROJ / "runs" / r.run_id / "rodadas"
    razoes = []
    for k in sorted(pasta.glob("*"), key=lambda p: int(p.name)):
        ic = k / "infracost.json"
        if ic.exists():
            razoes.append(float(json.loads(ic.read_text(encoding="utf-8"))["totalMonthlyCost"]) / r.teto_usd)
        else:
            razoes.append(None)
    v3_rodadas.append({"teto": r.teto_nivel, "rep": r.repeticao, "razoes": razoes})

# Referência: segurança da configuração feita à mão.
ref_out = PROJ / "scenarios" / "web_2tier_v2" / "reference" / "outputs"
ck_ref = json.loads((ref_out / "checkov.json").read_text(encoding="utf-8"))
ck_ref = ck_ref if isinstance(ck_ref, list) else [ck_ref]
ref_ck_p = sum(len(x["results"]["passed_checks"]) for x in ck_ref)
ref_ck_f = sum(len(x["results"]["failed_checks"]) for x in ck_ref)
tv_ref = json.loads((ref_out / "trivy.json").read_text(encoding="utf-8"))
ref_tv_p = sum((x.get("MisconfSummary") or {}).get("Successes", 0) for x in tv_ref["Results"])
ref_tv_f = sum((x.get("MisconfSummary") or {}).get("Failures", 0) for x in tv_ref["Results"])
ref_tv_crit = sum(1 for x in tv_ref["Results"] for m in (x.get("Misconfigurations") or [])
                  if m.get("Status") == "FAIL" and m.get("Severity") == "CRITICAL")

ck = ach[ach.ferramenta == "checkov"]
tv = ach[ach.ferramenta == "trivy"]
cat_tot = ck.groupby("categoria").size().sort_values(ascending=False)
cat_sev = ck.groupby("categoria").severidade.first()
freq_ck = ck.groupby("check_id").run_id.nunique()
freq_tv = tv.groupby("check_id").run_id.nunique()
tv_crit = tv[tv.severidade == "CRITICAL"]

tokens_in, tokens_out = int(ex.tokens_entrada.sum()), int(ex.tokens_saida.sum())
custo_api = float(ag.custo_api_usd.sum())

# Segurança por versão do prompt e por teto (configurações válidas).
ck_prompt = validas.groupby("prompt_versao").checkov_taxa_falha.mean()
tv_prompt = validas.groupby("prompt_versao").trivy_taxa_falha.mean()
ck_teto = validas.groupby("teto_nivel").checkov_taxa_falha.mean()
crit_prompt = tv_crit.groupby("prompt_versao").size().reindex(PROMPTS, fill_value=0) / n_val_prompt
assert ck_prompt.idxmin() == "generation_v2" and tv_prompt.idxmin() == "generation_v2"
assert ck_teto[120] >= ck_teto[60] and ck_teto[100] >= ck_teto[60]  # "não diminuiu com o teto maior"
assert crit_prompt.idxmax() == "generation_v2"

# Chamadas à API: uma por rodada; tentativas == rodadas significa nenhuma nova tentativa por falha.
n_chamadas = int(ex.rodadas.sum())
assert (ex.tentativas_api == ex.rodadas).all()
# Faixa de 85% a 100%: nas versões sem realimentação, no máximo metade das válidas de uma condição.
assert ag[ag.prompt_versao != "generation_v3"].dentro_da_faixa.max() == 0.5
assert ref_tv_crit == 1  # "uma ocorrência CRITICAL" no texto

# Checagens de coerência com o relatório consolidado.
assert len(ex) == 27 and (ex.status_api == "ok").all() and (ex.parse_status == "ok").all()
assert n_validas == 19 and n_primeira_invalida == 15
assert conf.shape[0] == 149
assert "23 de 23" in defeitos

# ---------------------------------------------------------------------------
# Construção do documento
# ---------------------------------------------------------------------------
doc = Document(MODELO)
body = doc.element.body
paras = doc.paragraphs


def define_texto(p, texto, negrito_prefixo=None):
    """Troca o texto do parágrafo mantendo a formatação do primeiro run."""
    runs = p.runs
    for r in runs[1:]:
        r._r.getparent().remove(r._r)
    runs[0].text = texto


def substitui(antigo, novo, estilo=None):
    for p in doc.paragraphs:
        if p.text.strip() == antigo:
            define_texto(p, novo)
            if estilo:
                p.style = doc.styles[estilo]
            return p
    raise KeyError(antigo)


TITULO = ("FERRAMENTA DE VALIDAÇÃO AUTOMATIZADA DE INFRAESTRUTURA COMO CÓDIGO GERADA "
          "POR MODELOS DE LINGUAGEM SOB RESTRIÇÃO ORÇAMENTÁRIA")
for p in doc.paragraphs:
    t = p.text.strip()
    if t == "<<NOME DO ALUNO>>":
        define_texto(p, "ARTUR CARLO COSTA PÁDUA")
    elif t == "<<TÍTULO DO PROJETO>>":
        define_texto(p, TITULO)
    elif t == "<<Área ou Subárea>>":
        define_texto(p, "Computação em Nuvem")
    elif t == "<<semestre e ano>>":
        define_texto(p, "2026/2")
    elif t.startswith("Professor orientador:"):
        define_texto(p, "Professor orientador: Fabiano Costa Teixeira")


def _sem_texto(el):
    return el.tag == qn("w:p") and not "".join(t.text or "" for t in el.iter(qn("w:t"))).strip() \
        and el.find(".//" + qn("w:drawing")) is None


def _remove_espacadores(antes_de, n):
    """Remove n parágrafos vazios imediatamente anteriores ao parágrafo `antes_de`.

    O título real ocupa mais linhas que o marcador do modelo (4 linhas na capa, 3 na folha de rosto);
    sem compensação, o conteúdo da capa ultrapassa a página e a quebra de página cai sozinha numa
    página em branco."""
    el = antes_de.getprevious()
    removidos = 0
    while removidos < n and el is not None and _sem_texto(el) and el.find(".//" + qn("w:br")) is None:
        anterior = el.getprevious()
        el.getparent().remove(el)
        removidos += 1
        el = anterior
    assert removidos == n, (removidos, n)


cidades = [p._p for p in doc.paragraphs if p.text.strip() == "Poços de Caldas"]
assert len(cidades) == 2
_remove_espacadores(cidades[0], 4)   # capa: título 16 pt em 4 linhas (modelo: 1 linha)
_remove_espacadores(cidades[1], 2)   # folha de rosto: título 12 pt em 3 linhas (modelo: 1 linha)

# As quebras de página do pré-texto ficam em parágrafos vazios próprios; se a página encher, esse
# parágrafo passa para a página seguinte e gera uma página em branco. A quebra passa a ser
# "quebra de página antes" no parágrafo seguinte.
for p in list(doc.paragraphs):
    if p.text.startswith("No Word, clique no sumário"):
        break
    el = p._p
    brs = [b for b in el.iter(qn("w:br")) if b.get(qn("w:type")) == "page"]
    if brs and not p.text.strip():
        prox = el.getnext()
        assert prox is not None and prox.tag == qn("w:p")
        ppr = prox.find(qn("w:pPr"))
        if ppr is None:
            ppr = parse_xml(f'<w:pPr {nsdecls("w")}/>')
            prox.insert(0, ppr)
        pbb = parse_xml(f'<w:pageBreakBefore {nsdecls("w")}/>')
        ancora = ppr.find(qn("w:pStyle"))
        if ancora is not None:
            ancora.addnext(pbb)
        else:
            ppr.insert(0, pbb)
        el.getparent().remove(el)

RESUMO = (
    "Modelos de linguagem de grande porte têm sido usados para gerar configurações de Infraestrutura "
    "como Código, mas o código produzido precisa ser verificado quanto à validade, ao custo e à "
    "segurança antes de qualquer uso. Este relatório apresenta o desenvolvimento de uma ferramenta que "
    "gera configurações Terraform para o Microsoft Azure por meio de um modelo de linguagem, sob um teto "
    "orçamentário de 60%, 100% ou 120% do custo de uma configuração de referência elaborada "
    "manualmente, e as verifica de forma estática e automática: sintaxe e plano de execução com o "
    "Terraform, custo mensal estimado com o Infracost e segurança com o Checkov e o Trivy, com registro "
    "das métricas em SQLite e relatório consolidado. A ferramenta foi validada com 131 testes "
    "automatizados, com sete configurações de teste com defeitos propositais, nas quais as 23 "
    "verificações previstas foram atendidas, e com a conferência de 149 valores da base de dados contra "
    "as saídas brutas das ferramentas, sem divergências. Em seguida, foi aplicada em um experimento com "
    "27 execuções do modelo Claude Haiku 5.5, combinando uma arquitetura web em duas camadas, três tetos, "
    "três versões de *prompt* e três repetições. Nas duas versões do *prompt* sem realimentação, o código "
    f"gerado passou no *terraform validate* em {pct(ex[ex.prompt_versao != 'generation_v3'].validate_ok.mean())} "
    "das execuções; com a "
    "terceira versão do *prompt*, que devolve ao modelo os erros encontrados e o custo estimado, todas as "
    "execuções terminaram com código válido e custo entre 85% e 100% do teto, enquanto nas demais versões "
    "essa faixa foi atingida em no máximo metade das execuções válidas de uma mesma condição. Todas as "
    "configurações válidas ficaram dentro do teto, mas, no teto de 60%, o modelo abriu mão do *firewall* de "
    "aplicação web e manteve ampliações opcionais, contrariando a ordem de prioridade do cenário. As "
    f"configurações válidas tiveram, em média, {pct(validas.checkov_taxa_falha.mean())} das verificações do "
    "Checkov reprovadas, proporção que não diminuiu com o teto maior e foi só um pouco menor "
    f"({pct(ck_prompt['generation_v2'])}) na versão do *prompt* que pede prioridade à segurança. Conclui-se "
    "que, no experimento realizado, a verificação automática com realimentação foi necessária para que o "
    "código gerado fosse válido e aproveitasse o orçamento, e que o atendimento ao teto não garantiu, por "
    "si só, o respeito às prioridades nem a segurança da configuração."
)
p_res = substitui(paras[77].text.strip(), RESUMO, "Resumo Texto")
for p in doc.paragraphs:
    if p.text.startswith("Palavras-chave:"):
        p.runs[-1].text = ("Infraestrutura como Código; Terraform; Modelos de linguagem; Custo em nuvem; "
                           "Microsoft Azure.")
        break

# --- remove o corpo antigo e a página de orientações ------------------------
filhos = list(body)
inicio = None
for i, el in enumerate(filhos):
    if el.tag == qn("w:p"):
        txt = "".join(t.text or "" for t in el.iter(qn("w:t")))
        if txt.startswith("No Word, clique no sumário"):
            inicio = i
            break
assert inicio is not None
sect_pre = filhos[inicio].find(".//" + qn("w:sectPr"))  # fim do pré-texto (sem cabeçalho/numeração)
assert sect_pre is not None and sect_pre.find(qn("w:headerReference")) is None
sect_pre = copy.deepcopy(sect_pre)
sect_secao1 = None
for el in filhos[inicio:]:
    s = el.find(".//" + qn("w:sectPr"))
    if el.tag == qn("w:p") and s is not None:
        sect_secao1 = copy.deepcopy(s)
assert sect_secao1 is not None and sect_secao1.find(qn("w:pgNumType")) is not None
sect_final = body.find(qn("w:sectPr"))
for el in filhos[inicio:]:
    if el is not sect_final:
        body.remove(el)
body.replace(sect_final, sect_secao1)

# Quebra de seção ao fim do sumário, como no modelo: capa, folha de rosto, resumo e sumário sem
# número de página; texto numerado a partir de 4. O parágrafo que carrega a quebra fica com 1 pt de
# altura para não transbordar da página do sumário.
p_quebra = filhos[inicio - 1]
assert _sem_texto(p_quebra), "esperado parágrafo vazio após o sumário"
for filho in list(p_quebra):
    p_quebra.remove(filho)
p_quebra.append(parse_xml(
    f'<w:pPr {nsdecls("w")}><w:spacing w:before="0" w:after="0" w:line="20" w:lineRule="exact"/>'
    f'<w:ind w:firstLine="0"/><w:rPr><w:sz w:val="2"/><w:szCs w:val="2"/></w:rPr></w:pPr>'))
p_quebra.find(qn("w:pPr")).append(sect_pre)

# --- utilitários de escrita ------------------------------------------------
LANG = '<w:lang w:val="pt-BR"/>'
SZ20 = '<w:sz w:val="20"/>'
titulos = []  # (nivel, texto, bookmark)
_bm = [1000]


def _runs(texto, base_rpr=""):
    """Converte **negrito** (que pode conter *itálico*) e *itálico* em runs.

    As propriedades saem na ordem exigida pelo esquema (b, i, sz, lang), também nas células de tabela,
    em que base_rpr traz o tamanho da fonte e, no cabeçalho, o negrito."""
    negrito_base = "<w:b/>" in base_rpr
    resto = base_rpr.replace("<w:b/>", "")
    xml = ""
    for seg in re.split(r"(\*\*.+?\*\*)", texto):
        if not seg:
            continue
        negrito = negrito_base
        if len(seg) > 4 and seg.startswith("**") and seg.endswith("**"):
            seg, negrito = seg[2:-2], True
        for parte in re.split(r"(\*[^*]+\*)", seg):
            if not parte:
                continue
            italico = len(parte) > 2 and parte.startswith("*") and parte.endswith("*")
            if italico:
                parte = parte[1:-1]
            parte = parte.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            rpr = ("<w:b/>" if negrito else "") + ("<w:i/>" if italico else "") + resto + LANG
            xml += f'<w:r><w:rPr>{rpr}</w:rPr><w:t xml:space="preserve">{parte}</w:t></w:r>'
    return xml


def extenso(n, fem=False):
    """Números de zero a dez por extenso, como no restante do texto."""
    nomes = ["zero", "uma" if fem else "um", "duas" if fem else "dois", "três", "quatro", "cinco", "seis",
             "sete", "oito", "nove", "dez"]
    return nomes[n] if 0 <= n <= 10 else inteiro(n)


# Resumo: refeito com os runs, para o itálico de *prompt* e dos comandos.
for r in list(p_res._p.findall(qn("w:r"))):
    p_res._p.remove(r)
for r in parse_xml(f'<w:p {nsdecls("w")}>{_runs(RESUMO)}</w:p>').findall(qn("w:r")):
    p_res._p.append(r)


def _estilo_anterior():
    el = body.find(qn("w:sectPr")).getprevious()
    if el is None or el.tag != qn("w:p"):
        return None
    st = el.find(qn("w:pPr") + "/" + qn("w:pStyle"))
    return st.get(qn("w:val")) if st is not None else None


def _anexa(xml):
    el = parse_xml(xml)
    body.find(qn("w:sectPr")).addprevious(el)
    return el


def par(texto, estilo="Normal", ppr_extra="", rpr=""):
    sid = doc.styles[estilo].style_id
    return _anexa(f'<w:p {nsdecls("w")}><w:pPr><w:pStyle w:val="{sid}"/>{ppr_extra}</w:pPr>'
                  f'{_runs(texto, rpr)}</w:p>')


def titulo(nivel, texto, quebra=None):
    estilo = "Heading 1" if nivel == 1 else "Heading 2"
    sid = doc.styles[estilo].style_id
    quebra = (nivel == 1) if quebra is None else quebra
    _bm[0] += 1
    nome = f"_Toc{_bm[0]}"
    titulos.append((nivel, texto, nome))
    ppr = "<w:pageBreakBefore/>" if quebra else ""
    # Espaço uniforme antes dos títulos de seção secundária (15 pt). O Word soma o espaço depois do
    # parágrafo anterior ao espaço antes do título: após a fonte de uma tabela ou figura (12 pt depois)
    # reduz-se o espaço antes para 3 pt; logo após o título primário, que já tem 14 pt depois, zera-se.
    if nivel == 2:
        ant = _estilo_anterior()
        if ant == doc.styles["Heading 1"].style_id:
            ppr += '<w:spacing w:before="0"/>'
        elif ant == doc.styles["Fonte Quadro"].style_id:
            ppr += '<w:spacing w:before="60"/>'
    return _anexa(f'<w:p {nsdecls("w")}><w:pPr><w:pStyle w:val="{sid}"/>{ppr}</w:pPr>'
                  f'<w:bookmarkStart w:id="{_bm[0]}" w:name="{nome}"/>{_runs(texto)}'
                  f'<w:bookmarkEnd w:id="{_bm[0]}"/></w:p>')


def alinea(texto):
    return par(texto, ppr_extra='<w:ind w:left="709" w:hanging="425"/>')


def legenda(texto):
    # Após a fonte de outra tabela ou figura (12 pt depois), sem espaço extra antes da legenda.
    esp = '<w:spacing w:before="0"/>' if _estilo_anterior() == doc.styles["Fonte Quadro"].style_id else ""
    return par(texto, "Legenda Quadro", ppr_extra=f'<w:keepNext/>{esp}<w:jc w:val="center"/>')


def fonte(texto="Fonte: Elaboração própria (2026)."):
    return par(texto, "Fonte Quadro", ppr_extra='<w:jc w:val="center"/>')


cont = {"Figura": 0, "Tabela": 0, "Quadro": 0}


def proximo(tipo):
    cont[tipo] += 1
    return f"{tipo} {cont[tipo]}"


def figura(rotulo, titulo_fig, caminho, largura_cm=15.0, fonte_txt=None):
    legenda(f"{rotulo} – {titulo_fig}")
    p = doc.add_paragraph()
    p.paragraph_format.first_line_indent = Cm(0)
    p.paragraph_format.keep_with_next = True
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.line_spacing = 1.0
    p.add_run().add_picture(str(caminho), width=Cm(largura_cm))
    fonte(fonte_txt or "Fonte: Elaboração própria (2026), a partir das execuções do lote final.")


def _celula(texto, largura, cabecalho, alinhar, bordas=""):
    shd = '<w:shd w:val="clear" w:color="auto" w:fill="E8E8E8"/>' if cabecalho else ""
    rpr = "<w:b/>" if cabecalho else ""
    return (f'<w:tc><w:tcPr><w:tcW w:w="{largura}" w:type="dxa"/>{bordas}{shd}<w:vAlign w:val="center"/></w:tcPr>'
            f'<w:p><w:pPr><w:spacing w:before="0" w:after="0" w:line="240" w:lineRule="auto"/>'
            f'<w:ind w:firstLine="0"/><w:jc w:val="{alinhar}"/></w:pPr>'
            f'{_runs(str(texto), rpr + SZ20)}</w:p></w:tc>')


def tabela(cabecalho, linhas, larguras, numerica=False, alinhar=None):
    """numerica=True: tabela (bordas só em cima, embaixo e sob o cabeçalho); False: quadro com grade."""
    total = sum(larguras)
    alinhar = alinhar or (["left"] + ["center"] * (len(cabecalho) - 1) if numerica else ["left"] * len(cabecalho))
    if numerica:
        bordas_tbl = ('<w:tblBorders><w:top w:val="single" w:sz="8" w:space="0" w:color="000000"/>'
                      '<w:left w:val="nil"/><w:bottom w:val="single" w:sz="8" w:space="0" w:color="000000"/>'
                      '<w:right w:val="nil"/><w:insideH w:val="nil"/><w:insideV w:val="nil"/></w:tblBorders>')
        borda_cab = '<w:tcBorders><w:bottom w:val="single" w:sz="6" w:space="0" w:color="000000"/></w:tcBorders>'
        estilo = ""
    else:
        bordas_tbl, borda_cab = "", ""
        estilo = '<w:tblStyle w:val="Tabelacomgrade"/>'
    grid = "".join(f'<w:gridCol w:w="{w}"/>' for w in larguras)
    xml = (f'<w:tbl {nsdecls("w")}><w:tblPr>{estilo}<w:tblW w:w="{total}" w:type="dxa"/><w:jc w:val="center"/>'
           f'{bordas_tbl}<w:tblLayout w:type="fixed"/><w:tblCellMar><w:top w:w="60" w:type="dxa"/>'
           f'<w:left w:w="80" w:type="dxa"/><w:bottom w:w="60" w:type="dxa"/><w:right w:w="80" w:type="dxa"/>'
           f'</w:tblCellMar><w:tblLook w:val="04A0"/></w:tblPr><w:tblGrid>{grid}</w:tblGrid>')
    xml += '<w:tr><w:trPr><w:cantSplit/><w:tblHeader/><w:jc w:val="center"/></w:trPr>'
    xml += "".join(_celula(c, w, not numerica or True, "center" if numerica else "left", borda_cab)
                   for c, w in zip(cabecalho, larguras))
    xml += "</w:tr>"
    for ln in linhas:
        xml += '<w:tr><w:trPr><w:cantSplit/><w:jc w:val="center"/></w:trPr>'
        xml += "".join(_celula(c, w, False, a) for c, w, a in zip(ln, larguras, alinhar))
        xml += "</w:tr>"
    xml += "</w:tbl>"
    _anexa(xml)


# ===========================================================================
# 1 INTRODUÇÃO
# ===========================================================================
titulo(1, "1 INTRODUÇÃO", quebra=False)  # a quebra de seção já inicia a página
par("Infraestrutura como Código (*Infrastructure as Code*, IaC) é a prática de especificar recursos de "
    "nuvem por meio de arquivos de configuração versionáveis, submetidos aos mesmos processos de revisão e "
    "automação aplicados ao código de aplicação. O Terraform, com sua linguagem declarativa HCL, é uma "
    "das ferramentas mais usadas para essa finalidade e permite descrever recursos de provedores como o "
    "Microsoft Azure (HASHICORP, 2026b; MICROSOFT, 2026).")
par("Com a disseminação dos modelos de linguagem de grande porte, tornou-se comum recorrer a eles para "
    "produzir configurações Terraform a partir de descrições em linguagem natural. O código resultante, "
    "contudo, precisa ser verificado antes de qualquer uso: pode conter erros de sintaxe, referências "
    "inválidas entre recursos, configurações inseguras ou custo incompatível com o orçamento disponível. "
    "Essa verificação envolve a execução encadeada de várias ferramentas e a leitura de saídas em formatos "
    "diferentes, o que torna o processo manual demorado e sujeito a inconsistências quando repetido.")
par("A situação se agrava quando a configuração é gerada sob restrição de custo. Ao receber um teto "
    "orçamentário, o modelo tende a simplificar a arquitetura, e não é evidente, à leitura do código, "
    "quais recursos foram suprimidos nem se a simplificação comprometeu a segurança ou a disponibilidade "
    "da solução. Verificar isso manualmente para cada variação de orçamento é inviável.")
par("O estágio consistiu no desenvolvimento de uma ferramenta que automatiza esse processo. A partir da "
    "descrição de uma arquitetura e de um teto orçamentário, a ferramenta solicita a geração do código "
    "Terraform a um modelo de linguagem, executa as verificações de sintaxe, de plano de execução, de "
    "custo estimado e de segurança, mede a aderência da configuração aos requisitos do cenário e "
    "consolida os resultados em uma base de dados e em um relatório comparável entre execuções. A "
    "ferramenta oferece uma interface web, para execuções individuais e comparação entre versões do "
    "*prompt*, e uma interface de linha de comando, para execuções em lote definidas em arquivo de "
    "configuração.")
par("Além de construir e validar a ferramenta, o trabalho a aplicou em um experimento controlado, "
    "orientado pela seguinte questão: em que medida as configurações geradas por um modelo de linguagem "
    "sob teto orçamentário são válidas, respeitam o teto, aproveitam o orçamento disponível e preservam as "
    "prioridades e a segurança da arquitetura, e qual é o efeito de devolver ao modelo os resultados das "
    "verificações?")
par("O escopo foi delimitado ao Microsoft Azure, em razão do acesso institucional a crédito de nuvem, e "
    "a verificação é estática: nenhum recurso é criado na nuvem, e os custos correspondem a estimativas "
    "de preço de tabela. Nenhuma conta ou credencial do Azure foi utilizada, e o crédito institucional "
    "não foi consumido: o Azure é o provedor de destino das configurações, cujos recursos, preços de "
    "tabela e regras de segurança são avaliados sem conexão com ele. O experimento final usou uma "
    "arquitetura web em duas camadas, três tetos orçamentários, três versões de *prompt* e três repetições "
    "por combinação.")
par("Este relatório está organizado da seguinte forma: a Seção 2 retoma os objetivos e as alterações em "
    "relação à proposta; a Seção 3 descreve as atividades desenvolvidas; a Seção 4 apresenta e analisa os "
    "resultados e avalia o atendimento aos objetivos; a Seção 5 relata as dificuldades e os ajustes; e a "
    "Seção 6 apresenta as considerações finais.")

# ===========================================================================
# 2 OBJETIVOS
# ===========================================================================
titulo(1, "2 OBJETIVOS")
titulo(2, "2.1 Objetivo geral")
par("Desenvolver uma aplicação web para geração e validação automatizada de configurações Terraform "
    "destinadas ao Microsoft Azure, produzidas por modelo de linguagem sob restrição orçamentária definida "
    "pelo usuário.")
titulo(2, "2.2 Objetivos específicos")
for t in [
    "a) implementar a integração com a interface de programação do modelo de linguagem, incluindo a "
    "montagem do *prompt* a partir da descrição da arquitetura e do teto orçamentário informados;",
    "b) implementar a extração e a gravação do código Terraform contido na resposta do modelo;",
    "c) automatizar a execução das verificações de sintaxe e de plano de execução por meio da interface de "
    "linha de comando do Terraform;",
    "d) automatizar a estimativa de custo mensal da configuração e a comparação desse valor com o teto "
    "informado;",
    "e) automatizar a análise de segurança da configuração e a classificação das ocorrências por "
    "severidade;",
    "f) consolidar os resultados das verificações em relatório estruturado e em base de dados que permita "
    "comparar execuções realizadas sob diferentes tetos orçamentários;",
    "g) elaborar a documentação de instalação e uso da ferramenta.",
]:
    alinea(t)
titulo(2, "2.3 Alterações em relação à proposta")
par("O objetivo geral e os objetivos específicos da proposta foram mantidos. Foram adotados os ajustes de "
    "execução e de escopo listados a seguir, que complementam os já registrados no Relatório Preliminar.")
for t in [
    "a) **Modelo de linguagem.** O Relatório Preliminar usou a API do Gemini na camada gratuita "
    "(GOOGLE, 2026). Na execução dos experimentos, em 6 de dezembro de 2026, essa camada devolveu erro 503 "
    "(serviço indisponível) em todas as tentativas, e a cobrança da camada paga não pôde ser ativada. "
    "Adotou-se então o modelo Claude Haiku 5.5, por meio da API paga da Anthropic (ANTHROPIC, 2026), o que "
    "também atende à intenção, registrada no Relatório Preliminar, de usar camada paga com versão de modelo "
    "fixa. Esse modelo opera com raciocínio adaptativo e com a temperatura padrão da API (1,0), que não pode "
    "ser alterada; o parâmetro mantido fixo para controle do experimento passou a ser o nível de esforço "
    "(*medium*), e a versão exata do modelo é registrada em cada execução.",
    "b) **Plano de execução (objetivo c).** O *terraform plan* exige autenticação no Azure. O plano passou a "
    "ser gerado com o comando *terraform test*, configurado para executar apenas o plano com um provedor "
    "simulado (*mock_provider*), o que dispensa credenciais e mantém a verificação estática. A consequência "
    "é que o plano verifica a consistência das referências entre recursos e as validações do próprio "
    "provedor, mas não confronta os valores com a API real do Azure.",
    "c) **Ferramentas de segurança (objetivo e).** O tfsec, previsto na proposta, foi substituído pelo "
    "Trivy, ferramenta do mesmo fornecedor que passou a concentrar essas verificações e que informa a "
    "severidade de cada ocorrência (AQUA SECURITY, 2026). Para o Checkov, que não informa severidade sem a "
    "plataforma comercial Prisma Cloud, foi adotado o mapeamento próprio e fixo dos *checks* por categoria "
    "e severidade anunciado no Relatório Preliminar.",
    "d) **Configuração de referência e cenário.** No Relatório Preliminar, as configurações geradas usaram "
    "entre 28,9% e 46,7% do teto, isto é, o teto não restringia o modelo. O cenário foi reescrito "
    "(web_2tier_v2) com três requisitos essenciais, seis desejáveis em ordem de prioridade e três "
    "ampliações opcionais, e a referência foi refeita para atender aos essenciais e aos desejáveis, com "
    f"custo estimado de US$ {num(ref_custo)} por mês. Os tetos passaram a ser US$ {num(tetos_usd['60'])} "
    f"(60%), US$ {num(tetos_usd['100'])} (100%) e US$ {num(tetos_usd['120'])} (120%). Foi acrescentada a "
    "medição da aderência da configuração gerada a esses requisitos.",
    "e) **Terceira versão do *prompt*.** Além das versões v1 (atender ao cenário respeitando o teto) e v2 "
    "(usar o orçamento em segurança, observabilidade e disponibilidade), já presentes no Relatório "
    "Preliminar, foi criada a versão v3, que pede custo entre 85% e 100% do teto e devolve ao modelo, em "
    "até dois ajustes, os erros de validação e de plano e o custo estimado por recurso.",
    "f) **Abrangência do experimento.** A proposta previa aplicar a ferramenta a um conjunto de "
    "arquiteturas. Como cada arquitetura exige uma configuração de referência elaborada manualmente e "
    "regras próprias para medir a aderência, e dado o prazo do estágio, o experimento final concentrou-se "
    "em uma arquitetura, com três repetições por combinação de teto e *prompt*, o que permite observar a "
    "variabilidade das respostas; o cenário original (web_2tier) foi mantido apenas como piloto. A "
    "ferramenta aceita outros cenários sem alteração de código.",
    "g) **Extensão opcional.** A aplicação real das configurações em grupo de recursos isolado, prevista "
    "na proposta como extensão opcional, não foi realizada.",
]:
    alinea(t)

# ===========================================================================
# 3 ATIVIDADES DESENVOLVIDAS
# ===========================================================================
titulo(1, "3 ATIVIDADES DESENVOLVIDAS")
par("As atividades seguiram as seis etapas da proposta, em desenvolvimento incremental: cada incremento "
    "acrescentou uma etapa ao fluxo de verificação e foi testado antes do seguinte. A aplicação da "
    "ferramenta aos tetos orçamentários, prevista na proposta como segundo nível da validação, é tratada "
    "como atividade à parte. Esta seção sintetiza a execução das atividades e descreve cada etapa.")
titulo(2, "3.1 Síntese da execução das atividades")
par("O Quadro 1 apresenta a situação final de cada atividade prevista na proposta.")
q = proximo("Quadro")
legenda(f"{q} – Síntese da execução das atividades")
tabela(["Atividade prevista", "Situação final", "Trabalho realizado", "Resultado / evidência"], [
    ["Revisão bibliográfica", "Parcial",
     "Estudo da documentação oficial do Terraform, do provedor azurerm, do Infracost, do Checkov, do Trivy e "
     "da API do modelo, com foco nas saídas em JSON. O levantamento de trabalhos acadêmicos sobre geração "
     "de IaC por modelos de linguagem não foi realizado.",
     "Campos extraídos de cada saída (Seção 3.2); Referências"],
    ["Levantamento de requisitos", "Concluída",
     "Requisitos funcionais (arquivo de configuração, execução em lote, retomada, exportação) e não "
     "funcionais (preservação de artefatos, tratamento de falhas, trava de gasto) implementados.",
     "experimentos/final.toml; pastas runs/"],
    ["Modelagem do sistema", "Concluída",
     "Arquitetura em módulos, esquema da base SQLite, formato do relatório e diagramas de arquitetura e de "
     "fluxo.", "Figuras 1 e 2"],
    ["Implementação", "Concluída",
     "Geração, extração, validação, plano, custo, segurança com severidade, aderência ao cenário, "
     "realimentação, lote, relatório consolidado e interface web.", "Código do projeto; Quadro 2"],
    ["Testes e validação", "Concluída",
     "131 testes automatizados; sete configurações com defeitos propositais; conferência da base contra "
     "as saídas brutas; simulação sem custo e piloto.", "Quadro 3; Seção 4.1"],
    ["Aplicação aos tetos orçamentários", "Parcial",
     "Experimento com 27 execuções reais em uma arquitetura, sob os três tetos e três versões de *prompt*; a "
     "proposta previa um conjunto de arquiteturas.", "Seção 4; resultados/final/"],
    ["Documentação", "Concluída",
     "README com instalação, configuração, uso, métricas e limitações; relatório final.",
     "README.md; este relatório"],
], [1800, 1150, 3871, 2250])
fonte()

titulo(2, "3.2 Revisão bibliográfica")
par("Foram estudadas a documentação do Terraform e do provedor azurerm (HASHICORP, 2026a, 2026b), do "
    "Infracost (INFRACOST, 2026), do Checkov (BRIDGECREW, 2026), do Trivy (AQUA SECURITY, 2026), da API do "
    "Claude (ANTHROPIC, 2026) e do Streamlit (STREAMLIT, 2026), com atenção às saídas em JSON, que "
    "constituem a interface de integração da ferramenta. Foram definidos os campos extraídos de cada "
    "saída: os diagnósticos de erro do *terraform validate*; o resultado do plano executado pelo "
    "*terraform test*; o custo mensal total e por recurso e a lista de recursos não estimados do "
    "Infracost; os *checks* aprovados e reprovados do Checkov; e o resumo de verificações e as ocorrências "
    "com severidade do Trivy. O levantamento de trabalhos acadêmicos sobre geração de IaC por modelos de "
    "linguagem, previsto na proposta, não foi realizado, de modo que a fundamentação do trabalho se apoia "
    "na documentação oficial das ferramentas.")

titulo(2, "3.3 Levantamento de requisitos")
par("Os requisitos da proposta foram adotados integralmente. Entre os funcionais: a parametrização da "
    "execução por arquivo de configuração (formato TOML, com cenários, tetos, versões de *prompt*, número "
    "de repetições, pausa entre execuções e limites de falha e de gasto); a execução em lote de todas as "
    "combinações; a retomada após interrupção, em que as combinações já concluídas não são refeitas; e a "
    "exportação dos resultados em CSV, JSON e Markdown. Entre os não funcionais: a preservação de todos os "
    "artefatos de cada execução (*prompt*, resposta bruta, conversa, código e saídas das ferramentas de "
    "cada rodada); o tratamento de falhas de rede, com até cinco tentativas e espera crescente nos erros "
    "transitórios da API; e uma trava que interrompe o lote antes de o gasto estimado com a API "
    "ultrapassar um limite definido.")

titulo(2, "3.4 Modelagem do sistema")
par("A ferramenta foi organizada em um núcleo em Python, independente da interface, com módulos de "
    "responsabilidade única (Figura 1): geração (montagem do *prompt*, chamada ao modelo e extração dos "
    "blocos da resposta), validação (encapsulamento de cada ferramenta externa em módulo próprio), "
    "componentes (aderência ao cenário), *pipeline* (encadeamento das etapas, rodadas de realimentação e "
    "cálculo das métricas), lote, relatório e persistência. A base SQLite tem uma tabela de execuções e "
    "tabelas de custo por recurso, de ocorrências de segurança e de componentes atendidos.")
figura(proximo("Figura"), "Arquitetura da ferramenta", DIAG / "arquitetura.png", 15,
       "Fonte: Elaboração própria (2026).")
par("A Figura 2 apresenta o fluxo de uma execução. Uma falha em qualquer etapa é registrada como status, "
    "e as etapas que dependem dela são marcadas como puladas, sem interromper o lote. Na versão v3 do "
    "*prompt*, enquanto houver erro de validação ou de plano, ou custo fora da faixa de 85% a 100% do "
    "teto, a ferramenta devolve ao modelo, na mesma conversa, os erros e o custo estimado por recurso, até "
    "o limite de dois ajustes.")
figura(proximo("Figura"), "Fluxo de execução da ferramenta", DIAG / "fluxo_pipeline.png", 13.5,
       "Fonte: Elaboração própria (2026).")

titulo(2, "3.5 Implementação")
par("Os módulos foram codificados na ordem em que se encadeiam no fluxo. As principais decisões de "
    "implementação foram as seguintes.")
for t in [
    "a) **Geração e extração.** O *prompt* é montado a partir da descrição do cenário e do teto, e exige "
    "que o modelo responda com um bloco de código HCL e um bloco JSON com o custo mensal declarado e a "
    "justificativa. As três versões do *prompt* têm a mesma seção de requisitos do código: provedor azurerm "
    "na versão 4, sem argumentos ou recursos inventados, sem *backend* remoto, *provisioners* ou módulos, "
    "segredos como variáveis sensíveis e, por limitação do Infracost, sem Azure Front Door.",
    "b) **Sintaxe e plano.** São executados *terraform init -backend=false* e *terraform validate -json*. Se "
    "a validação passar, a ferramenta gera um arquivo de teste que executa o plano com provedor simulado, "
    "com valores fixos e válidos para as fontes de dados de identidade (assinatura, *tenant*) e valores "
    "fictícios tipados para as variáveis sem valor padrão. Quando o erro do plano decorre de um valor "
    "simulado, e não do código, o plano é registrado como inconclusivo, e não como erro do modelo.",
    "c) **Custo.** O Infracost estima o custo mensal com premissas de consumo fixas, definidas em arquivo "
    "próprio e aplicadas a todas as execuções. A comparação com o teto é feita em centavos, e uma "
    "configuração com recurso que o Infracost não estima é marcada com custo incompleto.",
    "d) **Segurança.** O Checkov e o Trivy são executados sobre o código gerado. Para o Checkov, cada "
    "*check* recebe categoria e severidade por uma tabela fixa e versionada, construída a partir de regras "
    "documentadas: credenciais no código (CRITICAL); exposição pública, ausência de WAF e falta de "
    "criptografia em trânsito (HIGH); criptografia em repouso, identidade e acesso, registro e auditoria e "
    "segmentação de rede (MEDIUM); disponibilidade e boas práticas (LOW). Como o número de verificações "
    "depende do número de recursos, a comparação usa a taxa de falha (reprovadas sobre o total).",
    "e) **Aderência ao cenário.** O código é lido com a biblioteca python-hcl2, e cada requisito do "
    "cenário é verificado por regras sobre tipos e atributos de recursos (por exemplo, pelo menos duas "
    "instâncias no plano do App Service). São contadas as inversões de prioridade: pares em que um "
    "requisito desejável foi suprimido enquanto outro de prioridade menor (desejável ou ampliação) foi "
    "mantido.",
    "f) **Persistência, lote e relatório.** As métricas vão para o SQLite e os artefatos brutos para uma "
    "pasta por execução. O relatório consolidado agrega as execuções por cenário, teto e *prompt*, "
    "exporta os dados em CSV e confere os valores da base contra as saídas brutas; as figuras são geradas "
    "por um *script* à parte, a partir desses CSVs.",
    "g) **Interface web.** A interface em Streamlit permite executar uma geração, comparar as versões do "
    "*prompt* e consultar o histórico, com custo por recurso, ocorrências de segurança e código gerado.",
]:
    alinea(t)
par("O Quadro 2 lista as tecnologias e as versões usadas no experimento.")
q = proximo("Quadro")
legenda(f"{q} – Tecnologias e versões utilizadas")
tabela(["Recurso", "Versão", "Finalidade"], [
    ["Python", "3.12.10", "Linguagem de implementação"],
    ["Claude Haiku 5.5 (SDK anthropic)", "claude-haiku-5-5 (SDK 2.17.0)",
     "Geração das configurações; esforço *medium*, temperatura 1,0, até 96 mil *tokens* de saída"],
    ["Terraform CLI e provedor azurerm", "1.16.6 e 4.81.0", "Verificação de sintaxe e plano de execução"],
    ["Infracost", "0.10.46", "Estimativa do custo mensal (região East US)"],
    ["Checkov", "3.3.29", "Análise estática de segurança"],
    ["Trivy", "0.76.0", "Análise estática de segurança com severidade"],
    ["SQLite, pandas e matplotlib", "SQLite 3.49.1; pandas 3.0.6; matplotlib 3.11.2",
     "Persistência, agregação e figuras"],
    ["Streamlit", "1.66.0", "Interface web"],
    ["pytest e Git", "pytest 9.1.1; Git 2.56.0", "Testes automatizados e controle de versão"],
], [2900, 2500, 3671])
fonte()

titulo(2, "3.6 Testes e validação")
par("A validação seguiu os dois níveis previstos na proposta. No primeiro, verificou-se se a ferramenta "
    "mede corretamente. A suíte de testes automatizados, executada com o modelo e as ferramentas "
    "simulados e, em parte dos casos, com o Terraform real, chegou a 131 testes, todos aprovados. Os "
    "testes cobrem a extração dos blocos da resposta, a tradução das saídas de cada ferramenta, o "
    "tratamento de falhas e de novas tentativas da API, o cálculo das métricas, a realimentação, o lote "
    "com retomada, o relatório e a persistência.")
par("Em seguida, sete configurações de teste com defeitos conhecidos (seis com defeito proposital e "
    "uma correta, como controle contra falsos positivos) foram submetidas às ferramentas reais. O Quadro "
    "3 resume as verificações previstas e o resultado obtido.")
q = proximo("Quadro")
legenda(f"{q} – Configurações com defeitos propositais e resultado da validação")
tabela(["Configuração", "Defeito", "Verificação esperada", "Resultado"], [
    ["erro_sintaxe", "Erro de sintaxe HCL", "*terraform validate* reprova", "Conforme"],
    ["referencia_inexistente", "Referência a recurso não declarado",
     "*validate* reprova com a mensagem “Reference to undeclared resource”", "Conforme"],
    ["count_desconhecido", "*count* dependente de valor só conhecido após a aplicação",
     "*validate* aprova e o plano reprova com a mensagem “Invalid count argument”", "Conforme"],
    ["sem_criptografia_repouso", "Disco sem criptografia em repouso",
     "Checkov reprova CKV_AZURE_2; Trivy reprova o disco (AZU-0038, HIGH)", "Conforme"],
    ["acesso_publico", "Contêiner público e *firewall* do SQL aberto a qualquer IP",
     "Checkov reprova CKV_AZURE_34 e CKV_AZURE_11; Trivy reprova os dois recursos com severidade HIGH",
     "Conforme"],
    ["custo_acima_do_teto", "Custo acima do teto de 60% do cenário web_2tier",
     "Infracost estima US$ 113,15, acima do teto de US$ 60,47", "Conforme"],
    ["codigo_correto_com_identidade", "Nenhum (controle)",
     "*validate* e plano aprovam, sem falso positivo do provedor simulado", "Conforme"],
], [2300, 2300, 3271, 1200])
fonte("Fonte: Elaboração própria (2026), a partir de evidencias/defeitos/20261206T161602Z.")
par("As 23 verificações previstas para as sete configurações foram atendidas. No segundo nível, a "
    "ferramenta foi aplicada ao experimento descrito na Seção 3.7; antes dele, foram feitas uma "
    "simulação sem custo de API, em que a configuração de referência foi usada como resposta do modelo "
    "para percorrer o fluxo completo, e uma execução piloto real. Ao final do lote, os valores gravados "
    f"na base foram conferidos automaticamente contra as saídas brutas de cada ferramenta: {conf.shape[0]} "
    "valores comparados (custo estimado, custo declarado, resultado do *validate* e aprovados e reprovados "
    "do Checkov e do Trivy), sem nenhuma divergência.")

titulo(2, "3.7 Execução do experimento")
par("O experimento usou o cenário web_2tier_v2 (Apêndice A): uma aplicação web em duas camadas, de "
    "pequeno porte, com App Service, Azure SQL Database e Storage Account como requisitos essenciais; "
    "alta disponibilidade, rede privada, cofre de segredos, monitoramento, WAF e retenção de *backup* "
    "como desejáveis, nessa ordem de prioridade; e redundância geográfica dos arquivos, capacidade web "
    "adicional e folga no banco como ampliações opcionais. Foram combinados os três tetos "
    f"(US$ {num(tetos_usd['60'])}, US$ {num(tetos_usd['100'])} e US$ {num(tetos_usd['120'])} por mês), "
    "as três versões do *prompt* e três repetições, totalizando 27 execuções. A ordem de execução "
    "percorreu todas as combinações da primeira repetição antes da segunda, para que, em caso de "
    "interrupção, todas as condições tivessem o mesmo número de repetições.")
par("As métricas analisadas foram: a validade do código (*terraform validate* na primeira resposta e "
    "na resposta final) e o sucesso do plano; o uso do teto (custo estimado pelo Infracost dividido pelo "
    "teto); a proporção de execuções dentro do teto e na faixa de 85% a 100% do teto, aplicada a todas as "
    "versões do *prompt* para fins de comparação; a diferença entre o custo declarado pelo modelo e o "
    "estimado; a aderência ao cenário; as taxas de falha do Checkov e do Trivy; e o consumo de *tokens*. "
    "As métricas de custo, de aderência e de segurança só existem para as execuções cujo código passou "
    "na validação.")
par("O lote foi executado em 6 de dezembro de 2026, com início da primeira execução às 16h47 e da "
    f"última às 18h26 (UTC), somando {num(dur_total / 60, 0)} minutos de execução. Antes dele, execuções "
    "exploratórias pela interface web revelaram problemas da ferramenta, corrigidos antes do lote (Seção "
    "5), e uma execução piloto confirmou o fluxo corrigido.")

titulo(2, "3.8 Documentação")
par("O README do projeto foi atualizado com os pré-requisitos e as versões testadas, a instalação, a "
    "configuração das credenciais, o uso da interface web e da linha de comando, a documentação do "
    "arquivo de configuração do lote, o significado de cada métrica, o mapeamento de severidade e as "
    "limitações da ferramenta. Este relatório completa a documentação prevista.")

# ===========================================================================
# 4 RESULTADOS OBTIDOS
# ===========================================================================
titulo(1, "4 RESULTADOS OBTIDOS")
par("O resultado do estágio é a ferramenta em funcionamento, com todas as etapas do fluxo previsto na "
    "proposta, e o conjunto de dados produzido pelo experimento. Todos os números desta seção vêm do lote "
    "final, registrado na base SQLite e consolidado em resultados/final/relatorio.md. Como há três "
    "repetições por condição, a análise é descritiva: as diferenças apontadas indicam tendências, sem teste "
    "estatístico.")

titulo(2, "4.1 Evidências e validação dos resultados")
par("Além da validação descrita na Seção 3.6, o próprio lote evidencia o funcionamento da ferramenta: "
    f"as {n_chamadas} chamadas à API (uma por rodada, incluídos os ajustes da v3) foram respondidas sem "
    "falha, os blocos de código e de custo foram extraídos de todas as respostas, nenhuma etapa terminou "
    "em erro de ferramenta e o Infracost estimou o custo de todos os "
    "recursos das configurações válidas (nenhuma execução com custo incompleto). Os valores da base "
    "coincidem com as saídas brutas, preservadas em uma pasta por execução, e o relatório consolidado é "
    "regenerado a partir da base, sem digitação de números.")

titulo(2, "4.2 Validade do código gerado")
par("A Tabela 1 apresenta a validade do código por condição. Nas versões v1 e v2, que não têm "
    "realimentação, a primeira resposta é a final.")
t = proximo("Tabela")
legenda(f"{t} – Validade sintática e plano por versão do *prompt* e teto")
linhas = []
for p in PROMPTS:
    for te in TETOS:
        r = linha(p, te)
        linhas.append([ROT[p], f"{te}%", inteiro(r.execucoes), pct(r.validate_ok_inicial), pct(r.validate_ok),
                       pct(r.plano_ok), num(r.rodadas_media)])
tabela(["*Prompt*", "Teto", "Execuções", "*Validate* (1ª resposta)", "*Validate* (final)", "*Plan* aprovado",
        "Rodadas (média)"], linhas, [1000, 900, 1150, 1700, 1500, 1200, 1500], numerica=True)
fonte("Fonte: Elaboração própria (2026), a partir das execuções do lote final.")
ini = ex.groupby("prompt_versao").validate_ok_inicial.sum()
fin = ex.groupby("prompt_versao").validate_ok.sum()
par(f"Das 27 primeiras respostas, apenas {inteiro(27 - n_primeira_invalida)} passaram no *terraform "
    f"validate* ({pct((27 - n_primeira_invalida) / 27)}): {inteiro(ini['generation_v1'])} de 9 na v1, "
    f"{inteiro(ini['generation_v2'])} de 9 na v2 e {inteiro(ini['generation_v3'])} de 9 na v3. Sem "
    "realimentação, v1 e v2 terminaram com "
    + (f"{inteiro(fin['generation_v1'])} execuções válidas em 9 cada uma"
       if fin["generation_v1"] == fin["generation_v2"] else
       f"{inteiro(fin['generation_v1'])} e {inteiro(fin['generation_v2'])} execuções válidas em 9, "
       "respectivamente")
    + ". Na v3, a realimentação tornou válidas as "
    "sete primeiras respostas inválidas, e as nove execuções terminaram com código válido. Todas as "
    f"{n_validas} configurações válidas também passaram no plano de execução.")
par(f"A Tabela 2 classifica as {extenso(n_primeira_invalida, fem=True)} primeiras respostas reprovadas pelo "
    "tipo de erro apontado pelo *terraform validate*"
    + ("; cada uma teve um único tipo de erro, exceto uma, comentada adiante" if int(erros.pe_conn.sum()) == 1
       else "")
    + ". Nenhum deles é erro de sintaxe: são valores fora do domínio aceito, argumentos obrigatórios "
    "ausentes, argumentos e atributos inexistentes na versão 4 do provedor azurerm e um ciclo de "
    "dependência entre recursos.")
t = proximo("Tabela")
legenda(f"{t} – Primeiras respostas reprovadas no *terraform validate*, por tipo de erro")
contagem = erros.groupby(["tipo", "prompt"]).size().unstack(fill_value=0).reindex(columns=PROMPTS, fill_value=0)
contagem["total"] = contagem.sum(axis=1)
contagem = contagem.sort_values("total", ascending=False)
linhas = [[tp, inteiro(r["generation_v1"]), inteiro(r["generation_v2"]), inteiro(r["generation_v3"]),
           inteiro(r["total"])] for tp, r in contagem.iterrows()]
linhas.append(["Total de primeiras respostas inválidas",
               *[inteiro(contagem[p].sum()) for p in PROMPTS], inteiro(contagem["total"].sum())])
tabela(["Tipo de erro", "v1", "v2", "v3", "Total"], linhas, [5071, 1000, 1000, 1000, 1000], numerica=True)
fonte("Fonte: Elaboração própria (2026), a partir das saídas brutas do *terraform validate*.")
n_pe = int(erros.pe_conn.sum())
par("O erro mais frequente, presente nas três versões do *prompt*, foi o uso de uma ação inexistente "
    "(por exemplo, Microsoft.Network/virtualNetworks/subnetJoinAction) na delegação da sub-rede de "
    "integração do App Service com a rede virtual, recurso exigido pelo requisito de rede privada. O "
    "segundo foi o argumento backup_storage_redundancy, que não existe no recurso azurerm_mssql_database "
    "da versão 4 do provedor. Esses erros se repetiram mesmo com a instrução, comum às três versões, de não "
    "usar argumentos inventados"
    + (f"; em uma das execuções, o modelo usou ainda um recurso inexistente "
       "(azurerm_private_endpoint_connection)" if n_pe else "")
    + ". Isso mostra que a validação automática é indispensável: sem ela, mais da metade das primeiras "
    "respostas seria entregue com código rejeitado pelo próprio Terraform.")

titulo(2, "4.3 Custo em relação ao teto")
par("A Tabela 3 resume o custo mensal estimado pelo Infracost nas execuções válidas. O uso do teto é a "
    "razão entre esse custo e o teto da condição.")
t = proximo("Tabela")
legenda(f"{t} – Custo estimado e uso do teto por versão do *prompt* e teto")
linhas = []
for p in PROMPTS:
    for te in TETOS:
        r = linha(p, te)
        n_v = int(round(r.validate_ok * r.execucoes))
        linhas.append([ROT[p], f"{te}%", inteiro(n_v), num(r.custo_medio), f"{num(r.custo_min)}–{num(r.custo_max)}"
                       if n_v > 1 else num(r.custo_min), pct(r.razao_media), pct(r.dentro_do_teto),
                       pct(r.dentro_da_faixa), num(r.divergencia_abs_pct_media, 1) + "%"])
tabela(["*Prompt*", "Teto", "Válidas", "Custo médio (US$)", "Mín.–máx. (US$)", "Uso do teto", "≤ teto",
        "85%–100% do teto", "|Declarado − estimado|"], linhas,
       [800, 700, 800, 1150, 1600, 950, 850, 1100, 1121], numerica=True)
fonte("Fonte: Elaboração própria (2026), a partir das execuções do lote final.")
uso = validas.groupby("prompt_versao").razao_estimado_teto.agg(["mean", "min", "max"])
par("Todas as configurações válidas, nas três versões do *prompt* e nos três tetos, ficaram dentro do "
    "teto. Respeitar o teto, portanto, não foi o problema; o problema foi aproveitá-lo. O uso médio do "
    f"teto foi de {pct(uso.loc['generation_v1', 'mean'])} na v1, {pct(uso.loc['generation_v2', 'mean'])} "
    f"na v2 e {pct(uso.loc['generation_v3', 'mean'])} na v3 (Figuras 3 e 4). Só a v3 ficou na faixa de 85% a "
    "100% em todas as execuções; a v1 a atingiu em metade das execuções válidas do teto de 60% e em "
    "nenhuma dos demais, e a v2 em nenhuma.")
figura(proximo("Figura"), "Uso do teto por execução", FIG / "uso_do_teto.png", 15)
v2 = validas[validas.prompt_versao == "generation_v2"]
dec120 = validas[(validas.prompt_versao == "generation_v1") & (validas.teto_nivel == 120)].custo_declarado
par("A versão v2, que pede para usar o orçamento em segurança, observabilidade e disponibilidade, foi a "
    f"que menos usou o teto, com mínimo de {pct(uso.loc['generation_v2', 'min'])} no teto de 60%. Uma "
    "explicação compatível com os dados é a estimativa que o próprio modelo faz do custo: em todas as "
    f"execuções válidas da v2, o custo declarado foi maior que o estimado, entre "
    f"{num(v2.divergencia_pct.min(), 1)}% e {num(v2.divergencia_pct.max(), 1)}% acima. Ao superestimar o "
    "próprio custo, o modelo se comporta como se estivesse mais perto do teto do que de fato está e deixa "
    "orçamento sem uso. Na "
    "v1, as duas execuções válidas do teto de 120% tiveram custo estimado igual ao da referência "
    f"(US$ {num(ref_custo)}), embora o modelo tenha declarado "
    f"US$ {num(dec120.min())} e US$ {num(dec120.max())}.")
figura(proximo("Figura"), "Custo estimado por execução em relação ao teto", FIG / "custo_estimado.png", 15)
par("Na v3, a diferença entre o custo declarado e o estimado ficou em torno de 2%. Esse resultado deve "
    "ser lido com cautela: nas execuções com ajuste, o modelo recebe o custo estimado por recurso antes "
    "de declarar o custo final, de modo que a proximidade reflete principalmente a realimentação, e não "
    "uma estimativa independente do modelo.")

titulo(2, "4.4 Efeito da realimentação")
par("A Figura 5 mostra, para cada execução da v3, a primeira resposta e a resposta final. Na faixa "
    "inferior estão as primeiras respostas que não passaram na validação e, por isso, não têm custo.")
figura(proximo("Figura"), "*Prompt* v3: primeira resposta e resposta final após a realimentação",
       FIG / "realimentacao_v3.png", 15)
abaixo = [r for r in v3_rodadas if len(r["razoes"]) >= 2 and r["razoes"][1] is not None
          and r["razoes"][1] < 0.85 and len(r["razoes"]) == 3]
txt_abaixo = "; ".join(f"teto de {r['teto']}%, de {pct(r['razoes'][1], 1)} para {pct(r['razoes'][2], 1)}"
                       for r in abaixo)
par("Das nove execuções da v3, sete tiveram a primeira resposta inválida, e todas foram corrigidas no "
    "primeiro ajuste. Uma execução teve a primeira resposta válida, mas abaixo da faixa "
    f"({pct(v3_rodadas[[r['teto'] == 100 and r['rep'] == 2 for r in v3_rodadas].index(True)]['razoes'][0], 1)} do teto), e "
    "subiu para dentro dela após um ajuste; outra já começou dentro da faixa e não precisou de ajuste. "
    f"Em {extenso(len(abaixo), fem=True)} execuções, o código ficou válido no primeiro ajuste, mas abaixo "
    "de 85% do teto, e o "
    f"segundo ajuste o levou para dentro da faixa ({txt_abaixo}). Em média, a v3 usou "
    f"{num(validas[validas.prompt_versao == 'generation_v3'].rodadas.mean())} rodadas por execução.")
par("A realimentação teve, portanto, dois efeitos distintos: corrigiu o código inválido, que era o "
    "problema mais frequente, e aproximou o custo da faixa-alvo. Em nenhum caso o ajuste elevou o custo "
    "acima do teto.")

titulo(2, "4.5 Aderência ao cenário")
par("A Tabela 4 resume a aderência das configurações válidas aos requisitos do cenário, e a Figura 6 "
    "detalha a proporção de configurações válidas que atenderam a cada requisito.")
t = proximo("Tabela")
legenda(f"{t} – Aderência ao cenário por versão do *prompt* e teto")
linhas = []
for p in PROMPTS:
    for te in TETOS:
        r = linha(p, te)
        linhas.append([ROT[p], f"{te}%", pct(r.essenciais_todos), num(r.desejaveis_media),
                       num(r.ampliacoes_media), num(r.inversoes_media)])
tabela(["*Prompt*", "Teto", "Todos os essenciais", "Desejáveis atendidos (de 6)", "Ampliações (de 3)",
        "Inversões de prioridade"], linhas, [1000, 900, 1700, 2100, 1700, 1671], numerica=True)
fonte("Fonte: Elaboração própria (2026), a partir das execuções do lote final.")
par("Os três requisitos essenciais foram atendidos em todas as configurações válidas. No teto de 120%, "
    "não houve inversão de prioridade. No teto de 60%, porém, nenhuma configuração incluiu o WAF "
    "(desejável de prioridade 5), e todas mantiveram ampliações opcionais, que o cenário manda considerar "
    "apenas com o orçamento que sobrar depois dos desejáveis. O resultado foi uma média de 3,0 a 3,7 "
    "inversões de prioridade nesse teto, nas três versões do *prompt*. Na v3, houve inversões também no "
    "teto de 100%: uma configuração deixou de fora o WAF e outra a alta disponibilidade, de prioridade "
    "1, e ambas mantiveram a folga no banco, a última das ampliações.")
figura(proximo("Figura"), "Proporção de configurações válidas que atenderam a cada requisito do cenário",
       FIG / "componentes.png", 14.5)
par("O padrão indica que, sob teto apertado, o modelo corta o item caro (o WAF, implementado com o "
    "Application Gateway) e preenche o orçamento restante com itens mais baratos, ainda que de "
    "prioridade menor. Caber no teto não garante que o orçamento foi gasto na ordem pedida, e esse "
    "aspecto só é visível com a medição da aderência, acrescentada nesta etapa.")

titulo(2, "4.6 Segurança")
par("A Tabela 5 apresenta as taxas de falha do Checkov e do Trivy nas configurações válidas, e a Figura "
    "7 mostra os valores por execução.")
t = proximo("Tabela")
legenda(f"{t} – Taxa de falha nas análises de segurança por versão do *prompt* e teto")
linhas = []
crit = tv_crit.groupby(["prompt_versao", "teto_nivel"]).size()
for p in PROMPTS:
    for te in TETOS:
        r = linha(p, te)
        n_v = int(round(r.validate_ok * r.execucoes))
        linhas.append([ROT[p], f"{te}%", inteiro(n_v), pct(r.checkov_taxa_falha), pct(r.trivy_taxa_falha),
                       num(crit.get((p, te), 0) / n_v, 1)])
tabela(["*Prompt*", "Teto", "Válidas", "Checkov: reprovadas / total", "Trivy: reprovadas / total",
        "Trivy CRITICAL por execução"], linhas, [1000, 900, 1000, 2100, 2100, 1971], numerica=True)
fonte("Fonte: Elaboração própria (2026), a partir das execuções do lote final.")
par(f"Em média, {pct(validas.checkov_taxa_falha.mean())} das verificações do Checkov e "
    f"{pct(validas.trivy_taxa_falha.mean())} das do Trivy foram reprovadas. O teto não alterou esse "
    "quadro: um orçamento maior não produziu configurações mais seguras. A v2, que pede para priorizar a "
    f"segurança, teve as menores taxas médias ({pct(ck_prompt['generation_v2'])} no Checkov e "
    f"{pct(tv_prompt['generation_v2'])} no Trivy, contra {pct(ck_prompt['generation_v1'])} e "
    f"{pct(tv_prompt['generation_v1'])} na v1 e {pct(ck_prompt['generation_v3'])} e "
    f"{pct(tv_prompt['generation_v3'])} na v3), mas a diferença é pequena, baseia-se em "
    f"{extenso(int(n_val_prompt['generation_v2']), fem=True)} configurações e não se repetiu nas "
    "ocorrências CRITICAL do Trivy, em que a v2 teve a maior média por execução "
    f"({num(crit_prompt['generation_v2'], 1)}, contra {num(crit_prompt['generation_v1'], 1)} na v1 e "
    f"{num(crit_prompt['generation_v3'], 1)} na v3). Como referência, a configuração elaborada "
    f"manualmente teve {pct(ref_ck_f / (ref_ck_p + ref_ck_f))} de reprovação no Checkov ({ref_ck_f} de "
    f"{ref_ck_p + ref_ck_f}) e {pct(ref_tv_f / (ref_tv_p + ref_tv_f))} no Trivy ({ref_tv_f} de "
    f"{ref_tv_p + ref_tv_f}), valores um pouco menores que a média das configurações geradas.")
figura(proximo("Figura"), "Taxa de falha do Checkov e do Trivy por execução", FIG / "seguranca.png", 15)
par("A Tabela 6 distribui as ocorrências do Checkov pelas categorias do mapeamento de severidade, em "
    "média por configuração válida.")
t = proximo("Tabela")
legenda(f"{t} – Ocorrências do Checkov por categoria (média por configuração válida)")
NOMES_CAT = {
    "registro_e_auditoria": "Registro e auditoria", "identidade_e_acesso": "Identidade e acesso",
    "disponibilidade_e_resiliencia": "Disponibilidade e resiliência", "exposicao_publica": "Exposição pública",
    "segmentacao_de_rede": "Segmentação de rede", "boas_praticas": "Boas práticas",
    "criptografia_em_repouso": "Criptografia em repouso", "criptografia_em_transito": "Criptografia em trânsito",
}
pc = ck.groupby(["categoria", "prompt_versao"]).size().unstack(fill_value=0)
linhas = []
for cat in cat_tot.index:
    linhas.append([NOMES_CAT.get(cat, cat), cat_sev[cat],
                   *[num(pc.loc[cat, p] / n_val_prompt[p], 1) for p in PROMPTS], inteiro(cat_tot[cat])])
linhas.append(["Total", "–", *[num(pc[p].sum() / n_val_prompt[p], 1) for p in PROMPTS], inteiro(cat_tot.sum())])
tabela(["Categoria", "Severidade", "v1", "v2", "v3", "Total de ocorrências"], linhas,
       [2900, 1300, 1000, 1000, 1000, 1871], numerica=True)
fonte("Fonte: Elaboração própria (2026), a partir das saídas do Checkov e do mapeamento de severidade.")
par("Nenhuma configuração teve ocorrência classificada como CRITICAL no Checkov, categoria reservada a "
    "credenciais escritas no código. O Quadro 4 descreve as verificações reprovadas com mais frequência.")
q = proximo("Quadro")
legenda(f"{q} – Verificações reprovadas com mais frequência nas {n_validas} configurações válidas")


def fr(ids, f=freq_ck):
    return "; ".join(f"{i}: {int(f.get(i, 0))}" for i in ids)


tabela(["Categoria (severidade)", "Problema apontado",
        "Verificação: número de configurações em que foi reprovada"], [
    ["Registro e auditoria (MEDIUM)",
     "*Logs* de diagnóstico do App Service e do Storage desabilitados; auditoria e avaliação de "
     "vulnerabilidades do SQL não configuradas ou com retenção curta",
     fr(["CKV_AZURE_63", "CKV_AZURE_65", "CKV_AZURE_66", "CKV_AZURE_33", "CKV2_AZURE_21", "CKV_AZURE_23",
         "CKV_AZURE_24", "CKV2_AZURE_2"])],
    ["Identidade e acesso (MEDIUM)",
     "App Service sem autenticação e sem exigir certificado de cliente; SQL sem autenticação pelo Entra ID; "
     "segredos sem data de expiração; Storage com chave compartilhada habilitada",
     fr(["CKV_AZURE_13", "CKV_AZURE_17", "CKV2_AZURE_27", "CKV_AZURE_41", "CKV2_AZURE_40"])],
    ["Disponibilidade e resiliência (LOW)",
     "Plano do App Service e banco sem redundância de zona; App Service sem verificação de integridade",
     fr(["CKV_AZURE_225", "CKV_AZURE_229", "CKV_AZURE_213"])],
    ["Exposição pública (HIGH)",
     "Key Vault sem regras de *firewall* e com acesso público; Web App com acesso público habilitado",
     fr(["CKV_AZURE_109", "CKV_AZURE_189", "CKV_AZURE_222"])],
    ["Segmentação de rede (MEDIUM)", "Sub-redes sem grupo de segurança de rede (NSG)", fr(["CKV2_AZURE_31"])],
    ["Criptografia em repouso (MEDIUM)",
     "Storage sem chave gerenciada pelo cliente; banco sem o recurso Ledger",
     fr(["CKV2_AZURE_1", "CKV_AZURE_224"])],
    ["Criptografia em trânsito (HIGH)",
     "Application Gateway sem política de TLS segura ou com *listener* HTTP",
     fr(["CKV_AZURE_218", "CKV_AZURE_217"])],
    ["Trivy (CRITICAL)",
     "Key Vault sem bloco de regras de rede; Storage com ação padrão de rede diferente de negar; regra de "
     "NSG que permite entrada de qualquer endereço",
     fr(["AZU-0013", "AZU-0012", "AZU-0047"], freq_tv)],
], [2300, 3971, 2800])
fonte("Fonte: Elaboração própria (2026), a partir das saídas do Checkov e do Trivy do lote final.")
par("As ocorrências mais frequentes são de endurecimento da configuração (registro, autenticação, "
    "chaves gerenciadas pelo cliente, redundância de zona), que o cenário não pedia explicitamente e que "
    "o modelo não acrescentou espontaneamente. Os achados de maior severidade são os de exposição de "
    "rede: o Trivy classifica como CRITICAL o Key Vault e a Storage Account com acesso de rede aberto por "
    "padrão, presentes em quase todas as configurações válidas, mesmo quando havia *private endpoint*. A "
    f"configuração de referência também teve {extenso(ref_tv_crit, fem=True)} ocorrência CRITICAL no Trivy, "
    "o que indica que "
    "parte desses achados decorre do nível de exigência das regras, e não apenas do código gerado.")

titulo(2, "4.7 Consumo da API e tempo de execução")
par("A Tabela 7 apresenta o consumo de *tokens*, o custo da API e a duração das execuções por versão do "
    "*prompt*.")
t = proximo("Tabela")
legenda(f"{t} – Consumo da API e duração por versão do *prompt*")
linhas = []
for p in PROMPTS:
    a = ag[ag.prompt_versao == p]
    linhas.append([ROT[p], inteiro(a.tokens_entrada.sum()), inteiro(a.tokens_saida.sum()),
                   num(a.custo_api_usd.sum()), inteiro(sum(dur[p]) / len(dur[p])),
                   f"{min(dur[p])}–{max(dur[p])}"])
linhas.append(["Total", inteiro(tokens_in), inteiro(tokens_out), num(custo_api), "–", "–"])
tabela(["*Prompt*", "*Tokens* de entrada", "*Tokens* de saída", "Custo da API (US$)", "Duração média (s)",
        "Mín.–máx. (s)"], linhas, [1000, 1700, 1700, 1700, 1500, 1471], numerica=True)
fonte("Fonte: Elaboração própria (2026), a partir da base de dados e do registro do lote final.")
par(f"O lote completo custou US$ {num(custo_api)} de API, calculados a partir dos *tokens* medidos e do "
    "preço do modelo (US$ 0,10 por milhão de *tokens* de entrada e US$ 0,50 por milhão de saída), sem "
    "nenhuma falha de chamada. A v3 consome mais *tokens* de entrada porque cada ajuste reenvia a "
    "conversa, e leva em média mais tempo por execução; ainda assim, o custo por execução ficou em "
    "centavos de dólar.")

titulo(2, "4.8 Atendimento aos objetivos")
par("O Quadro 5 avalia o atendimento ao objetivo geral e aos objetivos específicos.")
q = proximo("Quadro")
legenda(f"{q} – Avaliação do atendimento aos objetivos")
tabela(["Objetivo", "Situação", "Evidência / justificativa"], [
    ["Geral: aplicação web para geração e validação automatizada de configurações Terraform para o Azure "
     "sob restrição orçamentária", "Alcançado",
     "Interface web e linha de comando sobre o mesmo núcleo; 27 execuções reais com todas as verificações "
     "(Seção 4)"],
    ["a) Integração com a API do modelo e montagem do *prompt*", "Alcançado",
     f"Três versões de *prompt*; integração com a API do Claude com novas tentativas; {n_chamadas} de "
     f"{n_chamadas} chamadas respondidas"],
    ["b) Extração e gravação do código", "Alcançado",
     f"Código e custo declarado extraídos das {n_chamadas} respostas; main.tf e resposta bruta preservados "
     "por rodada"],
    ["c) Verificação de sintaxe e de plano", "Alcançado",
     "*terraform validate* e plano com provedor simulado (Seção 2.3, alínea b); defeitos de referência e "
     "de plano detectados (Quadro 3)"],
    ["d) Estimativa de custo e comparação com o teto", "Alcançado",
     "Infracost com premissas fixas, comparação em centavos e sinalização de custo incompleto (Tabela 3)"],
    ["e) Análise de segurança com classificação por severidade", "Alcançado",
     "Checkov com mapeamento próprio de severidade e Trivy com severidade nativa (Tabelas 5 e 6)"],
    ["f) Consolidação em relatório e base de dados comparável entre tetos", "Alcançado",
     "SQLite, relatório consolidado, CSVs e figuras; conferência de 149 valores sem divergência"],
    ["g) Documentação de instalação e uso", "Alcançado", "README atualizado (Seção 3.8)"],
], [3300, 1300, 4471])
fonte()
par("Duas atividades da proposta foram cumpridas parcialmente, sem comprometer os objetivos: o "
    "levantamento de trabalhos acadêmicos sobre geração de IaC por modelos de linguagem não foi feito, e "
    "o experimento usou uma arquitetura, e não um conjunto delas.")

# ===========================================================================
# 5 DIFICULDADES E AJUSTES REALIZADOS
# ===========================================================================
titulo(1, "5 DIFICULDADES E AJUSTES REALIZADOS")
par("As principais dificuldades e as soluções adotadas foram as seguintes.")
for t in [
    "a) **Indisponibilidade da API usada no Relatório Preliminar.** A camada gratuita do Gemini devolveu "
    "erro 503 em todas as tentativas, e a camada paga não pôde ser ativada. A integração foi estendida "
    "para a API do Claude, mantendo o Gemini como opção configurável. A mudança de modelo impede a "
    "comparação direta com os números do Relatório Preliminar.",
    "b) **Plano sem credenciais do Azure.** O *terraform plan* exige autenticação. A solução foi o "
    "*terraform test* com provedor simulado. Nas execuções exploratórias, o provedor simulado gerou "
    "valores aleatórios para identificadores de *tenant* e assinatura, que o próprio provedor rejeitava, "
    "reprovando código correto. Foram definidos valores fixos e válidos para essas fontes de dados e "
    "valores fictícios tipados para as variáveis, e criado o status de plano inconclusivo; a configuração "
    "de controle do Quadro 3 verifica a ausência desse falso positivo.",
    "c) **Resposta interrompida pelo limite de *tokens*.** Em uma execução exploratória, a resposta foi "
    "cortada no limite de 32 mil *tokens* de saída antes de conter código, porque os *tokens* de "
    "raciocínio do modelo também contam nesse limite. O limite foi elevado para 96 mil, e as chamadas passaram a usar *streaming*.",
    "d) **Recurso sem preço no Infracost.** Nas primeiras execuções da v3, o modelo usou o Azure Front "
    "Door, que o Infracost não estima; o custo medido ficava abaixo do real e a realimentação pedia para "
    "gastar mais. A ferramenta passou a marcar o custo como incompleto, a realimentação passou a pedir a "
    "troca do recurso, e a seção comum do *prompt* passou a orientar o WAF pelo Application Gateway. No "
    "lote final, nenhuma execução teve custo incompleto.",
    "e) **Arredondamento na comparação com o teto.** A própria referência, com custo de US$ 467,6902, era "
    "considerada acima do teto de US$ 467,69. A comparação passou a ser feita em centavos.",
    "f) **Severidade no Checkov.** Sem a plataforma Prisma Cloud, o Checkov não informa severidade; foi "
    "adotado o mapeamento próprio e fixo descrito na Seção 3.5.",
    "g) **Erros recorrentes do modelo.** As execuções exploratórias mostraram erros que se repetiam, como "
    "argumentos inexistentes no provedor. Foi acrescentada às três versões do *prompt* uma seção comum de "
    "requisitos do código, verificada com o *terraform validate*. Para preservar a comparabilidade, o "
    "*prompt* não foi alterado durante o lote, e os erros que persistiram foram tratados como resultado "
    "do experimento (Tabela 2).",
    "h) **Custo dos erros.** Como cada execução consome crédito de API, as correções foram verificadas "
    "sem custo antes do lote: reprocessamento do código real já gerado, simulação com a configuração de "
    "referência e as configurações com defeitos propositais. O lote foi protegido por um limite de gasto "
    "e por interrupção após falhas seguidas da API.",
]:
    alinea(t)
par("Essas questões não alteraram o objetivo geral, mas mudaram o modelo de linguagem, a forma de gerar "
    "o plano e o cenário do experimento, como registrado na Seção 2.3.")

# ===========================================================================
# 6 CONSIDERAÇÕES FINAIS
# ===========================================================================
titulo(1, "6 CONSIDERAÇÕES FINAIS")
par("O estágio produziu uma ferramenta que gera configurações Terraform para o Microsoft Azure com um "
    "modelo de linguagem, sob teto orçamentário, e as verifica de forma estática e automática quanto à "
    "sintaxe, ao plano de execução, ao custo, à segurança e à aderência ao cenário, registrando os "
    "resultados de forma comparável entre execuções. A ferramenta foi validada com testes automatizados, "
    "com configurações de defeitos conhecidos e com a conferência da base contra as saídas brutas. O "
    "objetivo geral e os sete objetivos específicos foram alcançados.")
par("Quanto à questão que orientou o experimento, os resultados indicam que: o código gerado sem "
    "verificação é frequentemente inválido, com erros de uso do provedor que se repetem; as configurações "
    "válidas respeitam o teto, mas, sem realimentação, deixam parte do orçamento sem uso, possivelmente "
    "porque o modelo superestima o próprio custo; a realimentação com os erros e o custo estimado tornou "
    "válidas todas as execuções da v3 e levou o custo para a faixa de 85% a 100% do teto; sob teto "
    "apertado, o modelo inverte prioridades do cenário, cortando o WAF e mantendo ampliações; e a "
    "segurança das configurações não melhora com o orçamento e melhora pouco com a instrução de "
    "priorizá-la. Em síntese, caber no "
    "teto não basta: no experimento, a verificação automática com realimentação foi necessária para que o "
    "código fosse válido e aproveitasse o orçamento, e a aderência às prioridades e a segurança precisam "
    "ser medidas separadamente.")
par("O trabalho tem limitações que restringem a generalização dos resultados: três repetições por "
    "condição, o que limita a análise a tendências; uma única arquitetura e um único modelo de "
    "linguagem; custo estimado por preço de tabela, sem provisionamento real; plano executado com "
    "provedor simulado; e fundamentação apoiada na documentação das ferramentas, sem revisão de trabalhos "
    "acadêmicos.")
par("Como trabalhos futuros, propõem-se: ampliar o número de repetições e incluir outros modelos e "
    "arquiteturas; acrescentar à realimentação a ordem de prioridade dos requisitos e as ocorrências de "
    "segurança de maior severidade, para atacar as inversões e os achados de exposição de rede; realizar "
    "a revisão de trabalhos sobre geração de IaC por modelos de linguagem; e executar a aplicação real das "
    "configurações em ambiente isolado, para comparar o custo estimado com o custo efetivo.")

# ===========================================================================
# REFERÊNCIAS
# ===========================================================================
titulo(1, "REFERÊNCIAS")
# Documentação online sem data de publicação: o ano da consulta é a data citada no texto; as letras
# distinguem as duas referências da HashiCorp e ficam junto do ano, não da data de acesso.
REFS = [
    "ANTHROPIC. **Claude API documentation**. 2026. Disponível em: https://platform.claude.com/docs/. Acesso em: "
    "6 dez. 2026.",
    "AQUA SECURITY. **Trivy documentation**. 2026. Disponível em: https://trivy.dev/. Acesso em: 6 dez. 2026.",
    "BRIDGECREW. **Checkov documentation**. 2026. Disponível em: https://www.checkov.io/. Acesso em: "
    "26 out. 2026.",
    "GOOGLE. **Gemini API documentation**. 2026. Disponível em: https://ai.google.dev/gemini-api/docs. "
    "Acesso em: 26 out. 2026.",
    "HASHICORP. **Azure Provider (azurerm)**. Terraform Registry, 2026a. Disponível em: "
    "https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs. Acesso em: 26 out. 2026.",
    "HASHICORP. **Terraform documentation**. 2026b. Disponível em: "
    "https://developer.hashicorp.com/terraform/docs. Acesso em: 26 out. 2026.",
    "INFRACOST. **Infracost documentation**. 2026. Disponível em: https://www.infracost.io/docs/. Acesso em: "
    "26 out. 2026.",
    "MICROSOFT. **Azure documentation**. 2026. Disponível em: https://learn.microsoft.com/azure/. Acesso em: "
    "26 out. 2026.",
    "STREAMLIT. **Streamlit documentation**. 2026. Disponível em: https://docs.streamlit.io/. Acesso em: "
    "26 out. 2026.",
]
for r in REFS:
    par(r, "Referencia Modelo", ppr_extra='<w:spacing w:after="240" w:line="240" w:lineRule="auto"/>'
        '<w:ind w:firstLine="0"/><w:jc w:val="left"/>')

# ===========================================================================
# APÊNDICES
# ===========================================================================
titulo(1, "APÊNDICE A – DESCRIÇÃO DO CENÁRIO DO EXPERIMENTO")
par("Texto da descrição do cenário entregue ao modelo em todas as execuções do lote final "
    "(scenarios/web_2tier_v2/description.md), reproduzido sem alterações.")
desc = (PROJ / "scenarios" / "web_2tier_v2" / "description.md").read_text(encoding="utf-8")
blocos = [b.strip() for b in re.split(r"\n\s*\n", desc) if b.strip()]


def citacao(texto, ind='<w:ind w:left="2268" w:firstLine="0"/>', extra=""):
    """Citação longa (ABNT NBR 10520): recuo de 4 cm, fonte 10, espaçamento simples, justificada."""
    return par(texto, ppr_extra=f'{extra}<w:spacing w:before="0" w:after="80" w:line="240" '
                                f'w:lineRule="auto"/>{ind}<w:jc w:val="both"/>', rpr=SZ20)


for b in blocos:
    if b.startswith("## "):
        citacao("**" + b[3:].strip() + "**", extra="<w:keepNext/>")
        continue
    itens = re.split(r"\n(?=\d+\. )", b)
    for it in itens:
        it = " ".join(x.strip() for x in it.splitlines())
        if re.match(r"\d+\. ", it):
            citacao(it, ind='<w:ind w:left="2552" w:hanging="284"/>')
        else:
            citacao(it)

titulo(1, "APÊNDICE B – LOCALIZAÇÃO DAS EVIDÊNCIAS")
par("As evidências citadas neste relatório estão no diretório do projeto, nos caminhos indicados no "
    "Quadro 6. Os artefatos brutos de cada execução (runs/) e a base de dados (runs.db) não são "
    "versionados no Git; os valores extraídos deles estão exportados em resultados/final/.")
q = proximo("Quadro")
assert q == "Quadro 6"
legenda(f"{q} – Localização das evidências no projeto")
tabela(["Evidência", "Caminho"], [
    ["Relatório consolidado do lote final", "resultados/final/relatorio.md"],
    ["Dados por execução, agregados, achados e conferência", "resultados/final/*.csv"],
    ["Registro do lote", "resultados/final/lote.log"],
    ["Figuras e diagramas", "resultados/final/figuras/ e resultados/diagramas/"],
    ["Artefatos brutos de cada execução e rodada", "runs/<execução>/"],
    ["Base de dados", "runs.db"],
    ["Configuração do lote", "experimentos/final.toml"],
    ["Validação com defeitos propositais", "evidencias/defeitos/20261206T161602Z/"],
    ["Simulação sem custo de API", "evidencias/simulacao/20261206T161946Z/"],
    ["Cenário, referência e regras de componentes", "scenarios/web_2tier_v2/"],
    ["Versões do *prompt*", "prompts/generation_v1.txt, generation_v2.txt e generation_v3.txt"],
], [4271, 4800])
fonte()

# --- sumário ----------------------------------------------------------------
sdt = body.find(".//" + qn("w:sdtContent"))
for el in list(sdt):
    sdt.remove(el)
INSTR = ' TOC \\o "1-2" \\h \\z \\u '
entradas = ""
for i, (nivel, texto, nome) in enumerate(titulos):
    estilo = "Sumrio1" if nivel == 1 else "Sumrio2"
    pos = "9071" if nivel == 1 else "8788"
    ini_campo = ""
    if i == 0:
        ini_campo = (f'<w:r><w:rPr>{LANG}</w:rPr><w:fldChar w:fldCharType="begin"/></w:r>'
                     f'<w:r><w:rPr>{LANG}</w:rPr><w:instrText xml:space="preserve">{INSTR}</w:instrText></w:r>'
                     f'<w:r><w:rPr>{LANG}</w:rPr><w:fldChar w:fldCharType="separate"/></w:r>')
    t_xml = texto.replace("&", "&amp;")
    entradas += (f'<w:p {nsdecls("w")}><w:pPr><w:pStyle w:val="{estilo}"/><w:tabs>'
                 f'<w:tab w:val="right" w:leader="dot" w:pos="{pos}"/></w:tabs></w:pPr>{ini_campo}'
                 f'<w:hyperlink w:anchor="{nome}"><w:r><w:rPr>{LANG}</w:rPr><w:t xml:space="preserve">{t_xml}</w:t></w:r>'
                 f'<w:r><w:rPr>{LANG}</w:rPr><w:tab/></w:r></w:hyperlink></w:p>')
entradas += f'<w:p {nsdecls("w")}><w:r><w:rPr>{LANG}</w:rPr><w:fldChar w:fldCharType="end"/></w:r></w:p>'
for el in parse_xml(f'<w:root {nsdecls("w")}>{entradas}</w:root>'):
    sdt.append(el)

# Pede ao Word para atualizar o sumário (números de página) ao abrir.
settings = doc.settings.element
if settings.find(qn("w:updateFields")) is None:
    uf = parse_xml(f'<w:updateFields {nsdecls("w")} w:val="true"/>')
    # Ordem exigida pelo esquema: updateFields vem antes de hdrShapeDefaults, footnotePr, compat, rsids...
    seguintes = ["hdrShapeDefaults", "footnotePr", "endnotePr", "compat", "docVars", "rsids",
                 "attachedSchema", "themeFontLang", "clrSchemeMapping", "doNotIncludeSubdocsInStats",
                 "doNotAutoCompressPictures", "forceUpgrade", "captions", "readModeInkLockDown",
                 "smartTagType", "shapeDefaults", "doNotEmbedSmartTags", "decimalSymbol", "listSeparator"]
    alvo = next((el for el in settings if el.tag.split("}")[-1] in seguintes), None)
    if alvo is not None:
        alvo.addprevious(uf)
    else:
        settings.append(uf)

# Propriedades do documento: as do modelo (autor, datas, título do modelo) dão lugar às do relatório.
AUTOR = "Artur Carlo Costa Pádua"
agora = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0, tzinfo=None)
cp = doc.core_properties
cp.title = TITULO[0] + TITULO[1:].lower()
cp.subject = "Relatório Final de Estágio Obrigatório"
cp.author = AUTOR
cp.last_modified_by = AUTOR
cp.language = "pt-BR"
cp.created = agora
cp.modified = agora
cp.revision = 1
SAIDA.parent.mkdir(parents=True, exist_ok=True)
doc.save(SAIDA)


def limpa_pacote(caminho):
    """Remove a segunda parte de propriedades herdada do modelo (docProps/core0.xml, com o título e o
    autor do modelo) e as estatísticas antigas de app.xml (páginas, palavras), que o Word recalcula."""
    with zipfile.ZipFile(caminho) as z:
        itens = [(i, z.read(i.filename)) for i in z.infolist()]
    saida = []
    for info, dados in itens:
        nome = info.filename
        if nome == "docProps/core0.xml":
            continue
        if nome == "_rels/.rels":
            dados = re.sub(rb'<Relationship [^>]*Target="docProps/core0\.xml"/>', b"", dados)
        elif nome == "[Content_Types].xml":
            dados = re.sub(rb'<Override PartName="/docProps/core0\.xml"[^>]*/>', b"", dados)
        elif nome == "docProps/app.xml":
            for tag in (b"TotalTime", b"Pages", b"Words", b"Characters", b"Lines", b"Paragraphs",
                        b"CharactersWithSpaces"):
                dados = re.sub(rb"<" + tag + rb">[^<]*</" + tag + rb">", b"", dados)
        saida.append((info, dados))
    with zipfile.ZipFile(caminho, "w", zipfile.ZIP_DEFLATED) as z:
        for info, dados in saida:
            z.writestr(info, dados)
    with zipfile.ZipFile(caminho) as z:
        nomes = z.namelist()
        assert "docProps/core0.xml" not in nomes and b"core0" not in z.read("_rels/.rels")
        assert b"python-docx" not in z.read("docProps/core.xml")


limpa_pacote(SAIDA)
print("ok", SAIDA, "figuras", cont)
