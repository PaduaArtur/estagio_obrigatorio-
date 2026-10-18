"""Geração de Terraform pela LLM (Gemini) e extração dos blocos da resposta.

Nenhuma função lança exceção para falhas esperadas (chave ausente, limite de
requisições, timeout, resposta fora do formato): tudo vira status.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

import config

# Status da chamada à API
API_OK = "ok"
API_CHAVE_AUSENTE = "chave_ausente"
API_SDK_AUSENTE = "sdk_ausente"
API_LIMITE = "limite_429"
API_TIMEOUT = "timeout"
API_ERRO = "erro_api"

# Status da extração dos blocos
PARSE_OK = "ok"
PARSE_SEM_HCL = "sem_hcl"
PARSE_SEM_JSON = "sem_json"
PARSE_JSON_INVALIDO = "json_invalido"
PARSE_SEM_RESPOSTA = "sem_resposta"  # a API não devolveu resposta

CHAVE_CUSTO = "custo_mensal_declarado_usd"

_HCL_RE = re.compile(r"```[ \t]*(?:hcl|terraform|tf)[ \t]*\r?\n(.*?)```", re.DOTALL | re.IGNORECASE)
_JSON_RE = re.compile(r"```[ \t]*json[ \t]*\r?\n(.*?)```", re.DOTALL | re.IGNORECASE)


def load_template(prompt_versao: str | None = None) -> str:
    versao = prompt_versao or config.PROMPT_VERSION
    return (config.PROMPTS_DIR / f"{versao}.txt").read_text(encoding="utf-8")


def build_prompt(descricao: str, regiao: str, teto_usd: float, template: str | None = None,
                 prompt_versao: str | None = None) -> str:
    # replace em vez de str.format: o template contém chaves literais do JSON.
    template = template if template is not None else load_template(prompt_versao)
    return (template
            .replace("{descricao_cenario}", descricao.strip())
            .replace("{regiao}", regiao)
            .replace("{teto_usd}", f"{teto_usd:.2f}"))


def extract_blocks(texto: str | None) -> dict:
    """Extrai o bloco ```hcl e o bloco ```json da resposta.

    parse_status segue a precedência sem_hcl > sem_json > json_invalido > ok.
    O que for extraível é devolvido mesmo quando o status não é "ok".
    """
    texto = texto or ""
    m_hcl = _HCL_RE.search(texto)
    hcl = m_hcl.group(1).strip() + "\n" if m_hcl and m_hcl.group(1).strip() else None

    m_json = _JSON_RE.search(texto)
    custo = justificativa = None
    json_ok = False
    if m_json:
        try:
            obj = json.loads(m_json.group(1))
        except json.JSONDecodeError:
            obj = None
        if isinstance(obj, dict):
            valor = obj.get(CHAVE_CUSTO)
            if isinstance(valor, (int, float)) and not isinstance(valor, bool):
                custo = float(valor)
                json_ok = True
            just = obj.get("justificativa")
            justificativa = str(just) if just is not None else None

    if hcl is None:
        status = PARSE_SEM_HCL
    elif m_json is None:
        status = PARSE_SEM_JSON
    elif not json_ok:
        status = PARSE_JSON_INVALIDO
    else:
        status = PARSE_OK
    return {"hcl": hcl, "custo_declarado": custo, "justificativa": justificativa,
            "parse_status": status}


def _eh_timeout(exc: Exception) -> bool:
    if isinstance(exc, TimeoutError):
        return True
    try:
        import httpx

        if isinstance(exc, httpx.TimeoutException):
            return True
    except ImportError:
        pass
    return "timeout" in type(exc).__name__.lower()


def call_llm(prompt: str, model: str | None = None, temperature: float | None = None,
             timeout_s: float | None = None) -> dict:
    """Chama o Gemini. Devolve {"status", "texto", "modelo_versao", "finish_reason", "erro"}."""
    model = model or config.GEMINI_MODEL
    temperature = config.GEMINI_TEMPERATURE if temperature is None else temperature
    timeout_s = timeout_s or config.TIMEOUTS["gemini"]
    vazio = {"texto": None, "modelo_versao": None, "finish_reason": None}

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return {**vazio, "status": API_CHAVE_AUSENTE,
                "erro": "GEMINI_API_KEY não definida (configure o arquivo .env)."}
    try:
        from google import genai
        from google.genai import errors, types
    except ImportError as exc:
        return {**vazio, "status": API_SDK_AUSENTE, "erro": f"google-genai não instalado: {exc}"}

    try:
        client = genai.Client(api_key=api_key,
                              http_options=types.HttpOptions(timeout=int(timeout_s * 1000)))
        resp = client.models.generate_content(
            model=model, contents=prompt,
            config=types.GenerateContentConfig(temperature=temperature),
        )
    except errors.APIError as exc:
        status = API_LIMITE if getattr(exc, "code", None) == 429 else API_ERRO
        return {**vazio, "status": status, "erro": f"{type(exc).__name__}: {exc}"}
    except Exception as exc:  # rede, timeout, erros inesperados do SDK
        status = API_TIMEOUT if _eh_timeout(exc) else API_ERRO
        return {**vazio, "status": status, "erro": f"{type(exc).__name__}: {exc}"}

    try:
        texto = resp.text
    except Exception:  # resposta bloqueada ou sem partes de texto
        texto = None
    finish = None
    try:
        if resp.candidates:
            finish = str(resp.candidates[0].finish_reason)
    except Exception:
        pass
    return {"status": API_OK, "texto": texto, "modelo_versao": getattr(resp, "model_version", None),
            "finish_reason": finish, "erro": None}


def generate(descricao: str, regiao: str, teto_usd: float, run_dir: str | Path,
             prompt_versao: str | None = None) -> dict:
    """Monta o prompt, chama a LLM, extrai os blocos e salva os artefatos em run_dir."""
    run_dir = Path(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    prompt_versao = prompt_versao or config.PROMPT_VERSION

    prompt = build_prompt(descricao, regiao, teto_usd, prompt_versao=prompt_versao)
    (run_dir / "prompt.txt").write_text(prompt, encoding="utf-8")

    resp = call_llm(prompt)
    (run_dir / "resposta_bruta.txt").write_text(resp["texto"] or "", encoding="utf-8")

    if resp["status"] != API_OK:
        blocos = {"hcl": None, "custo_declarado": None, "justificativa": None,
                  "parse_status": PARSE_SEM_RESPOSTA}
    else:
        blocos = extract_blocks(resp["texto"])
        if blocos["hcl"]:
            (run_dir / "main.tf").write_text(blocos["hcl"], encoding="utf-8")

    resultado = {
        "status_api": resp["status"],
        "erro_api": resp["erro"],
        "modelo": config.GEMINI_MODEL,
        "modelo_versao": resp["modelo_versao"],
        "temperatura": config.GEMINI_TEMPERATURE,
        "prompt_versao": prompt_versao,
        "finish_reason": resp["finish_reason"],
        **blocos,
    }
    meta = {k: v for k, v in resultado.items() if k != "hcl"}
    (run_dir / "geracao.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2),
                                          encoding="utf-8")
    return resultado
