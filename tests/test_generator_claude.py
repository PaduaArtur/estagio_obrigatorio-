"""call_llm com o provedor Anthropic e a SDK simulada: novas tentativas, tokens, conversa."""
from types import SimpleNamespace

import pytest

import config
from core import generator
from tests.fakes import RESPOSTA_VALIDA

anthropic = pytest.importorskip("anthropic")
httpx2 = pytest.importorskip("httpx2")


def _resposta(texto=RESPOSTA_VALIDA, stop="end_turn"):
    return SimpleNamespace(
        content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=texto)],
        model="claude-haiku-5-5", stop_reason=stop,
        usage=SimpleNamespace(input_tokens=1500, output_tokens=900),
    )


def _erro(classe, codigo, mensagem="falha simulada"):
    req = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    return classe(mensagem, response=httpx2.Response(codigo, request=req), body=None)


class _Stream:
    def __init__(self, item):
        self.item = item

    def __enter__(self):
        if isinstance(self.item, Exception):
            raise self.item
        return self

    def __exit__(self, *a):
        return False

    def get_final_message(self):
        return self.item


class _ClienteFalso:
    roteiro: list = []
    chamadas: list = []

    def __init__(self, **kwargs):
        _ClienteFalso.opcoes = kwargs
        self.messages = self

    def stream(self, **kwargs):
        _ClienteFalso.chamadas.append(kwargs)
        return _Stream(_ClienteFalso.roteiro.pop(0))


@pytest.fixture
def sdk(monkeypatch):
    monkeypatch.setattr(config, "LLM_PROVEDOR", "anthropic")
    monkeypatch.setattr(anthropic, "Anthropic", _ClienteFalso)
    esperas = []
    monkeypatch.setattr(generator, "_dormir", esperas.append)
    monkeypatch.setattr(config, "LLM_RETRY", {"tentativas": 3, "espera_inicial_s": 5.0, "fator": 2.0})
    _ClienteFalso.chamadas = []
    return esperas


def test_sucesso_com_tokens_e_esforco(sdk):
    _ClienteFalso.roteiro = [_resposta()]
    r = generator.call_llm("oi")
    assert r["status"] == generator.API_OK
    assert r["texto"] == RESPOSTA_VALIDA  # só os blocos de texto, sem o raciocínio
    assert (r["tokens_entrada"], r["tokens_saida"], r["tokens_raciocinio"]) == (1500, 900, None)
    assert r["modelo_versao"] == "claude-haiku-5-5" and r["finish_reason"] == "end_turn"
    chamada = _ClienteFalso.chamadas[0]
    assert chamada["model"] == config.CLAUDE_MODEL
    assert chamada["output_config"] == {"effort": config.CLAUDE_ESFORCO}
    assert "temperature" not in chamada
    assert _ClienteFalso.opcoes["max_retries"] == 0  # novas tentativas ficam com a ferramenta


def test_sobrecarga_529_e_429_sao_repetidos(sdk):
    _ClienteFalso.roteiro = [_erro(anthropic.OverloadedError, 529), _erro(anthropic.RateLimitError, 429),
                             _resposta()]
    r = generator.call_llm("oi")
    assert r["status"] == generator.API_OK and r["tentativas"] == 3
    assert sdk == [5.0, 10.0]


def test_credito_esgotado_e_fatal_e_nao_repete(sdk):
    _ClienteFalso.roteiro = [_erro(anthropic.PaymentRequiredError, 402)]
    r = generator.call_llm("oi")
    assert r["status"] == generator.API_SEM_CREDITO and r["tentativas"] == 1 and sdk == []


def test_saldo_insuficiente_em_400(sdk):
    _ClienteFalso.roteiro = [_erro(anthropic.BadRequestError, 400, "Your credit balance is too low")]
    assert generator.call_llm("oi")["status"] == generator.API_SEM_CREDITO


def test_chave_invalida(sdk):
    _ClienteFalso.roteiro = [_erro(anthropic.AuthenticationError, 401)]
    assert generator.call_llm("oi")["status"] == generator.API_AUTENTICACAO


def test_sem_credencial(monkeypatch):
    monkeypatch.setattr(config, "LLM_PROVEDOR", "anthropic")

    def explode(**kwargs):
        raise anthropic.AnthropicError("Could not resolve authentication method")

    monkeypatch.setattr(anthropic, "Anthropic", explode)
    assert generator.call_llm("oi")["status"] == generator.API_CHAVE_AUSENTE


def test_conversa_vira_user_assistant(sdk, tmp_path):
    _ClienteFalso.roteiro = [_resposta()]
    conversa = [{"role": "user", "texto": "prompt"}, {"role": "model", "texto": "resposta 1"}]
    r = generator.ajustar(conversa, "custo acima do teto", tmp_path / "r1", "generation_v3")
    msgs = _ClienteFalso.chamadas[0]["messages"]
    assert [m["role"] for m in msgs] == ["user", "assistant", "user"]
    assert msgs[-1]["content"] == "custo acima do teto"
    assert r["modelo"] == config.CLAUDE_MODEL and r["esforco"] == config.CLAUDE_ESFORCO
    assert r["temperatura"] == config.CLAUDE_TEMPERATURA_PADRAO


def test_resposta_vazia_nao_gera_dois_turnos_user_seguidos():
    """Resposta cortada no limite de tokens não entra na conversa; o feedback seguinte se une ao prompt."""
    conversa = [{"role": "user", "texto": "prompt"}, {"role": "user", "texto": "faltou o bloco hcl"}]
    msgs = generator.mensagens_anthropic(conversa)
    assert msgs == [{"role": "user", "content": "prompt\n\nfaltou o bloco hcl"}]
    conversa += [{"role": "model", "texto": "r"}, {"role": "user", "texto": "f"}]
    assert [m["role"] for m in generator.mensagens_anthropic(conversa)] == ["user", "assistant", "user"]


def test_limite_de_saida_enviado(sdk):
    _ClienteFalso.roteiro = [_resposta()]
    generator.call_llm("oi")
    assert _ClienteFalso.chamadas[0]["max_tokens"] == config.CLAUDE_MAX_TOKENS == 96000
