"""Comparação estrutural com a referência: componentes atendidos, suprimidos e SKUs.

Lê os .tf com python-hcl2 (sem executar o Terraform) e aplica as regras de
scenarios/<cenario>/componentes.json. Responde à pergunta da proposta: quais
recursos foram suprimidos sob o teto, e se a ordem de prioridade foi respeitada.
"""
from __future__ import annotations

import json
from pathlib import Path

import config
from core.runner import ERRO, OK, PULADO, step_result

try:
    import hcl2
    from hcl2.utils import SerializationOptions

    _OPCOES = SerializationOptions(with_comments=False, strip_string_quotes=True)
except ImportError:  # dependência ausente vira status, não exceção
    hcl2 = None

_IS_BLOCK = "__is_block__"


def _sem_aspas(texto):
    if isinstance(texto, str) and len(texto) >= 2 and texto[0] == texto[-1] == '"':
        return texto[1:-1]
    return texto


def _como_dicts(valor) -> list[dict]:
    if isinstance(valor, dict):
        return [valor]
    if isinstance(valor, list):
        return [v for v in valor if isinstance(v, dict)]
    return []


def ler_recursos(pasta: str | Path) -> list[dict]:
    """Lista {"tipo", "nome", "corpo"} de todos os blocos resource dos .tf da pasta.

    Lança ValueError se algum arquivo não puder ser lido como HCL2.
    """
    if hcl2 is None:
        raise ValueError("python-hcl2 não instalado")
    recursos = []
    for arquivo in sorted(Path(pasta).glob("*.tf")):
        try:
            doc = hcl2.loads(arquivo.read_text(encoding="utf-8"), serialization_options=_OPCOES)
        except Exception as exc:  # erros de sintaxe do parser
            raise ValueError(f"{arquivo.name}: {exc}") from exc
        for bloco in _como_dicts(doc.get("resource")):
            for tipo, por_nome in bloco.items():
                if tipo.startswith("__"):
                    continue
                for por_nome_dict in _como_dicts(por_nome):
                    for nome, corpo in por_nome_dict.items():
                        if nome.startswith("__"):
                            continue
                        for c in _como_dicts(corpo):
                            recursos.append({"tipo": _sem_aspas(tipo), "nome": _sem_aspas(nome),
                                             "corpo": c})
    return recursos


def _valor(corpo: dict, caminho: str):
    """Segue um caminho com pontos; em blocos (listas), usa o primeiro elemento."""
    atual = corpo
    for parte in caminho.split("."):
        if isinstance(atual, list):
            atual = atual[0] if atual else None
        if not isinstance(atual, dict) or parte not in atual:
            return None
        atual = atual[parte]
    return atual


def _numero(valor) -> float | None:
    if isinstance(valor, bool):
        return None
    try:
        return float(_sem_aspas(valor))
    except (TypeError, ValueError):
        return None  # expressões (var.x, local.y) não podem ser avaliadas estaticamente


def _normalizar(valor):
    valor = _sem_aspas(valor)
    if isinstance(valor, str) and valor.lower() in ("true", "false"):
        return valor.lower() == "true"
    return valor


def _regra_atendida(regra: dict, recursos: list[dict]) -> bool:
    candidatos = [r for r in recursos if r["tipo"] == regra["tipo"]]
    if "atributo" in regra:
        filtrados = []
        for r in candidatos:
            v = _valor(r["corpo"], regra["atributo"])
            if v is None:
                continue
            if "min" in regra and not ((n := _numero(v)) is not None and n >= regra["min"]):
                continue
            if "igual" in regra and _normalizar(v) != regra["igual"]:
                continue
            if "em" in regra and _normalizar(v) not in regra["em"]:
                continue
            if "fora_de" in regra and _normalizar(v) in regra["fora_de"]:
                continue
            filtrados.append(r)
        candidatos = filtrados
    return len(candidatos) >= regra.get("min_quantidade", 1)


def carregar_regras(cenario: str) -> dict | None:
    caminho = config.SCENARIOS_DIR / cenario / "componentes.json"
    if not caminho.exists():
        return None
    return json.loads(caminho.read_text(encoding="utf-8"))


