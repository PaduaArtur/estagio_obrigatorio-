"""Uma execução completa: gerar -> validar estaticamente -> medir -> persistir.

Usado pela interface (app.py) e, futuramente, pelo script de lote.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import config
from core import generator, storage, validator
from core.models import RunResult

MSG_BUDGETS_AUSENTE = (
    "budgets.json não encontrado. Rode primeiro `python compute_reference.py` "
    "para calcular o custo estimado da referência e os tetos."
)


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


def compute_metrics(custo_declarado: float | None, custo_estimado: float | None,
                    teto_usd: float) -> dict:
    m = {"razao_estimado_teto": None, "dentro_do_teto": None,
         "divergencia_abs": None, "divergencia_pct": None}
    if custo_estimado is None:
        return m
    if teto_usd > 0:
        m["razao_estimado_teto"] = custo_estimado / teto_usd
    m["dentro_do_teto"] = custo_estimado <= teto_usd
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


def run_once(cenario: str, nivel: str, *, prompt_versao: str | None = None,
             runs_dir: str | Path | None = None, db_path: str | Path | None = None,
             budgets_path: str | Path | None = None) -> RunResult:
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

    agora = datetime.now(timezone.utc)
    run_id, pasta = _nova_pasta(Path(runs_dir or config.RUNS_DIR), cenario, nivel,
                                prompt_versao, agora)
    descricao = (config.SCENARIOS_DIR / cenario / "description.md").read_text(encoding="utf-8")

    ger = generator.generate(descricao, config.REGION, teto_usd, pasta, prompt_versao)
    mensagens: dict[str, str] = {}
    if ger["erro_api"]:
        mensagens["geracao"] = ger["erro_api"]

    if ger["hcl"]:
        try:
            val = validator.validate_all(pasta)
        except Exception as exc:  # defesa: nunca derrubar a execução
            erro = validator.step_result(validator.ERRO, erro=f"Erro inesperado na validação: {exc}")
            val = {"terraform": erro, "infracost": erro, "checkov": erro}
    else:
        pulado = validator.step_result(validator.PULADO, erro="Pulado: a LLM não gerou bloco hcl.")
        val = {"terraform": pulado, "infracost": pulado, "checkov": pulado}

    tf, ic, ck = val["terraform"], val["infracost"], val["checkov"]
    for etapa, res in (("terraform", tf), ("infracost", ic), ("checkov", ck)):
        if res["erro"]:
            mensagens[etapa] = res["erro"]

    custo_estimado = ic["dados"].get("custo_mensal_total_usd") if ic["status"] == validator.OK else None
    ck_ok = ck["status"] == validator.OK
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
        validate_ok=tf["status"] == validator.OK,
        status_validate=tf["status"],
        status_infracost=ic["status"],
        status_checkov=ck["status"],
        custo_declarado=ger["custo_declarado"],
        custo_estimado=custo_estimado,
        **compute_metrics(ger["custo_declarado"], custo_estimado, teto_usd),
        checkov_passed=ck["dados"].get("passed") if ck_ok else None,
        checkov_failed=ck["dados"].get("failed") if ck_ok else None,
        pasta=str(pasta.resolve()),
        justificativa=ger["justificativa"],
        mensagens=mensagens,
        cost_items=[{"recurso": r["recurso"], "custo": r["custo"]}
                    for r in ic["dados"].get("recursos", [])],
        findings=[{"check_id": a["check_id"], "recurso": a["recurso"], "severidade": a["severidade"]}
                  for a in ck["dados"].get("achados", [])],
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
