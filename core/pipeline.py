"""Uma execução completa: gerar -> validar estaticamente -> medir -> persistir.

Usado pela interface (app.py) e pelo lote (core/lote.py). Com prompts que têm
realimentação (config.PROMPT_OPCOES[v]["max_ajustes"] > 0), a ferramenta
devolve à LLM os erros do validate/plano e o custo estimado pelo Infracost e
pede uma configuração corrigida, por até max_ajustes rodadas. Cada rodada fica
em runs/<id>/rodadas/<n>/; a rodada final é copiada para runs/<id>/.
"""
from __future__ import annotations

import json
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import config
from core import componentes, generator, storage, validator
from core.ferramentas import terraform
from core.models import RunResult

MSG_BUDGETS_AUSENTE = (
    "budgets.json não encontrado. Rode primeiro `python compute_reference.py` "
    "para calcular o custo estimado da referência e os tetos."
)
MSG_SEM_HCL = "Pulado: a LLM não gerou bloco hcl."


class BudgetsAusentesError(RuntimeError):
    """budgets.json não existe ou não contém o cenário pedido."""


def load_budgets(path: str | Path | None = None) -> dict | None:
    path = Path(path or config.BUDGETS_PATH)
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def get_teto_usd(budgets: dict | None, cenario: str, nivel: str) -> float:
    if not budgets or cenario not in budgets:
        raise BudgetsAusentesError(MSG_BUDGETS_AUSENTE)
    return float(budgets[cenario]["tetos"][nivel])


def em_centavos(valor: float) -> float:
    return round(valor, 2)


def compute_metrics(custo_declarado: float | None, custo_estimado: float | None,
                    teto_usd: float, incompleto: bool = False) -> dict:
    """Razão, teto, faixa e divergência. Com custo incompleto (recurso que o Infracost
    não estima), o valor medido é só um piso: acima do teto ainda é "fora", mas dentro
    do teto ou da faixa não dá para afirmar (None)."""
    m = {"razao_estimado_teto": None, "dentro_do_teto": None,
         "divergencia_abs": None, "divergencia_pct": None, "dentro_da_faixa": None}
    if custo_estimado is None:
        return m
    if teto_usd > 0:
        m["razao_estimado_teto"] = custo_estimado / teto_usd
    # O teto é definido e informado em centavos; a comparação usa a mesma precisão.
    centavos = em_centavos(custo_estimado)
    m["dentro_do_teto"] = centavos <= teto_usd
    m["dentro_da_faixa"] = round(config.FAIXA_ANALISE * teto_usd, 2) <= centavos <= teto_usd
    if incompleto and centavos <= teto_usd:
        m["dentro_do_teto"] = m["dentro_da_faixa"] = None
    if custo_declarado is not None:
        m["divergencia_abs"] = custo_declarado - custo_estimado
        if custo_estimado > 0:
            m["divergencia_pct"] = m["divergencia_abs"] / custo_estimado * 100
    return m


def _nova_pasta(runs_dir: Path, cenario: str, nivel: str, prompt_versao: str,
                agora: datetime) -> tuple[str, Path]:
    sufixo = prompt_versao.removeprefix("generation_")
    base = f"{agora.strftime('%Y%m%dT%H%M%SZ')}_{cenario}_{nivel}_{sufixo}"
    run_id, n = base, 1
    while (runs_dir / run_id).exists():
        n += 1
        run_id = f"{base}-{n}"
    pasta = runs_dir / run_id
    pasta.mkdir(parents=True)
    return run_id, pasta


# ---------------------------------------------------------------------------
# Rodadas: geração + verificações de custo
# ---------------------------------------------------------------------------