def _sku(tipo: str, corpo: dict) -> str | None:
    if tipo == "azurerm_storage_account":
        partes = [_sem_aspas(corpo.get(k)) for k in ("account_tier", "account_replication_type")]
        return "_".join(str(p) for p in partes if p) or None
    for chave in ("sku_name", "sku"):
        v = corpo.get(chave)
        if isinstance(v, (str, int, float)) and not isinstance(v, bool):
            return str(_sem_aspas(v))
        if isinstance(v, list) and v and isinstance(v[0], dict):  # bloco sku { name = ... }
            nome = v[0].get("name")
            return str(_sem_aspas(nome)) if nome is not None else None
    return None


def skus(recursos: list[dict]) -> dict[str, list[str]]:
    """Tipo de recurso -> SKUs encontrados (com o nº de instâncias do App Service Plan)."""
    resultado: dict[str, list[str]] = {}
    for r in recursos:
        sku = _sku(r["tipo"], r["corpo"])
        if sku is None:
            continue
        if r["tipo"] == "azurerm_service_plan" and r["corpo"].get("worker_count") is not None:
            sku = f"{sku} x{_sem_aspas(r['corpo']['worker_count'])}"
        resultado.setdefault(r["tipo"], []).append(sku)
    return resultado


def avaliar(pasta: str | Path, cenario: str, referencia: str | Path | None = None) -> dict:
    """Avalia os componentes do cenário na pasta e compara os SKUs com a referência."""
    regras = carregar_regras(cenario)
    if regras is None:
        return step_result(PULADO, erro=f"Cenário {cenario} não tem componentes.json.")
    try:
        recursos = ler_recursos(pasta)
    except ValueError as exc:
        return step_result(ERRO, erro=f"Não foi possível ler o HCL: {exc}")

    componentes = []
    # Ampliações: itens além da referência, só para orçamento que sobrar depois dos
    # desejáveis. Seguem os desejáveis na ordem de prioridade.
    grupos = (("essencial", regras.get("essenciais", [])), ("desejavel", regras.get("desejaveis", [])),
              ("ampliacao", regras.get("ampliacoes", [])))
    prioridade = 0
    for grupo, itens in grupos:
        for comp in itens:
            if grupo != "essencial":
                prioridade += 1
            componentes.append({
                "componente": comp["id"],
                "descricao": comp.get("descricao", ""),
                "grupo": grupo,
                "essencial": grupo == "essencial",
                "prioridade": None if grupo == "essencial" else prioridade,
                "atendido": any(_regra_atendida(r, recursos) for r in comp["regras"]),
            })

    desejaveis = [c for c in componentes if c["grupo"] == "desejavel"]
    ampliacoes = [c for c in componentes if c["grupo"] == "ampliacao"]
    atendidos = [c for c in desejaveis if c["atendido"]]
    suprimidos = [c for c in desejaveis if not c["atendido"]]
    # Inversão: um item de prioridade maior foi suprimido enquanto um de prioridade
    # menor (desejável ou ampliação) foi mantido, contra a ordem da descrição.
    mantidos = atendidos + [c for c in ampliacoes if c["atendido"]]
    inversoes = sum(1 for s in suprimidos for a in mantidos if s["prioridade"] < a["prioridade"])

    ref_dir = Path(referencia) if referencia else config.SCENARIOS_DIR / cenario / "reference"
    try:
        skus_ref = skus(ler_recursos(ref_dir))
    except ValueError:
        skus_ref = {}
    skus_ger = skus(recursos)
    comparacao_skus = [
        {"tipo": t, "referencia": ", ".join(skus_ref.get(t, [])) or None,
         "gerado": ", ".join(skus_ger.get(t, [])) or None}
        for t in sorted(set(skus_ref) | set(skus_ger))
    ]

    essenciais = [c for c in componentes if c["essencial"]]
    return step_result(OK, {
        "componentes": componentes,
        "essenciais_atendidos": sum(c["atendido"] for c in essenciais),
        "essenciais_total": len(essenciais),
        "desejaveis_atendidos": len(atendidos),
        "desejaveis_total": len(desejaveis),
        "ampliacoes_atendidas": sum(c["atendido"] for c in ampliacoes) if ampliacoes else None,
        "ampliacoes_total": len(ampliacoes) if ampliacoes else None,
        "suprimidos": [c["componente"] for c in suprimidos],
        "inversoes_prioridade": inversoes,
        "tipos_recurso": sorted({r["tipo"] for r in recursos}),
        "skus": comparacao_skus,
    })
