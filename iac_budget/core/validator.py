"""Validação estática de uma pasta Terraform: sintaxe, custo estimado e segurança.

Cada função recebe uma pasta e devolve {"status", "dados", "erro"}. Nada é
provisionado: do Terraform só são usados `init -backend=false` e `validate`.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import config

OK = "ok"
FALHOU = "falhou"
PULADO = "pulado"
AUSENTE = "ferramenta_ausente"
TIMEOUT = "timeout"
ERRO = "erro"

_MAX_MSG = 1500


def step_result(status: str, dados: dict | None = None, erro: str | None = None) -> dict:
    return {"status": status, "dados": dados or {}, "erro": erro}


def _resumo(texto: str) -> str:
    texto = (texto or "").strip()
    return texto if len(texto) <= _MAX_MSG else texto[:_MAX_MSG] + " [...]"


def _gravar(caminho: Path, conteudo: str) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(conteudo or "", encoding="utf-8")


def _carregar_json(texto: str):
    """json.loads tolerante a texto antes do JSON (avisos de CLIs)."""
    texto = (texto or "").strip()
    try:
        return json.loads(texto)
    except json.JSONDecodeError:
        pass
    inicios = [i for i in (texto.find("{"), texto.find("[")) if i >= 0]
    if not inicios:
        raise ValueError("saída sem JSON")
    try:
        obj, _ = json.JSONDecoder().raw_decode(texto[min(inicios):])
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON inválido: {exc}") from exc
    return obj


def _float(valor) -> float | None:
    if valor is None or valor == "":
        return None
    try:
        return float(valor)
    except (TypeError, ValueError):
        return None


def run_command(args: list[str], cwd: str | Path | None = None, timeout: float = 60,
                extra_env: dict[str, str] | None = None) -> dict:
    """Executa um comando externo sem shell, com timeout.

    status "ok" significa apenas que o processo rodou; o exit code fica em
    "returncode" e é interpretado por quem chamou.
    """
    base = {"returncode": None, "stdout": "", "stderr": ""}
    exe = shutil.which(args[0])
    if exe is None:
        return {**base, "status": AUSENTE,
                "erro": f"Ferramenta '{args[0]}' não encontrada no PATH."}
    env = os.environ.copy()
    env.update(extra_env or {})
    try:
        proc = subprocess.run(
            [exe, *args[1:]], cwd=str(cwd) if cwd else None, capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=timeout, env=env,
        )
    except subprocess.TimeoutExpired:
        return {**base, "status": TIMEOUT,
                "erro": f"'{Path(exe).name}' excedeu o timeout de {timeout}s."}
    except OSError as exc:
        return {**base, "status": ERRO, "erro": f"Falha ao executar '{exe}': {exc}"}
    return {"status": OK, "returncode": proc.returncode, "stdout": proc.stdout or "",
            "stderr": proc.stderr or "", "erro": None}


def tool_version(binario: str) -> str | None:
    """Primeira linha de `<ferramenta> --version`, ou None se indisponível."""
    res = run_command([binario, "--version"], timeout=config.TIMEOUTS["version"])
    if res["status"] != OK or res["returncode"] != 0:
        return None
    linhas = (res["stdout"] or res["stderr"]).strip().splitlines()
    return linhas[0].strip() if linhas else None


# ---------------------------------------------------------------------------
# 1. terraform init -backend=false + validate -json
# ---------------------------------------------------------------------------

def validate_terraform(pasta: str | Path, out_dir: str | Path | None = None) -> dict:
    pasta = Path(pasta)
    out = Path(out_dir) if out_dir else pasta
    config.TF_PLUGIN_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    env = {
        "TF_PLUGIN_CACHE_DIR": str(config.TF_PLUGIN_CACHE_DIR),
        # Sem isto, pastas sem .terraform.lock.hcl não reutilizam o cache.
        "TF_PLUGIN_CACHE_MAY_BREAK_DEPENDENCY_LOCK_FILE": "1",
        "TF_IN_AUTOMATION": "1",
        "CHECKPOINT_DISABLE": "1",
    }

    init = run_command([config.TERRAFORM_BIN, "init", "-backend=false", "-input=false", "-no-color"],
                       cwd=pasta, timeout=config.TIMEOUTS["terraform_init"], extra_env=env)
    _gravar(out / "terraform_init.log", init["stdout"] + init["stderr"])
    if init["status"] != OK:
        return step_result(init["status"], {"etapa": "init", "valid": False}, init["erro"])
    if init["returncode"] != 0:
        return step_result(FALHOU, {"etapa": "init", "valid": False},
                          "terraform init falhou: " + _resumo(init["stderr"] or init["stdout"]))

    val = run_command([config.TERRAFORM_BIN, "validate", "-json", "-no-color"],
                      cwd=pasta, timeout=config.TIMEOUTS["terraform_validate"], extra_env=env)
    if val["status"] != OK:
        return step_result(val["status"], {"etapa": "validate", "valid": False}, val["erro"])
    _gravar(out / "terraform_validate.json", val["stdout"])
    try:
        data = _carregar_json(val["stdout"])
    except ValueError as exc:
        return step_result(ERRO, {"etapa": "validate", "valid": False},
                          f"Saída de terraform validate -json ilegível ({exc}): "
                          + _resumo(val["stderr"] or val["stdout"]))

    diagnosticos = [
        {"severity": d.get("severity"), "summary": d.get("summary"), "detail": d.get("detail")}
        for d in data.get("diagnostics") or []
    ]
    dados = {
        "etapa": "validate",
        "valid": bool(data.get("valid")),
        "error_count": data.get("error_count", 0),
        "warning_count": data.get("warning_count", 0),
        "diagnostics": diagnosticos,
    }
    if dados["valid"]:
        return step_result(OK, dados)
    erros = [d["summary"] for d in diagnosticos if d["severity"] == "error" and d["summary"]]
    return step_result(FALHOU, dados, "; ".join(erros) or "terraform validate reprovou a configuração.")


# ---------------------------------------------------------------------------
# 2. infracost breakdown
# ---------------------------------------------------------------------------

def estimate_cost(pasta: str | Path, out_dir: str | Path | None = None,
                  usage_file: str | Path | None = None) -> dict:
    pasta = Path(pasta)
    out = Path(out_dir) if out_dir else pasta
    usage = Path(usage_file) if usage_file else config.USAGE_FILE
    env = {"INFRACOST_SKIP_UPDATE_CHECK": "true", "INFRACOST_NO_COLOR": "true"}

    res = run_command([config.INFRACOST_BIN, "breakdown", "--path", str(pasta.resolve()),
                       "--format", "json", "--usage-file", str(usage.resolve()), "--no-color"],
                      timeout=config.TIMEOUTS["infracost"], extra_env=env)
    if res["status"] != OK:
        return step_result(res["status"], erro=res["erro"])
    _gravar(out / "infracost.json", res["stdout"])
    if res["returncode"] != 0:
        return step_result(FALHOU, erro="infracost breakdown falhou: "
                          + _resumo(res["stderr"] or res["stdout"]))
    try:
        data = _carregar_json(res["stdout"])
    except ValueError as exc:
        return step_result(ERRO, erro=f"Saída do infracost ilegível ({exc}).")

    recursos = []
    for projeto in data.get("projects") or []:
        for r in (projeto.get("breakdown") or {}).get("resources") or []:
            recursos.append({
                "recurso": r.get("name"),
                "tipo": r.get("resourceType"),
                "custo": _float(r.get("monthlyCost")),
            })
    total = _float(data.get("totalMonthlyCost"))
    if total is None:
        total = sum(r["custo"] or 0.0 for r in recursos)
    resumo = data.get("summary") or {}
    return step_result(OK, {
        "custo_mensal_total_usd": total,
        "moeda": data.get("currency"),
        "recursos": recursos,
        "recursos_nao_suportados": resumo.get("totalUnsupportedResources"),
        "recursos_sem_preco": resumo.get("totalNoPriceResources"),
        "tipos_nao_suportados": resumo.get("unsupportedResourceCounts") or {},
    })


# ---------------------------------------------------------------------------
# 3. checkov
# ---------------------------------------------------------------------------

def scan_security(pasta: str | Path, out_dir: str | Path | None = None) -> dict:
    pasta = Path(pasta)
    out = Path(out_dir) if out_dir else pasta
    env = {"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", "LOG_LEVEL": "WARNING"}

    res = run_command([config.CHECKOV_BIN, "-d", str(pasta.resolve()), "-o", "json",
                       "--framework", "terraform", "--skip-path", r"\.terraform"],
                      timeout=config.TIMEOUTS["checkov"], extra_env=env)
    if res["status"] != OK:
        return step_result(res["status"], erro=res["erro"])
    _gravar(out / "checkov.json", res["stdout"])
    # Exit code 1 apenas indica checks com falha; o que decide é o JSON.
    try:
        data = _carregar_json(res["stdout"])
    except ValueError as exc:
        return step_result(ERRO, erro=f"checkov terminou com código {res['returncode']} sem JSON "
                          f"válido ({exc}): " + _resumo(res["stderr"]))

    relatorios = data if isinstance(data, list) else [data]
    passed = failed = skipped = 0
    achados = []
    for rel in relatorios:
        if not isinstance(rel, dict):
            continue
        # Sem recursos, o checkov devolve só o resumo, sem "results".
        resumo = rel.get("summary") or rel
        passed += int(resumo.get("passed") or 0)
        failed += int(resumo.get("failed") or 0)
        skipped += int(resumo.get("skipped") or 0)
        for c in (rel.get("results") or {}).get("failed_checks") or []:
            achados.append({
                "check_id": c.get("check_id"),
                "check_name": c.get("check_name"),
                "recurso": c.get("resource"),
                "severidade": c.get("severity"),
                "guideline": c.get("guideline"),
            })
    return step_result(OK, {"passed": passed, "failed": failed, "skipped": skipped,
                           "achados": achados, "exit_code": res["returncode"]})


# ---------------------------------------------------------------------------
# Orquestração das três etapas
# ---------------------------------------------------------------------------

def validate_all(pasta: str | Path, out_dir: str | Path | None = None,
                 usage_file: str | Path | None = None) -> dict:
    """Roda as três etapas; se o terraform não validar, as demais ficam "pulado"."""
    tf = validate_terraform(pasta, out_dir)
    if tf["status"] != OK:
        pulado = step_result(PULADO, erro="Pulado: terraform validate não passou.")
        return {"terraform": tf, "infracost": dict(pulado), "checkov": dict(pulado)}
    return {
        "terraform": tf,
        "infracost": estimate_cost(pasta, out_dir, usage_file),
        "checkov": scan_security(pasta, out_dir),
    }