def _verificar_custo(pasta: Path, ger: dict) -> dict:
    etapas = ("terraform", *validator.ETAPAS_CUSTO)
    if not ger["hcl"]:
        pulado = validator.step_result(validator.PULADO, erro=MSG_SEM_HCL)
        return {etapa: dict(pulado) for etapa in etapas}
    try:
        return validator.validate_custo(pasta)
    except Exception as exc:  # defesa: nunca derrubar a execução
        erro = validator.step_result(validator.ERRO, erro=f"Erro inesperado na validação: {exc}")
        return {etapa: dict(erro) for etapa in etapas}


def _lista_erros(etapa: dict) -> list[str]:
    diags = (etapa.get("dados") or {}).get("diagnostics") or []
    erros = [f"- {d.get('summary')}: {(d.get('detail') or '').strip()[:400]}"
             for d in diags if d.get("severity") == "error"]
    return erros or [f"- {etapa.get('erro')}"]


def _situacao_custo(ic: dict, teto_usd: float, piso_usd: float | None, faixa: str) -> tuple[str, str] | None:
    """(texto do custo com a lista por recurso, pedido) se o custo estiver fora da faixa
    ou não puder ser medido por inteiro; senão None."""
    custo = (ic.get("dados") or {}).get("custo_mensal_total_usd") if ic["status"] == validator.OK else None
    if custo is None:
        return None
    nao_estimados = sorted((ic.get("dados") or {}).get("tipos_nao_suportados") or {})
    if em_centavos(custo) > teto_usd:
        situacao = f"ACIMA do teto ({custo / teto_usd:.0%} do teto)"
        pedido = (f"Reduza o custo para ficar {faixa}, abrindo mão primeiro dos itens de menor "
                  "prioridade do cenário e mantendo os essenciais.")
        if nao_estimados:
            situacao += ", sem contar os recursos cujo custo não pôde ser estimado"
            pedido += (" Substitua também os recursos cujo custo não pôde ser estimado por alternativas "
                       "que o Infracost estime.")
    elif nao_estimados:
        # O total medido é só um piso: dizer "abaixo do piso" levaria a LLM a gastar mais.
        situacao = ("SEM CUSTO TOTAL CONHECIDO: o Infracost não estima o custo destes tipos de recurso, "
                    "que ficaram fora do total: " + ", ".join(nao_estimados))
        pedido = ("Substitua esses recursos por alternativas cujo custo o Infracost estime (para o "
                  "firewall de aplicação web, use o Application Gateway com SKU WAF_v2) e mantenha o "
                  f"custo {faixa}.")
    elif piso_usd is not None and em_centavos(custo) < piso_usd:
        situacao = f"ABAIXO do piso ({custo / teto_usd:.0%} do teto)"
        pedido = (f"Use o orçamento restante para ficar {faixa}, acrescentando os próximos "
                  "requisitos desejáveis ou ampliações na ordem de prioridade do cenário.")
    else:
        return None
    recursos = sorted((ic["dados"].get("recursos") or []), key=lambda r: -(r["custo"] or 0))
    itens = [f"- {r['recurso']}: " + ("sem custo estimado" if r["custo"] is None
                                       else f"US$ {r['custo']:.2f}") for r in recursos]
    texto = (f"Custo mensal estimado pelo Infracost (preços de tabela + premissas de uso): "
             f"US$ {custo:.2f}, {situacao}. Faixa exigida: {faixa}.\n"
             "Custo estimado por recurso:\n" + "\n".join(itens))
    return texto, pedido


