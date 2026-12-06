"""Execução de ferramentas externas e utilitários comuns aos módulos de core/ferramentas/.

Toda etapa devolve {"status", "dados", "erro"}; nenhuma falha esperada vira exceção.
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


def resumo(texto: str) -> str:
    texto = (texto or "").strip()
    return texto if len(texto) <= _MAX_MSG else texto[:_MAX_MSG] + " [...]"


def gravar(caminho: Path, conteudo: str) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(conteudo or "", encoding="utf-8")


def carregar_json(texto: str):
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


def to_float(valor) -> float | None:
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
