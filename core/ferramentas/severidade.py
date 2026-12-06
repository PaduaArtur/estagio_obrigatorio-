"""Mapeamento próprio e fixo dos checks do Checkov para categoria e severidade.

Sem a chave da plataforma Prisma Cloud, o Checkov não informa severidade. A
classificação usa a mesma escala do Trivy (CRITICAL, HIGH, MEDIUM, LOW) e é
feita em duas camadas:

1. tabela fixa (severidade_checkov.json): um registro por check conhecido,
   gerada a partir das regras abaixo e versionada junto com o código;
2. regras por categoria (palavras-chave no nome do check), aplicadas apenas a
   checks que não estão na tabela. A primeira regra que casar define a categoria.

Critério das severidades por categoria (documentado no README):
- CRITICAL: credenciais escritas no código;
- HIGH: exposição pública ou permissiva de rede, ausência de WAF e falta de
  criptografia em trânsito (TLS/HTTPS);
- MEDIUM: criptografia em repouso, identidade e controle de acesso, registro e
  auditoria, segmentação de rede;
- LOW: disponibilidade e resiliência, boas práticas de configuração.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

TABELA_PATH = Path(__file__).with_name("severidade_checkov.json")
NAO_MAPEADO = ("nao_mapeado", "UNKNOWN")

# (categoria, severidade, padrão no nome do check em minúsculas). Ordem importa.
REGRAS: list[tuple[str, str, str]] = [
    ("credenciais_no_codigo", "CRITICAL", r"hard[- ]?coded|secrets? (are|is) not exposed|credentials? in"),
    ("exposicao_publica", "HIGH",
     r"public|0\.0\.0\.0|any ip|from the internet|anonymous|overly permissive|"
     r"default network access|firewall rules|cors|private endpoint"),
    ("waf", "HIGH", r"\bwaf\b|log4j"),
    ("criptografia_em_transito", "HIGH", r"\btls\b|https|\bftp|secure protocols|over http\b"),
    ("criptografia_em_repouso", "MEDIUM",
     r"encrypt|customer managed key|transparent data encryption|\btde\b|ledger"),
    ("identidade_e_acesso", "MEDIUM",
     r"authentication|active directory|azure ad|managed identity|client certificates|"
     r"shared key|local users|sas expiration|remote debugging|expiration date|content_type"),
    ("registro_e_auditoria", "MEDIUM",
     r"logging|auditing|audit|\blog|tracing|detailed error|vulnerability assessment"),
    ("segmentacao_de_rede", "MEDIUM", r"network security group|\bnsg\b|trusted microsoft"),
    ("disponibilidade_e_resiliencia", "LOW",
     r"replication|zone redundant|minimum number of instances|always on|health check|"
     r"soft[- ]delete|purge protection|recoverable|backup|failover|production use"),
    ("boas_praticas", "LOW", r"naming rules|latest|http version|azure files|dns"),
]


def por_regra(check_id: str | None, check_name: str | None) -> tuple[str, str]:
    if check_id and check_id.upper().startswith("CKV_SECRET"):
        return "credenciais_no_codigo", "CRITICAL"
    nome = (check_name or "").lower()
    for categoria, severidade, padrao in REGRAS:
        if re.search(padrao, nome):
            return categoria, severidade
    return NAO_MAPEADO


_tabela_cache: dict | None = None


def tabela() -> dict:
    global _tabela_cache
    if _tabela_cache is None:
        _tabela_cache = (json.loads(TABELA_PATH.read_text(encoding="utf-8"))
                         if TABELA_PATH.exists() else {"checks": {}})
    return _tabela_cache


def classificar(check_id: str | None, check_name: str | None) -> dict:
    """{"categoria", "severidade", "origem_severidade": "tabela"|"regra"|"nao_mapeado"}."""
    registro = tabela()["checks"].get(check_id or "")
    if registro:
        return {"categoria": registro["categoria"], "severidade": registro["severidade"],
                "origem_severidade": "tabela"}
    categoria, severidade = por_regra(check_id, check_name)
    origem = "nao_mapeado" if (categoria, severidade) == NAO_MAPEADO else "regra"
    return {"categoria": categoria, "severidade": severidade, "origem_severidade": origem}


def gerar_tabela(checks: dict[str, str]) -> dict:
    """Congela as regras para um conjunto de checks {check_id: check_name}."""
    def chave(cid: str):
        partes = cid.split("_")
        return (partes[0], int(partes[-1]) if partes[-1].isdigit() else 0)

    registros = {}
    for cid in sorted(checks, key=chave):
        categoria, severidade = por_regra(cid, checks[cid])
        registros[cid] = {"nome": checks[cid], "categoria": categoria, "severidade": severidade}
    return {
        "_comentario": ("Mapeamento próprio e fixo dos checks do Checkov para categoria e "
                        "severidade (escala do Trivy). Gerado por core/ferramentas/severidade.py "
                        "a partir das regras REGRAS e versionado; checks fora desta tabela são "
                        "classificados pelas mesmas regras em tempo de execução."),
        "checks": registros,
    }