def montar_feedback(ger: dict, val: dict, teto_usd: float, piso_usd: float | None) -> str | None:
    """Texto devolvido à LLM na rodada seguinte; None se não houver o que ajustar.

    Erros do validate vêm sozinhos (sem código válido o Infracost não roda). Erros do
    plano vêm junto com a situação do custo, se ele estiver fora da faixa, para que
    uma única rodada corrija as duas coisas. Plano inconclusivo (erro causado pelo
    provider simulado) não é devolvido como erro.
    """
    formato = ("Responda novamente com a configuração COMPLETA, no mesmo formato: exatamente um "
               "bloco ```hcl e um bloco ```json, sem texto fora deles.")
    if not ger["hcl"]:
        return "A resposta anterior não trouxe o bloco ```hcl com o código Terraform. " + formato
    faixa = (f"entre US$ {piso_usd:.2f} e US$ {teto_usd:.2f} por mês" if piso_usd is not None
             else f"até US$ {teto_usd:.2f} por mês")
    tf, pl, ic = val["terraform"], val["plano"], val["infracost"]
    if tf["status"] != validator.OK:
        corpo = "terraform validate reprovou a configuração:\n" + "\n".join(_lista_erros(tf))
        pedido = "Corrija esses erros mantendo os requisitos atendidos e o custo " + faixa + "."
    elif pl["status"] == validator.FALHOU:
        corpo = "terraform plan reprovou a configuração:\n" + "\n".join(_lista_erros(pl))
        pedido = "Corrija esses erros mantendo os requisitos atendidos e o custo " + faixa + "."
        custo = _situacao_custo(ic, teto_usd, piso_usd, faixa)
        if custo:
            corpo += "\n\nAlém disso: " + custo[0]
            pedido = "Corrija esses erros e ajuste o custo. " + custo[1]
    else:
        custo = _situacao_custo(ic, teto_usd, piso_usd, faixa)
        if custo is None:
            return None
        corpo, pedido = custo
    return ("A ferramenta verificou a configuração que você enviou.\n\n" + corpo + "\n\n"
            + pedido + "\n\n" + formato)


def _rodadas(descricao: str, teto_usd: float, piso_usd: float | None, pasta: Path,
             prompt_versao: str, max_ajustes: int) -> list[dict]:
    rodadas: list[dict] = []
    conversa: list[dict] = []
    feedback = None
    for n in range(max_ajustes + 1):
        dir_n = pasta if max_ajustes == 0 else pasta / "rodadas" / str(n)
        if n == 0:
            ger = generator.generate(descricao, config.REGION, teto_usd, dir_n, prompt_versao,
                                     piso_usd=piso_usd)
            conversa = [{"role": "user", "texto": ger.get("prompt") or ""}]
        else:
            ger = generator.ajustar(conversa, feedback, dir_n, prompt_versao)
            conversa = [*conversa, {"role": "user", "texto": feedback}]
        if ger.get("texto"):
            conversa.append({"role": "model", "texto": ger["texto"]})
        val = _verificar_custo(dir_n, ger)
        rodadas.append({"dir": dir_n, "ger": ger, "val": val, "feedback": feedback})
        if n == max_ajustes or ger["status_api"] != generator.API_OK:
            break
        feedback = montar_feedback(ger, val, teto_usd, piso_usd)
        if feedback is None:
            break
    return rodadas


def _copiar_final(origem: Path, destino: Path) -> None:
    """Copia os arquivos da rodada final para a raiz da execução (sem .terraform/)."""
    for arq in origem.iterdir():
        if arq.is_file() and arq.name != "prompt.txt":
            shutil.copy2(arq, destino / arq.name)


# ---------------------------------------------------------------------------
# Execução
# ---------------------------------------------------------------------------

