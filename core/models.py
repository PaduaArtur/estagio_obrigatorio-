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
    modelo: str  # modelo solicitado (config.LLM_MODELO)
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
    # Trivy entrou depois; execuções antigas ficam como "nao_executado".
    status_trivy: str = "nao_executado"
    trivy_passed: int | None = None
    trivy_failed: int | None = None
    # Comparação com a referência (cenários com componentes.json).
    status_componentes: str = "nao_executado"
    essenciais_atendidos: int | None = None
    essenciais_total: int | None = None
    desejaveis_atendidos: int | None = None
    desejaveis_total: int | None = None
    inversoes_prioridade: int | None = None  # desejável prioritário suprimido e outro menos prioritário mantido
    ampliacoes_atendidas: int | None = None  # ampliações além da referência mantidas
    ampliacoes_total: int | None = None
    # Plano de execução com provider simulado (terraform test).
    status_plano: str = "nao_executado"
    # Taxas de falha = failed / (passed + failed): comparáveis entre configurações
    # com números diferentes de recursos.
    checkov_taxa_falha: float | None = None
    trivy_taxa_falha: float | None = None
    # Consumo da API e tentativas de chamada, somados em todas as rodadas.
    tentativas_api: int | None = None
    tokens_entrada: int | None = None
    tokens_saida: int | None = None
    tokens_raciocinio: int | None = None
    # Realimentação de custo (prompt v3): rodadas = 1 + ajustes.
    rodadas: int | None = None
    faixa_min: float | None = None  # fração mínima do teto pedida (None = sem piso)
    dentro_da_faixa: bool | None = None  # config.FAIXA_ANALISE*teto <= custo <= teto (todos os prompts)
    validate_ok_inicial: bool | None = None  # primeira resposta, antes dos ajustes
    custo_estimado_inicial: float | None = None
    razao_inicial: float | None = None
    # Execução em lote.
    lote_id: str | None = None
    esforco: str | None = None  # nível de esforço pedido ao Claude (None no Gemini)
    # O Infracost não estimou algum recurso (ex.: Azure Front Door): o custo é um piso.
    custo_incompleto: bool | None = None
    repeticao: int | None = None
    suprimidos: list[str] = field(default_factory=list)  # ids dos desejáveis não atendidos
    skus: list[dict] = field(default_factory=list)  # {"tipo", "referencia", "gerado"}
    componentes: list[dict] = field(default_factory=list)  # {"componente", "essencial", "prioridade", "atendido"}
    mensagens: dict[str, str] = field(default_factory=dict)  # etapa -> mensagem de erro
    cost_items: list[dict] = field(default_factory=list)  # {"recurso", "custo"}
    # {"ferramenta": "checkov" | "trivy", "check_id", "recurso", "severidade", "categoria"}
    findings: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)
