"""Configuração fixa e versionada da ferramenta.

Qualquer mudança aqui altera o experimento. Para um novo prompt, crie um novo
arquivo em prompts/ e registre-o em PROMPT_VERSIONS em vez de editar um
template já usado.
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

try:
    from dotenv import load_dotenv

    load_dotenv(BASE_DIR / ".env")
except ImportError:  # python-dotenv ausente: usa só as variáveis do ambiente
    pass

# --- LLM -------------------------------------------------------------------
# Provedor: "anthropic" (Claude, usado no lote final) ou "gemini" (usado no
# Relatório Preliminar; o nível gratuito devolveu 503 em todas as tentativas em
# 2026-12-06 e a cobrança do Google não pôde ser ativada). A versão exata
# devolvida pela API é registrada em cada execução (modelo_versao).
LLM_PROVEDOR = os.environ.get("LLM_PROVEDOR", "anthropic")

CLAUDE_MODEL = os.environ.get("CLAUDE_MODEL", "claude-haiku-5-5")
# O Claude Haiku 5.5 roda sempre com raciocínio adaptativo e na temperatura
# padrão da API (1,0): a API recusa outros valores e a SDK atual nem aceita o
# parâmetro. O controle fixo do experimento é o nível de esforço.
CLAUDE_TEMPERATURA_PADRAO = 1.0
CLAUDE_ESFORCO = os.environ.get("CLAUDE_ESFORCO", "medium")  # low | medium | high | xhigh | max
# Teto da resposta (raciocínio + código); o modelo aceita até 128 mil. Com 32 mil, uma
# resposta real de teste foi cortada só com raciocínio, sem código (stop_reason
# max_tokens); as outras usaram ~27 mil. O teto só custa se for usado. A chamada usa
# streaming, então respostas longas não estouram o timeout.
CLAUDE_MAX_TOKENS = 96000

GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash")
GEMINI_TEMPERATURE = 0.2

LLM_MODELO = CLAUDE_MODEL if LLM_PROVEDOR == "anthropic" else GEMINI_MODEL
LLM_TEMPERATURA = CLAUDE_TEMPERATURA_PADRAO if LLM_PROVEDOR == "anthropic" else GEMINI_TEMPERATURE
LLM_ESFORCO = CLAUDE_ESFORCO if LLM_PROVEDOR == "anthropic" else None

# Nova tentativa automática para falhas transitórias da API (429, 5xx, 529,
# timeout): espera inicial, multiplicada pelo fator a cada nova tentativa.
LLM_RETRY = {"tentativas": 5, "espera_inicial_s": 5.0, "fator": 2.0}
# Preço em USD por milhão de tokens, usado só para converter os tokens medidos
# em custo no relatório e na trava de gasto do lote. Tokens de raciocínio são
# cobrados como saída. Fontes (consulta em 2026-12-06): página de preços da
# Claude API (Haiku 5.5, prompts de até 100 mil tokens) e da Gemini API (Standard).
PRECO_USD_POR_MILHAO = {
    "claude-haiku-5-5": {"entrada": 0.10, "saida": 0.50},
    "gemini-3.8-flash": {"entrada": 0.75, "saida": 3.75},
}


def preco_modelo(modelo: str | None) -> dict:
    """Preço do modelo; um modelo sem preço registrado conta como zero (avisado no relatório)."""
    return PRECO_USD_POR_MILHAO.get(modelo or "", {"entrada": 0.0, "saida": 0.0})
PROMPTS_DIR = BASE_DIR / "prompts"
# Versão do prompt -> descrição curta. v1 e v2 diferem só no objetivo de custo;
# v3 acrescenta uma faixa-alvo de uso do teto e a realimentação de custo.
PROMPT_VERSIONS = {
    "generation_v1": "Atender ao cenário respeitando o teto",
    "generation_v2": "Usar o orçamento em segurança, observabilidade e disponibilidade",
    "generation_v3": "Usar entre 85% e 100% do teto, com realimentação de custo",
}
PROMPT_VERSION = "generation_v1"  # padrão quando nenhuma versão é indicada

# Faixa-alvo e realimentação por versão de prompt. faixa_min é a fração mínima
# do teto que o custo estimado deve atingir (None = sem piso). max_ajustes é o
# número de rodadas em que a ferramenta devolve à LLM os erros do validate e o
# custo estimado pelo Infracost e pede uma configuração corrigida.
PROMPT_OPCOES = {
    "generation_v1": {"faixa_min": None, "max_ajustes": 0},
    "generation_v2": {"faixa_min": None, "max_ajustes": 0},
    "generation_v3": {"faixa_min": 0.85, "max_ajustes": 2},
}

# --- Cenários e tetos ------------------------------------------------------
REGION = "eastus"
# web_2tier_v2: essenciais + desejáveis priorizados (cenário principal).
# web_2tier: cenário simples original, mantido como piloto; nele o teto não
# restringia nada (a solução mínima cabia até no teto de 60%).
SCENARIOS = ["web_2tier_v2", "web_2tier"]
SCENARIOS_DIR = BASE_DIR / "scenarios"

# Nível do teto (rótulo) -> fração do custo estimado da referência.
TIERS = {"60": 0.60, "100": 1.00, "120": 1.20}
# Faixa usada na ANÁLISE de todas as execuções (qualquer prompt): o custo
# estimado "aproveita o teto" se ficar entre FAIXA_ANALISE * teto e o teto.
FAIXA_ANALISE = 0.85

# --- Caminhos ----------------------------------------------------------------
BUDGETS_PATH = BASE_DIR / "budgets.json"
USAGE_FILE = BASE_DIR / "infracost-usage.yml"
RUNS_DIR = BASE_DIR / "runs"
DB_PATH = BASE_DIR / "runs.db"
# Cache compartilhado de providers para não baixar o azurerm a cada execução.
TF_PLUGIN_CACHE_DIR = BASE_DIR / ".terraform-plugin-cache"

# --- Ferramentas externas ----------------------------------------------------
TERRAFORM_BIN = os.environ.get("TERRAFORM_BIN", "terraform")
INFRACOST_BIN = os.environ.get("INFRACOST_BIN", "infracost")
CHECKOV_BIN = os.environ.get("CHECKOV_BIN", "checkov")
TRIVY_BIN = os.environ.get("TRIVY_BIN", "trivy")

# Timeouts em segundos.
TIMEOUTS = {
    "llm": 300,  # por chamada; respostas longas com raciocínio levam minutos
    "terraform_init": 300,  # o primeiro init baixa o provider azurerm
    "terraform_validate": 120,
    "terraform_plan": 300,  # terraform test com provider simulado
    "infracost": 180,
    "checkov": 300,
    "trivy": 300,  # a primeira execução baixa o pacote de regras
    "version": 30,
}