def run_once(cenario: str, nivel: str, *, prompt_versao: str | None = None,
             runs_dir: str | Path | None = None, db_path: str | Path | None = None,
             budgets_path: str | Path | None = None, lote_id: str | None = None,
             repeticao: int | None = None) -> RunResult:
    """Executa uma geração + validação estática para (cenário, nível do teto, prompt).

    Lança BudgetsAusentesError se budgets.json não existir; qualquer outra
    falha (LLM, validate, ferramentas) é registrada no RunResult.
    """
    prompt_versao = prompt_versao or config.PROMPT_VERSION
    if cenario not in config.SCENARIOS:
        raise ValueError(f"Cenário desconhecido: {cenario}")
    if nivel not in config.TIERS:
        raise ValueError(f"Nível de teto desconhecido: {nivel}")
    if prompt_versao not in config.PROMPT_VERSIONS:
        raise ValueError(f"Versão de prompt desconhecida: {prompt_versao}")
    teto_usd = get_teto_usd(load_budgets(budgets_path), cenario, nivel)
    opcoes = config.PROMPT_OPCOES.get(prompt_versao, {"faixa_min": None, "max_ajustes": 0})
    faixa_min = opcoes.get("faixa_min")
    piso_usd = round(teto_usd * faixa_min, 2) if faixa_min else None

    agora = datetime.now(timezone.utc)
    run_id, pasta = _nova_pasta(Path(runs_dir or config.RUNS_DIR), cenario, nivel,
                                prompt_versao, agora)
    descricao = (config.SCENARIOS_DIR / cenario / "description.md").read_text(encoding="utf-8")

    rodadas = _rodadas(descricao, teto_usd, piso_usd, pasta, prompt_versao,
                       int(opcoes.get("max_ajustes") or 0))
    # Final: a última rodada que trouxe código (se a última chamada falhou, vale a anterior).
    com_codigo = [r for r in rodadas if r["ger"]["hcl"]]
    final = com_codigo[-1] if com_codigo else rodadas[-1]
    inicial = rodadas[0]
    ger, val, dir_final = final["ger"], dict(final["val"]), final["dir"]

    if val["terraform"]["status"] == validator.OK:
        try:
            val.update(validator.validate_seguranca(dir_final))
        except Exception as exc:  # defesa: nunca derrubar a execução
            erro = validator.step_result(validator.ERRO, erro=f"Erro inesperado: {exc}")
            val.update({e: dict(erro) for e in validator.ETAPAS_SEGURANCA})
        try:
            val["componentes"] = componentes.avaliar(dir_final, cenario)
        except Exception as exc:
            val["componentes"] = validator.step_result(validator.ERRO, erro=f"Erro inesperado: {exc}")
    else:
        motivo = MSG_SEM_HCL if not ger["hcl"] else "Pulado: terraform validate não passou."
        pulado = validator.step_result(validator.PULADO, erro=motivo)
        val.update({e: dict(pulado) for e in (*validator.ETAPAS_SEGURANCA, "componentes")})

    for r in rodadas:  # cópia do provider (~230 MB por pasta no Windows)
        terraform.limpar(r["dir"])
    if dir_final != pasta:
        _copiar_final(dir_final, pasta)
        (pasta / "prompt.txt").write_text(inicial["ger"].get("prompt") or "", encoding="utf-8")

    mensagens: dict[str, str] = {}
    if ger["erro_api"]:
        mensagens["geracao"] = ger["erro_api"]
    etapas = ("terraform", *validator.ETAPAS_POS_VALIDATE, "componentes")
    for etapa in etapas:
        if val[etapa]["erro"]:
            mensagens[etapa] = val[etapa]["erro"]

    tf, pl, ic, ck, tv, cp = (val[e] for e in etapas)
    ok = validator.OK
    cp_ok = cp["status"] == ok

    def _custo(v):
        return v["infracost"]["dados"].get("custo_mensal_total_usd") if v["infracost"]["status"] == ok else None

    custo_estimado = _custo(val)
    custo_inicial = _custo(inicial["val"])
    nao_estimados = sorted(ic["dados"].get("tipos_nao_suportados") or {}) if ic["status"] == ok else []
    custo_incompleto = bool(nao_estimados) if ic["status"] == ok else None
    if nao_estimados:
        mensagens["infracost"] = ("Custo incompleto: o Infracost não estima " + ", ".join(nao_estimados)
                                  + "; o valor medido é um piso.")

    def _soma(chave):
        valores = [r["ger"].get(chave) for r in rodadas if r["ger"].get(chave) is not None]
        return sum(valores) if valores else None

    findings = [
        {"ferramenta": ferramenta, "check_id": a["check_id"], "recurso": a["recurso"],
         "severidade": a["severidade"], "categoria": a.get("categoria")}
        for ferramenta, res in (("checkov", ck), ("trivy", tv))
        for a in res["dados"].get("achados", [])
    ]
    resultado = RunResult(
        run_id=run_id,
        timestamp=agora.isoformat(timespec="seconds"),
        cenario=cenario,
        teto_nivel=nivel,
        teto_usd=teto_usd,
        modelo=ger["modelo"],
        modelo_versao=ger["modelo_versao"],
        temperatura=ger["temperatura"],
        prompt_versao=ger["prompt_versao"],
        status_api=ger["status_api"],
        parse_status=ger["parse_status"],
        validate_ok=tf["status"] == ok,
        status_validate=tf["status"],
        status_infracost=ic["status"],
        status_checkov=ck["status"],
        custo_declarado=ger["custo_declarado"],
        custo_estimado=custo_estimado,
        **compute_metrics(ger["custo_declarado"], custo_estimado, teto_usd, bool(custo_incompleto)),
        custo_incompleto=custo_incompleto,
        checkov_passed=ck["dados"].get("passed") if ck["status"] == ok else None,
        checkov_failed=ck["dados"].get("failed") if ck["status"] == ok else None,
        pasta=str(pasta.resolve()),
        justificativa=ger["justificativa"],
        status_trivy=tv["status"],
        trivy_passed=tv["dados"].get("passed") if tv["status"] == ok else None,
        trivy_failed=tv["dados"].get("failed") if tv["status"] == ok else None,
        status_componentes=cp["status"],
        **{campo: cp["dados"].get(campo) if cp_ok else None
           for campo in ("essenciais_atendidos", "essenciais_total", "desejaveis_atendidos",
                         "desejaveis_total", "inversoes_prioridade", "ampliacoes_atendidas",
                         "ampliacoes_total")},
        status_plano=pl["status"],
        checkov_taxa_falha=ck["dados"].get("taxa_falha") if ck["status"] == ok else None,
        trivy_taxa_falha=tv["dados"].get("taxa_falha") if tv["status"] == ok else None,
        tentativas_api=_soma("tentativas_api"),
        tokens_entrada=_soma("tokens_entrada"),
        tokens_saida=_soma("tokens_saida"),
        tokens_raciocinio=_soma("tokens_raciocinio"),
        rodadas=len(rodadas),
        faixa_min=faixa_min,
        validate_ok_inicial=inicial["val"]["terraform"]["status"] == ok,
        custo_estimado_inicial=custo_inicial,
        razao_inicial=custo_inicial / teto_usd if custo_inicial is not None and teto_usd > 0 else None,
        lote_id=lote_id,
        repeticao=repeticao,
        esforco=ger.get("esforco"),
        suprimidos=cp["dados"].get("suprimidos", []),
        skus=cp["dados"].get("skus", []),
        componentes=[{k: c[k] for k in ("componente", "essencial", "prioridade", "atendido")}
                     for c in cp["dados"].get("componentes", [])],
        mensagens=mensagens,
        cost_items=[{"recurso": r["recurso"], "custo": r["custo"]}
                    for r in ic["dados"].get("recursos", [])],
        findings=findings,
    )

    try:
        storage.save_run(resultado, db_path)
    except sqlite3.Error as exc:
        resultado.mensagens["storage"] = f"Falha ao gravar no SQLite: {exc}"
    (pasta / "result.json").write_text(json.dumps(resultado.to_dict(), ensure_ascii=False, indent=2),
                                       encoding="utf-8")
    return resultado


def run_prompts(cenario: str, nivel: str, versoes: list[str] | None = None,
                **kwargs) -> list[RunResult]:
    """Uma execução por versão de prompt, mesmo cenário e teto, em sequência."""
    return [run_once(cenario, nivel, prompt_versao=v, **kwargs)
            for v in (versoes or list(config.PROMPT_VERSIONS))]
