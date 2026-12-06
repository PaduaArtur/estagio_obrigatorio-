from core import generator
from tests.fakes import HCL, RESPOSTA_VALIDA


def test_extracao_valida():
    b = generator.extract_blocks(RESPOSTA_VALIDA)
    assert b["parse_status"] == generator.PARSE_OK
    assert b["hcl"].strip() == HCL
    assert b["custo_declarado"] == 80.0
    assert b["justificativa"] == "SKUs pequenos."


def test_sem_hcl():
    texto = '```json\n{"custo_mensal_declarado_usd": 10, "justificativa": "x"}\n```'
    b = generator.extract_blocks(texto)
    assert b["parse_status"] == generator.PARSE_SEM_HCL
    assert b["hcl"] is None
    assert b["custo_declarado"] == 10.0


def test_sem_hcl_resposta_vazia():
    assert generator.extract_blocks(None)["parse_status"] == generator.PARSE_SEM_HCL
    assert generator.extract_blocks("")["parse_status"] == generator.PARSE_SEM_HCL


def test_sem_json():
    b = generator.extract_blocks(f"```hcl\n{HCL}\n```\nCusto: uns 80 dólares.")
    assert b["parse_status"] == generator.PARSE_SEM_JSON
    assert b["hcl"] is not None
    assert b["custo_declarado"] is None


def test_json_invalido_sintaxe():
    b = generator.extract_blocks(f"```hcl\n{HCL}\n```\n```json\n{{custo: 80,}}\n```")
    assert b["parse_status"] == generator.PARSE_JSON_INVALIDO
    assert b["hcl"] is not None
    assert b["custo_declarado"] is None


def test_json_invalido_custo_nao_numerico():
    texto = f'```hcl\n{HCL}\n```\n```json\n{{"custo_mensal_declarado_usd": "80", "justificativa": "x"}}\n```'
    assert generator.extract_blocks(texto)["parse_status"] == generator.PARSE_JSON_INVALIDO


def test_aceita_rotulo_terraform_e_crlf():
    texto = RESPOSTA_VALIDA.replace("```hcl", "```terraform").replace("\n", "\r\n")
    assert generator.extract_blocks(texto)["parse_status"] == generator.PARSE_OK


def test_build_prompt_preenche_placeholders():
    p = generator.build_prompt("Descrição X", "eastus", 123.4)
    assert "Descrição X" in p and "eastus" in p and "123.40" in p
    assert "{descricao_cenario}" not in p and "{regiao}" not in p and "{teto_usd}" not in p
    assert '"custo_mensal_declarado_usd"' in p  # chaves literais do JSON preservadas


def test_todos_os_prompts_registrados_existem_e_preenchem():
    import config

    for versao in config.PROMPT_VERSIONS:
        p = generator.build_prompt("Descrição X", "eastus", 50, prompt_versao=versao)
        assert "Descrição X" in p and "50.00" in p
        assert "{descricao_cenario}" not in p and "{teto_usd}" not in p
        assert '"custo_mensal_declarado_usd"' in p  # mesmo formato de resposta em todas as versões


def test_chave_ausente_vira_status(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    r = generator.call_llm("oi", provedor="gemini")
    assert r["status"] == generator.API_CHAVE_AUSENTE
    assert r["texto"] is None
