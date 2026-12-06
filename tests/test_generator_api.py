"""call_llm com o SDK simulado: novas tentativas, tokens e conversa com vários turnos."""
from types import SimpleNamespace

import pytest

import config
from core import generator
from tests.fakes import RESPOSTA_VALIDA

genai = pytest.importorskip("google.genai")
from google.genai import errors  # noqa: E402


def _resposta(texto=RESPOSTA_VALIDA):
    return SimpleNamespace(
        text=texto, model_version="gemini-teste-002",
        candidates=[SimpleNamespace(finish_reason="STOP")],
        usage_metadata=SimpleNamespace(prompt_token_count=1200, candidates_token_count=800,
                                       thoughts_token_count=300),
    )


class _ClienteFalso:
    """Substitui genai.Client; `roteiro` é a sequência de exceções/respostas."""

    roteiro: list = []
    recebidos: list = []

    def __init__(self, *a, **k):
        self.models = self

    def generate_content(self, model, contents, config):
        _ClienteFalso.recebidos.append(contents)
        item = _ClienteFalso.roteiro.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


@pytest.fixture
def sdk(monkeypatch):
    monkeypatch.setattr(config, "LLM_PROVEDOR", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "chave-de-teste")
    monkeypatch.setattr(genai, "Client", _ClienteFalso)
    esperas = []
    monkeypatch.setattr(generator, "_dormir", esperas.append)
    monkeypatch.setattr(config, "LLM_RETRY", {"tentativas": 3, "espera_inicial_s": 5.0, "fator": 2.0})
    _ClienteFalso.recebidos = []
    return esperas


def _erro(codigo):
    return errors.APIError(codigo, {"error": {"code": codigo, "message": "falha simulada"}})


def test_503_seguido_de_sucesso(sdk):
    _ClienteFalso.roteiro = [_erro(503), _erro(429), _resposta()]
    r = generator.call_llm("oi")
    assert r["status"] == generator.API_OK
    assert r["tentativas"] == 3
    assert sdk == [5.0, 10.0]  # espera crescente
    assert (r["tokens_entrada"], r["tokens_saida"], r["tokens_raciocinio"]) == (1200, 800, 300)
    assert r["modelo_versao"] == "gemini-teste-002"


def test_429_esgota_tentativas(sdk):
    _ClienteFalso.roteiro = [_erro(429), _erro(429), _erro(429)]
    r = generator.call_llm("oi")
    assert r["status"] == generator.API_LIMITE
    assert r["tentativas"] == 3 and r["texto"] is None


def test_erro_400_nao_e_repetido(sdk):
    _ClienteFalso.roteiro = [_erro(400)]
    r = generator.call_llm("oi")
    assert r["status"] == generator.API_ERRO and r["tentativas"] == 1
    assert sdk == []


def test_falha_de_rede_e_repetida(sdk):
    _ClienteFalso.roteiro = [ConnectionError("rede caiu"), _resposta()]
    r = generator.call_llm("oi")
    assert r["status"] == generator.API_OK and r["tentativas"] == 2


def test_ajustar_envia_a_conversa_e_salva_artefatos(sdk, tmp_path):
    _ClienteFalso.roteiro = [_resposta()]
    conversa = [{"role": "user", "texto": "prompt inicial"}, {"role": "model", "texto": "resposta 1"}]
    r = generator.ajustar(conversa, "custo acima do teto", tmp_path / "r1", "generation_v3")

    enviados = _ClienteFalso.recebidos[0]
    assert [c.role for c in enviados] == ["user", "model", "user"]
    assert enviados[-1].parts[0].text == "custo acima do teto"
    assert r["parse_status"] == "ok" and r["tokens_entrada"] == 1200
    for nome in ("prompt.txt", "resposta_bruta.txt", "main.tf", "geracao.json", "conversa.json"):
        assert (tmp_path / "r1" / nome).exists(), nome
    assert (tmp_path / "r1" / "prompt.txt").read_text(encoding="utf-8") == "custo acima do teto"


def test_prompt_v3_preenche_piso():
    p = generator.build_prompt("Cenário", "eastus", 100, prompt_versao="generation_v3", piso_usd=85)
    assert "US$ 85.00" in p and "US$ 100.00" in p
    assert "{piso_usd}" not in p
