"""Estruturas de dados compartilhadas entre pipeline, storage e interface."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass
class RunResult:
    run_id: str
    timestamp: str
    cenario: str
    teto_nivel: str
    teto_usd: float
    modelo: str  # modelo solicitado (config.GEMINI_MODEL)
    modelo_versao: str | None  # versão exata devolvida pela API, quando houver
    temperatura: float
    prompt_versao: str
    status_api: str
    parse_status: str
    validate_ok: bool
    status_validate: str
    status_infracost: str
    status_checkov: str
    custo_declarado: float | None
    custo_estimado: float | None
    razao_estimado_teto: float | None
    dentro_do_teto: bool | None
    divergencia_abs: float | None  # declarado - estimado (USD)
    divergencia_pct: float | None  # (declarado - estimado) / estimado * 100
    checkov_passed: int | None
    checkov_failed: int | None
    pasta: str
    justificativa: str | None = None
    mensagens: dict[str, str] = field(default_factory=dict)  # etapa -> mensagem de erro
    cost_items: list[dict] = field(default_factory=list)  # {"recurso", "custo"}
    findings: list[dict] = field(default_factory=list)  # {"check_id", "recurso", "severidade"}

    def to_dict(self) -> dict:
        return asdict(self)
