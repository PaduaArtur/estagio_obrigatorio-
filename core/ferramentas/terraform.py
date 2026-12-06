"""Terraform: `init -backend=false` + `validate -json` e plano com provider simulado.

Nada é provisionado. O plano de execução é gerado por `terraform test` com
`command = plan` e `mock_provider` para cada provider usado: a CLI do Terraform
monta o plano (referências entre recursos, ciclos, count/for_each, tipos) sem
credenciais e sem consultar o Azure.
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import config
from core import runner
from core.runner import ERRO, FALHOU, OK, step_result

ARQUIVO_TESTE_PLANO = Path("tests") / "plano_simulado.tftest.hcl"
# Valores fictícios para variáveis sem default (só existem no plano simulado).
_UUID_FICTICIO = "00000000-0000-0000-0000-000000000000"
_SENHA_FICTICIA = "Senha#Ficticia2026"

# Sem valores definidos, o provider simulado preenche os atributos de data
# sources com textos aleatórios de 8 caracteres, e o provider recusa onde exige
# UUID ou ID do Azure (ex.: tenant_id do Key Vault, scope de role assignment).
# Isso reprovaria código correto. Para os data sources de identidade mais
# usados, o plano recebe valores fictícios no formato certo (conferido com o
# Terraform real em azurerm 3.x e 4.x, azuread 3.x e http 3.x).
_TENANT = "00000000-0000-0000-0000-000000000001"
_ASSINATURA = "00000000-0000-0000-0000-000000000002"
_CLIENTE = "00000000-0000-0000-0000-000000000003"
_OBJETO = "00000000-0000-0000-0000-000000000004"
_PAPEL = "00000000-0000-0000-0000-000000000005"
MOCK_DADOS: dict[str, dict[str, str]] = {
    "azurerm_client_config": {"tenant_id": _TENANT, "subscription_id": _ASSINATURA,
                              "client_id": _CLIENTE, "object_id": _OBJETO},
    "azurerm_subscription": {"id": f"/subscriptions/{_ASSINATURA}", "subscription_id": _ASSINATURA,
                             "tenant_id": _TENANT, "display_name": "assinatura-ficticia"},
    "azurerm_role_definition": {
        "id": f"/subscriptions/{_ASSINATURA}/providers/Microsoft.Authorization/roleDefinitions/{_PAPEL}",
        "role_definition_id": _PAPEL},
    "azuread_client_config": {"tenant_id": _TENANT, "client_id": _CLIENTE, "object_id": _OBJETO},
    "http": {"response_body": "203.0.113.10"},
}
# Texto aleatório do provider simulado citado num erro (ex.: 'got z3jex5r2', 'parse "f7j1y2p7"').
_VALOR_SIMULADO_RE = re.compile(r'(?:got|parse|parsing)\s+"?([a-z0-9]{8})\b"?')


def _env() -> dict[str, str]:
    config.TF_PLUGIN_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    return {
        "TF_PLUGIN_CACHE_DIR": str(config.TF_PLUGIN_CACHE_DIR),
        # Sem isto, pastas sem .terraform.lock.hcl não reutilizam o cache.
        "TF_PLUGIN_CACHE_MAY_BREAK_DEPENDENCY_LOCK_FILE": "1",
        "TF_IN_AUTOMATION": "1",
        "CHECKPOINT_DISABLE": "1",
    }


def validate(pasta: str | Path, out_dir: str | Path | None = None) -> dict:
    pasta = Path(pasta)
    out = Path(out_dir) if out_dir else pasta
    env = _env()

    init = runner.run_command([config.TERRAFORM_BIN, "init", "-backend=false", "-input=false", "-no-color"],
                              cwd=pasta, timeout=config.TIMEOUTS["terraform_init"], extra_env=env)
    runner.gravar(out / "terraform_init.log", init["stdout"] + init["stderr"])
    if init["status"] != OK:
        return step_result(init["status"], {"etapa": "init", "valid": False}, init["erro"])
    if init["returncode"] != 0:
        return step_result(FALHOU, {"etapa": "init", "valid": False},
                           "terraform init falhou: " + runner.resumo(init["stderr"] or init["stdout"]))

    val = runner.run_command([config.TERRAFORM_BIN, "validate", "-json", "-no-color"],
                             cwd=pasta, timeout=config.TIMEOUTS["terraform_validate"], extra_env=env)
    if val["status"] != OK:
        return step_result(val["status"], {"etapa": "validate", "valid": False}, val["erro"])
    runner.gravar(out / "terraform_validate.json", val["stdout"])
    try:
        data = runner.carregar_json(val["stdout"])
    except ValueError as exc:
        return step_result(ERRO, {"etapa": "validate", "valid": False},
                           f"Saída de terraform validate -json ilegível ({exc}): "
                           + runner.resumo(val["stderr"] or val["stdout"]))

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
# Plano de execução com provider simulado
# ---------------------------------------------------------------------------

def _valor_ficticio(nome: str, tipo: str | None) -> str:
    """Literal HCL fictício compatível com o tipo declarado da variável."""
    tipo = (tipo or "string").strip().removeprefix("${").removesuffix("}").strip()
    nome_l = nome.lower()
    # Nomes de rede recebem valores no formato que o provider valida (IP, CIDR).
    eh_ip = re.search(r"(^|_)ips?(_|$)|ip_address", nome_l)
    eh_rede = re.search(r"cidr|prefix|address_space|subnet_range|ip_range", nome_l)
    if tipo.startswith(("list", "set", "tuple")):
        if eh_rede:
            return '["10.0.0.0/16"]'
        if eh_ip:
            return '["203.0.113.10"]'
        return "[]"
    if tipo.startswith(("map", "object")):
        return "{}"
    if tipo == "number":
        return "1"
    if tipo == "bool":
        return "true"
    if re.search(r"(tenant|subscription|object|client|principal)_?id", nome_l):
        return f'"{_UUID_FICTICIO}"'
    if any(p in nome_l for p in ("password", "senha", "secret", "segredo")):
        return f'"{_SENHA_FICTICIA}"'
    # Certificado ou conteúdo em base64 (ex.: PFX do listener HTTPS): o provider exige base64.
    if re.search(r"base64|pfx|pem|cert(ificate)?(_data|_content|_body)?$", nome_l):
        return '"ZmljdGljaW8="'  # "ficticio" em base64
    if eh_rede:
        return '"10.0.0.0/16"'
    if eh_ip:
        return '"203.0.113.10"'
    if re.search(r"location|region|regiao", nome_l):
        return f'"{config.REGION}"'
    if "email" in nome_l:
        return '"ficticio@example.com"'
    return f'"ficticio-{re.sub(r"[^a-z0-9-]", "-", nome_l)[:40]}"'


def _ler_configuracao(pasta: Path) -> tuple[dict[str, str | None], set[str], set[tuple[str, str]], set[str]]:
    """(variáveis sem default -> tipo, providers usados, (provider, alias) declarados, data sources usados)."""
    from core.componentes import _OPCOES, _como_dicts, hcl2  # mesmo parser da comparação estrutural

    if hcl2 is None:
        raise ValueError("python-hcl2 não instalado")
    variaveis: dict[str, str | None] = {}
    providers: set[str] = set()
    aliases: set[tuple[str, str]] = set()
    dados: set[str] = set()
    for arquivo in sorted(pasta.glob("*.tf")):
        try:
            doc = hcl2.loads(arquivo.read_text(encoding="utf-8"), serialization_options=_OPCOES)
        except Exception as exc:
            raise ValueError(f"{arquivo.name}: {exc}") from exc
        for bloco in _como_dicts(doc.get("variable")):
            for nome, corpo in bloco.items():
                if nome.startswith("__"):
                    continue
                corpo = corpo if isinstance(corpo, dict) else {}
                if "default" not in corpo:
                    tipo = corpo.get("type")
                    variaveis[nome] = tipo if isinstance(tipo, str) else None
        for chave in ("resource", "data"):
            for bloco in _como_dicts(doc.get(chave)):
                for tipo in bloco:
                    if not tipo.startswith("__"):
                        providers.add(tipo.strip('"').split("_", 1)[0])
                        if chave == "data":
                            dados.add(tipo.strip('"'))
        for bloco in _como_dicts(doc.get("terraform")):
            for req in _como_dicts(bloco.get("required_providers")):
                providers.update(k for k in req if not k.startswith("__"))
        for bloco in _como_dicts(doc.get("provider")):
            for nome, corpo in bloco.items():
                if nome.startswith("__"):
                    continue
                providers.add(nome)
                for c in _como_dicts(corpo):
                    if isinstance(c.get("alias"), str):
                        aliases.add((nome, c["alias"].strip('"')))
    providers.discard("terraform")  # recursos embutidos (terraform_data)
    return variaveis, providers, aliases, dados


def _bloco_mock(provider: str, dados: set[str], alias: str | None = None) -> str:
    corpo = [f'  alias = "{alias}"'] if alias else []
    for tipo in sorted(dados):
        if tipo in MOCK_DADOS and tipo.split("_", 1)[0] == provider:
            corpo += [f'  mock_data "{tipo}" {{', "    defaults = {"]
            corpo += [f'      {k} = "{v}"' for k, v in MOCK_DADOS[tipo].items()]
            corpo += ["    }", "  }"]
    if not corpo:
        return f'mock_provider "{provider}" {{}}'
    return "\n".join([f'mock_provider "{provider}" {{', *corpo, "}"])


def arquivo_teste_plano(variaveis: dict[str, str | None], providers: set[str],
                        aliases: set[tuple[str, str]] = frozenset(),
                        dados: set[str] = frozenset()) -> str:
    linhas = ["# Gerado pela ferramenta: plano com provider simulado.",
              "# Nenhuma credencial é usada e nenhum recurso é criado.", ""]
    for p in sorted(providers):
        linhas.append(_bloco_mock(p, dados))
    for p, alias in sorted(aliases):
        linhas.append(_bloco_mock(p, dados, alias))
    if variaveis:
        linhas += ["", "variables {"]
        linhas += [f"  {nome} = {_valor_ficticio(nome, tipo)}" for nome, tipo in sorted(variaveis.items())]
        linhas.append("}")
    linhas += ["", 'run "plano_simulado" {', "  command = plan", "}", ""]
    return "\n".join(linhas)


def interpretar_saida_teste(texto: str) -> dict:
    """Lê as linhas JSON de `terraform test -json`: resumo e diagnósticos."""
    resumo, diagnosticos = None, []
    for linha in (texto or "").splitlines():
        linha = linha.strip()
        if not linha.startswith("{"):
            continue
        try:
            msg = json.loads(linha)
        except json.JSONDecodeError:
            continue
        if msg.get("type") == "test_summary":
            resumo = msg.get("test_summary") or {}
        elif msg.get("type") == "diagnostic":
            d = msg.get("diagnostic") or {}
            diagnosticos.append({"severity": d.get("severity"), "summary": d.get("summary"),
                                 "detail": d.get("detail")})
    return {"resumo": resumo, "diagnostics": diagnosticos}


def plano_simulado(pasta: str | Path, out_dir: str | Path | None = None) -> dict:
    """Gera o plano de execução com provider simulado. Requer o init já feito (validate)."""
    pasta = Path(pasta)
    out = Path(out_dir) if out_dir else pasta
    try:
        variaveis, providers, aliases, dados_usados = _ler_configuracao(pasta)
    except ValueError as exc:
        return step_result(ERRO, {"etapa": "plan"}, f"Não foi possível ler o HCL para o plano: {exc}")
    runner.gravar(pasta / ARQUIVO_TESTE_PLANO, arquivo_teste_plano(variaveis, providers, aliases, dados_usados))

    res = runner.run_command([config.TERRAFORM_BIN, "test", "-json", "-no-color"], cwd=pasta,
                             timeout=config.TIMEOUTS["terraform_plan"], extra_env=_env())
    if res["status"] != OK:
        return step_result(res["status"], {"etapa": "plan"}, res["erro"])
    runner.gravar(out / "terraform_plan.jsonl", res["stdout"] + res["stderr"])
    saida = interpretar_saida_teste(res["stdout"])
    dados = {"etapa": "plan", "providers_simulados": sorted(providers),
             "variaveis_ficticias": sorted(variaveis), **saida}
    status = (saida["resumo"] or {}).get("status")
    if status == "pass":
        return step_result(OK, dados)
    if status in ("fail", "error"):
        simulados = valores_simulados_nos_erros(saida["diagnostics"], pasta)
        if simulados:
            # Inconclusivo: o erro vem de um valor inventado pelo provider simulado, não do código.
            dados["valores_simulados"] = simulados
            return step_result(ERRO, dados, "Plano inconclusivo: o provider simulado gerou valores "
                               f"fora do formato exigido ({', '.join(simulados)}); não é erro do código.")
        erros = [d["summary"] for d in saida["diagnostics"] if d["severity"] == "error" and d["summary"]]
        return step_result(FALHOU, dados, "; ".join(erros) or "terraform plan (simulado) falhou.")
    return step_result(ERRO, dados, "Saída de terraform test sem resumo: "
                       + runner.resumo(res["stderr"] or res["stdout"]))


def valores_simulados_nos_erros(diagnosticos: list[dict], pasta: str | Path) -> list[str]:
    """Valores inventados pela simulação citados nos erros: textos aleatórios do provider
    simulado (ausentes do código) e valores fictícios dados pela ferramenta às variáveis."""
    codigo = "".join(a.read_text(encoding="utf-8", errors="replace") for a in Path(pasta).glob("*.tf"))
    achados = []
    for d in diagnosticos:
        if d.get("severity") != "error":
            continue
        texto = f"{d.get('summary') or ''} {d.get('detail') or ''}"
        # Valor fictício que a própria ferramenta deu a uma variável obrigatória.
        for valor in re.findall(r"ficticio-[a-z0-9-]+", texto):
            if valor not in achados:
                achados.append(valor)
        for valor in _VALOR_SIMULADO_RE.findall(texto):
            if (re.search(r"[a-z]", valor) and re.search(r"[0-9]", valor) and valor not in codigo
                    and valor not in achados):
                achados.append(valor)
    return achados


def limpar(pasta: str | Path) -> None:
    """Apaga .terraform/ (cópia do provider, ~230 MB no Windows); o lock file fica."""
    alvo = Path(pasta) / ".terraform"
    if alvo.is_dir():
        shutil.rmtree(alvo, ignore_errors=True)
