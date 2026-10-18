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
# Modelo e temperatura fixos. A versão exata devolvida pela API
# (response.model_version) é registrada em cada execução.
GEMINI_MODEL = "gemini-3.8-flash"
GEMINI_TEMPERATURE = 0.2
PROMPTS_DIR = BASE_DIR / "prompts"
# Versão do prompt -> descrição curta. Os dois diferem só no objetivo de custo.
PROMPT_VERSIONS = {
    "generation_v1": "Atender ao cenário respeitando o teto",
    "generation_v2": "Usar o orçamento em segurança, observabilidade e disponibilidade",
}
PROMPT_VERSION = "generation_v1"  # padrão quando nenhuma versão é indicada

# --- Cenários e tetos ------------------------------------------------------
REGION = "eastus"
SCENARIOS = ["web_2tier"]
SCENARIOS_DIR = BASE_DIR / "scenarios"

# Nível do teto (rótulo) -> fração do custo estimado da referência.
TIERS = {"60": 0.60, "100": 1.00, "120": 1.20}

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

# Timeouts em segundos.
TIMEOUTS = {
    "gemini": 180,
    "terraform_init": 300,  # o primeiro init baixa o provider azurerm
    "terraform_validate": 120,
    "infracost": 180,
    "checkov": 300,
    "version": 30,
}
