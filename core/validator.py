"""Validação estática de uma pasta Terraform: sintaxe, plano, custo estimado e segurança.

Orquestra os módulos de core/ferramentas/ (um por ferramenta externa). Nada é
provisionado: do Terraform são usados `init -backend=false`, `validate` e o
plano com provider simulado (`terraform test`).
"""
from __future__ import annotations

from pathlib import Path

from core.ferramentas import checkov, infracost, terraform, trivy
from core.runner import AUSENTE, ERRO, FALHOU, OK, PULADO, TIMEOUT, step_result  # noqa: F401

ETAPAS_CUSTO = ("plano", "infracost")
ETAPAS_SEGURANCA = ("checkov", "trivy")
ETAPAS_POS_VALIDATE = (*ETAPAS_CUSTO, *ETAPAS_SEGURANCA)


def _pulado(etapas) -> dict:
    pulado = step_result(PULADO, erro="Pulado: terraform validate não passou.")
    return {etapa: dict(pulado) for etapa in etapas}


def validate_custo(pasta: str | Path, out_dir: str | Path | None = None,
                   usage_file: str | Path | None = None) -> dict:
    """terraform validate, plano simulado e Infracost (o que a realimentação de custo usa).

    O plano não bloqueia o Infracost: uma falha no plano é registrada, mas o custo
    ainda é estimado, para não perder a medida por um problema de consistência.
    """
    tf = terraform.validate(pasta, out_dir)
    if tf["status"] != OK:
        return {"terraform": tf, **_pulado(ETAPAS_CUSTO)}
    return {
        "terraform": tf,
        "plano": terraform.plano_simulado(pasta, out_dir),
        "infracost": infracost.estimate(pasta, out_dir, usage_file),
    }


def validate_seguranca(pasta: str | Path, out_dir: str | Path | None = None) -> dict:
    return {"checkov": checkov.scan(pasta, out_dir), "trivy": trivy.scan(pasta, out_dir)}


def validate_all(pasta: str | Path, out_dir: str | Path | None = None,
                 usage_file: str | Path | None = None) -> dict:
    """Roda todas as etapas; se o terraform não validar, as demais ficam "pulado"."""
    r = validate_custo(pasta, out_dir, usage_file)
    if r["terraform"]["status"] != OK:
        return {**r, **_pulado(ETAPAS_SEGURANCA)}
    return {**r, **validate_seguranca(pasta, out_dir)}
