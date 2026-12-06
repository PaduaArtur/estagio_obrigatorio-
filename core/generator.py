"""Geração de Terraform pela LLM (Claude ou Gemini) e extração dos blocos da resposta.

Nenhuma função lança exceção para falhas esperadas (chave ausente, limite de
requisições, timeout, resposta fora do formato): tudo vira status. Falhas
transitórias da API (429, 5xx, timeout, rede) ganham novas tentativas com
espera crescente (config.LLM_RETRY) antes de virarem status.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

import config

# Status da chamada à API
API_OK = "ok"
API_CHAVE_AUSENTE = "chave_ausente"
API_SDK_AUSENTE = "sdk_ausente"
API_LIMITE = "limite_429"
API_TIMEOUT = "timeout"
API_ERRO = "erro_api"
API_AUTENTICACAO = "erro_autenticacao"  # credencial inválida ou sem permissão
API_SEM_CREDITO = "sem_credito"  # créditos pré-pagos esgotados

# Status da extração dos blocos
PARSE_OK = "ok"
PARSE_SEM_HCL = "sem_hcl"
PARSE_SEM_JSON = "sem_json"
PARSE_JSON_INVALIDO = "json_invalido"
PARSE_SEM_RESPOSTA = "sem_resposta"  # a API não devolveu resposta

CHAVE_CUSTO = "custo_mensal_declarado_usd"

# Códigos HTTP que indicam falha transitória e justificam nova tentativa.
CODIGOS_RETENTAVEIS = {429, 500, 502, 503, 504}

_HCL_RE = re.compile(r"```[ \t]*(?:hcl|terraform|tf)[ \t]*\r?\n(.*?)```", re.DOTALL | re.IGNORECASE)
_JSON_RE = re.compile(r"```[ \t]*json[ \t]*\r?\n(.*?)```", re.DOTALL | re.IGNORECASE)

# Indireção para os testes poderem anular a espera.
_dormir = time.sleep


def load_template(prompt_versao: str | None = None) -> str:
    versao = prompt_versao or config.PROMPT_VERSION
    return (config.PROMPTS_DIR / f"{versao}.txt").read_text(encoding="utf-8")


def build_prompt(descricao: str, regiao: str, teto_usd: float, template: str | None = None,
                 prompt_versao: str | None = None, piso_usd: float | None = None) -> str:
    # replace em vez de str.format: o template contém chaves literais do JSON.
    template = template if template is not None else load_template(prompt_versao)
    texto = (template
             .replace("{descricao_cenario}", descricao.strip())
             .replace("{regiao}", regiao)
             .replace("{teto_usd}", f"{teto_usd:.2f}"))
    if piso_usd is not None:
        texto = texto.replace("{piso_usd}", f"{piso_usd:.2f}")
    return texto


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


def _eh_falha_de_rede(exc: Exception) -> bool:
    if _eh_timeout(exc) or isinstance(exc, ConnectionError):
        return True
    try:
        import httpx

        return isinstance(exc, httpx.TransportError)
    except ImportError:
        return False


def _conteudos(prompt: str | list[dict], types):
    """Texto simples ou conversa [{"role": "user"|"model", "texto": ...}] -> contents do SDK."""
    if isinstance(prompt, str):
        return prompt
    return [types.Content(role=m["role"], parts=[types.Part(text=m["texto"])]) for m in prompt]


def call_llm(prompt: str | list[dict], model: str | None = None, temperature: float | None = None,
             timeout_s: float | None = None, provedor: str | None = None) -> dict:
    """Chama a LLM do provedor configurado (config.LLM_PROVEDOR).

    `prompt` é um texto ou uma conversa [{"role": "user"|"model", "texto": ...}].
    Devolve {"status", "texto", "modelo_versao", "finish_reason", "erro", "tentativas",
    "tokens_entrada", "tokens_saida", "tokens_raciocinio"}.
    """
    if (provedor or config.LLM_PROVEDOR) == "anthropic":
        return _call_anthropic(prompt, model, timeout_s)
    return _call_gemini(prompt, model, temperature, timeout_s)


_VAZIO = {"texto": None, "modelo_versao": None, "finish_reason": None, "tentativas": 0,
          "tokens_entrada": None, "tokens_saida": None, "tokens_raciocinio": None}


def mensagens_anthropic(prompt: str | list[dict]) -> list[dict]:
    """Conversa da ferramenta -> messages da API, alternando user/assistant.

    Se uma resposta veio vazia (cortada no limite de tokens), a conversa teria dois
    turnos "user" seguidos; eles são unidos num só, separados por uma linha em branco.
    """
    if isinstance(prompt, str):
        return [{"role": "user", "content": prompt}]
    mensagens: list[dict] = []
    for m in prompt:
        papel = "assistant" if m["role"] == "model" else "user"
        if mensagens and mensagens[-1]["role"] == papel:
            mensagens[-1]["content"] += "\n\n" + m["texto"]
        else:
            mensagens.append({"role": papel, "content": m["texto"]})
    return mensagens


def _call_anthropic(prompt: str | list[dict], model: str | None, timeout_s: float | None) -> dict:
    """Claude via SDK oficial, com streaming (respostas longas) e esforço fixo.

    As novas tentativas ficam com o laço desta ferramenta (max_retries=0 na SDK)
    para contar as tentativas e usar a mesma política (config.LLM_RETRY) do Gemini.
    """
    model = model or config.CLAUDE_MODEL
    timeout_s = timeout_s or config.TIMEOUTS["llm"]
    try:
        import anthropic
    except ImportError as exc:
        return {**_VAZIO, "status": API_SDK_AUSENTE, "erro": f"anthropic não instalado: {exc}"}
    try:
        client = anthropic.Anthropic(timeout=timeout_s, max_retries=0)
    except anthropic.AnthropicError as exc:  # nenhuma credencial encontrada
        return {**_VAZIO, "status": API_CHAVE_AUSENTE,
                "erro": f"ANTHROPIC_API_KEY não definida (configure o arquivo .env): {exc}"}
    mensagens = mensagens_anthropic(prompt)

    retry = config.LLM_RETRY
    espera = float(retry["espera_inicial_s"])
    resp = None
    for tentativa in range(1, int(retry["tentativas"]) + 1):
        retentavel = False
        try:
            with client.messages.stream(model=model, max_tokens=config.CLAUDE_MAX_TOKENS,
                                        output_config={"effort": config.CLAUDE_ESFORCO},
                                        messages=mensagens) as stream:
                resp = stream.get_final_message()
            break
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as exc:
            status, erro = API_AUTENTICACAO, f"{type(exc).__name__}: {exc}"
        except anthropic.PaymentRequiredError as exc:
            status, erro = API_SEM_CREDITO, f"{type(exc).__name__}: {exc}"
        except anthropic.RateLimitError as exc:
            status, erro, retentavel = API_LIMITE, f"{type(exc).__name__}: {exc}", True
        except anthropic.BadRequestError as exc:
            sem_credito = "credit balance" in str(exc).lower()
            status = API_SEM_CREDITO if sem_credito else API_ERRO
            erro = f"{type(exc).__name__}: {exc}"
        except anthropic.APIStatusError as exc:  # 5xx, 529 (sobrecarga) e demais códigos
            status, erro = API_ERRO, f"{type(exc).__name__}: {exc}"
            retentavel = exc.status_code in CODIGOS_RETENTAVEIS | {529}
        except anthropic.APITimeoutError as exc:
            status, erro, retentavel = API_TIMEOUT, f"{type(exc).__name__}: {exc}", True
        except anthropic.APIConnectionError as exc:
            status, erro, retentavel = API_ERRO, f"{type(exc).__name__}: {exc}", True
        except Exception as exc:  # erro dentro do stream (ex.: overloaded_error) ou inesperado
            status, erro = API_ERRO, f"{type(exc).__name__}: {exc}"
            retentavel = "overload" in str(exc).lower() or _eh_falha_de_rede(exc)
        if not retentavel or tentativa == int(retry["tentativas"]):
            return {**_VAZIO, "tentativas": tentativa, "status": status, "erro": erro}
        _dormir(espera)
        espera *= float(retry["fator"])

    texto = "".join(b.text for b in resp.content if getattr(b, "type", None) == "text") or None
    uso = getattr(resp, "usage", None)
    return {"status": API_OK, "texto": texto, "modelo_versao": getattr(resp, "model", None),
            "finish_reason": getattr(resp, "stop_reason", None), "erro": None, "tentativas": tentativa,
            # output_tokens já inclui o raciocínio (cobrado como saída); a API não o separa.
            "tokens_entrada": getattr(uso, "input_tokens", None),
            "tokens_saida": getattr(uso, "output_tokens", None),
            "tokens_raciocinio": None}


def _call_gemini(prompt: str | list[dict], model: str | None, temperature: float | None,
                 timeout_s: float | None) -> dict:
    model = model or config.GEMINI_MODEL
    temperature = config.GEMINI_TEMPERATURE if temperature is None else temperature
    timeout_s = timeout_s or config.TIMEOUTS["llm"]
    vazio = {"texto": None, "modelo_versao": None, "finish_reason": None, "tentativas": 0,
             "tokens_entrada": None, "tokens_saida": None, "tokens_raciocinio": None}

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return {**vazio, "status": API_CHAVE_AUSENTE,
                "erro": "GEMINI_API_KEY não definida (configure o arquivo .env)."}
    try:
        from google import genai
        from google.genai import errors, types
    except ImportError as exc:
        return {**vazio, "status": API_SDK_AUSENTE, "erro": f"google-genai não instalado: {exc}"}

    retry = config.LLM_RETRY
    espera = float(retry["espera_inicial_s"])
    resp = None
    for tentativa in range(1, int(retry["tentativas"]) + 1):
        try:
            client = genai.Client(api_key=api_key,
                                  http_options=types.HttpOptions(timeout=int(timeout_s * 1000)))
            resp = client.models.generate_content(
                model=model, contents=_conteudos(prompt, types),
                config=types.GenerateContentConfig(temperature=temperature),
            )
            break
        except errors.APIError as exc:
            codigo = getattr(exc, "code", None)
            falha = {**vazio, "tentativas": tentativa,
                     "status": API_LIMITE if codigo == 429 else API_ERRO,
                     "erro": f"{type(exc).__name__}: {exc}"}
            retentavel = codigo in CODIGOS_RETENTAVEIS
        except Exception as exc:  # rede, timeout, erros inesperados do SDK
            falha = {**vazio, "tentativas": tentativa,
                     "status": API_TIMEOUT if _eh_timeout(exc) else API_ERRO,
                     "erro": f"{type(exc).__name__}: {exc}"}
            retentavel = _eh_falha_de_rede(exc)
        if not retentavel or tentativa == int(retry["tentativas"]):
            return falha
        _dormir(espera)
        espera *= float(retry["fator"])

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
    uso = getattr(resp, "usage_metadata", None)
    return {"status": API_OK, "texto": texto, "modelo_versao": getattr(resp, "model_version", None),
            "finish_reason": finish, "erro": None, "tentativas": tentativa,
            "tokens_entrada": getattr(uso, "prompt_token_count", None),
            "tokens_saida": getattr(uso, "candidates_token_count", None),
            "tokens_raciocinio": getattr(uso, "thoughts_token_count", None)}


def _gerar(conteudo: str | list[dict], prompt_registrado: str, run_dir: Path,
           prompt_versao: str) -> dict:
    """Chama a LLM com `conteudo`, extrai os blocos e salva os artefatos em run_dir."""
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "prompt.txt").write_text(prompt_registrado, encoding="utf-8")

    resp = call_llm(conteudo)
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
        "provedor": config.LLM_PROVEDOR,
        "modelo": config.LLM_MODELO,
        "modelo_versao": resp["modelo_versao"],
        "temperatura": config.LLM_TEMPERATURA,
        "esforco": config.LLM_ESFORCO,
        "prompt_versao": prompt_versao,
        "finish_reason": resp["finish_reason"],
        "tentativas_api": resp.get("tentativas"),
        "tokens_entrada": resp.get("tokens_entrada"),
        "tokens_saida": resp.get("tokens_saida"),
        "tokens_raciocinio": resp.get("tokens_raciocinio"),
        **blocos,
    }
    meta = {k: v for k, v in resultado.items() if k != "hcl"}
    (run_dir / "geracao.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2),
                                          encoding="utf-8")
    resultado["prompt"] = prompt_registrado
    resultado["texto"] = resp["texto"]
    return resultado


def generate(descricao: str, regiao: str, teto_usd: float, run_dir: str | Path,
             prompt_versao: str | None = None, piso_usd: float | None = None) -> dict:
    """Monta o prompt, chama a LLM, extrai os blocos e salva os artefatos em run_dir."""
    prompt_versao = prompt_versao or config.PROMPT_VERSION
    prompt = build_prompt(descricao, regiao, teto_usd, prompt_versao=prompt_versao,
                          piso_usd=piso_usd)
    return _gerar(prompt, prompt, Path(run_dir), prompt_versao)


def ajustar(conversa: list[dict], feedback: str, run_dir: str | Path,
            prompt_versao: str | None = None) -> dict:
    """Rodada de realimentação: reenvia a conversa anterior + o retorno da ferramenta.

    `conversa` é a lista de turnos já trocados ({"role": "user"|"model", "texto"}).
    prompt.txt da rodada guarda só o retorno enviado; conversa.json guarda tudo.
    """
    run_dir = Path(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    turnos = [*conversa, {"role": "user", "texto": feedback}]
    (run_dir / "conversa.json").write_text(json.dumps(turnos, ensure_ascii=False, indent=2),
                                           encoding="utf-8")
    return _gerar(turnos, feedback, run_dir, prompt_versao or config.PROMPT_VERSION)
