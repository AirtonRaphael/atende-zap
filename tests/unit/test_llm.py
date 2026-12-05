import json

import httpx
import pytest

from app.core.config import Settings
from app.llm import FakeLLM, FallbackLLM, GroqLLM, LLMError, OllamaLLM, criar_llm

MSGS = [{"role": "system", "content": "regras"}, {"role": "user", "content": "oi"}]


def _client(handler, base_url="http://llm") -> httpx.Client:
    return httpx.Client(base_url=base_url, transport=httpx.MockTransport(handler))


def _json(dados, status=200):
    return lambda req: httpx.Response(status, json=dados)


# Ollama
def test_ollama_monta_payload_e_le_resposta():
    vistos = {}

    def handler(req: httpx.Request) -> httpx.Response:
        vistos["path"] = req.url.path
        vistos["body"] = json.loads(req.content)
        return httpx.Response(200, json={"message": {"role": "assistant", "content": " Olá! "}})

    llm = OllamaLLM("http://llm", "qwen", temperatura=0.1, max_tokens=50, client=_client(handler))
    assert llm.responder(MSGS) == "Olá!"
    assert vistos["path"] == "/api/chat"
    assert vistos["body"] == {
        "model": "qwen", "messages": MSGS, "stream": False,
        "options": {"temperature": 0.1, "num_predict": 50},
    }


@pytest.mark.parametrize(
    ("handler", "trecho"),
    [
        (_json({"erro": "x"}, 500), "HTTP 500"),
        (_json({"sem": "message"}), "formato inesperado"),
        (_json({"message": {"content": "   "}}), "resposta vazia"),
        (lambda r: httpx.Response(200, content=b"nao e json"), "JSONDecodeError"),
    ],
)
def test_ollama_erros_viram_llmerror(handler, trecho):
    llm = OllamaLLM("http://llm", "qwen", client=_client(handler))
    with pytest.raises(LLMError, match=trecho):
        llm.responder(MSGS)


def test_ollama_timeout():
    def handler(req):
        raise httpx.ReadTimeout("lento", request=req)

    with pytest.raises(LLMError, match="timeout"):
        OllamaLLM("http://llm", "qwen", client=_client(handler)).responder(MSGS)


def test_ollama_sem_conexao():
    def handler(req):
        raise httpx.ConnectError("recusada", request=req)

    with pytest.raises(LLMError, match="ConnectError"):
        OllamaLLM("http://llm", "qwen", client=_client(handler)).responder(MSGS)


# Groq
def test_groq_monta_payload_e_le_resposta():
    vistos = {}

    def handler(req: httpx.Request) -> httpx.Response:
        vistos["path"] = req.url.path
        vistos["body"] = json.loads(req.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": "Abrimos às 18h."}}]})

    llm = GroqLLM("chave", "llama", max_tokens=80, client=_client(handler))
    assert llm.responder(MSGS) == "Abrimos às 18h."
    assert vistos["path"] == "/chat/completions"
    assert vistos["body"]["model"] == "llama"
    assert vistos["body"]["max_tokens"] == 80


def test_groq_envia_bearer_quando_cria_proprio_client():
    llm = GroqLLM("segredo", "llama")
    assert llm._client.headers["Authorization"] == "Bearer segredo"


def test_groq_sem_chave():
    with pytest.raises(LLMError, match="GROQ_API_KEY"):
        GroqLLM("", "llama")


@pytest.mark.parametrize("dados", [{"choices": []}, {"choices": [{}]}, {}])
def test_groq_formato_inesperado(dados):
    with pytest.raises(LLMError, match="formato inesperado"):
        GroqLLM("k", "llama", client=_client(_json(dados))).responder(MSGS)


def test_groq_429_vira_llmerror():
    with pytest.raises(LLMError, match="HTTP 429"):
        GroqLLM("k", "llama", client=_client(_json({}, 429))).responder(MSGS)


# Fake
def test_fake_fila_padrao_e_chamadas():
    fake = FakeLLM(["um", LLMError("caiu")], padrao="sempre")
    assert fake.responder(MSGS) == "um"
    with pytest.raises(LLMError):
        fake.responder(MSGS)
    assert fake.responder(MSGS) == "sempre"
    assert len(fake.chamadas) == 3 and fake.chamadas[0] is MSGS


# Fallback
def test_fallback_usa_segundo_quando_primeiro_falha():
    primeiro, segundo = FakeLLM([LLMError("off")]), FakeLLM(["do groq"])
    assert FallbackLLM([primeiro, segundo]).responder(MSGS) == "do groq"


def test_fallback_nao_chama_segundo_se_primeiro_responde():
    segundo = FakeLLM()
    assert FallbackLLM([FakeLLM(["local"]), segundo]).responder(MSGS) == "local"
    assert segundo.chamadas == []


def test_fallback_todos_falham():
    llm = FallbackLLM([FakeLLM([LLMError("a")]), FakeLLM([LLMError("b")])])
    with pytest.raises(LLMError, match="a; b"):
        llm.responder(MSGS)


def test_fallback_vazio():
    with pytest.raises(ValueError):
        FallbackLLM([])


# Fábrica
def _cfg(**kw) -> Settings:
    return Settings(_env_file=None, **kw)


def test_criar_llm_por_provedor():
    assert isinstance(criar_llm(_cfg(llm_provider="fake")), FakeLLM)
    assert isinstance(criar_llm(_cfg(llm_provider="ollama", groq_api_key="")), OllamaLLM)
    assert isinstance(criar_llm(_cfg(llm_provider="groq", groq_api_key="k")), GroqLLM)
    combo = criar_llm(_cfg(llm_provider="ollama", groq_api_key="k"))
    assert isinstance(combo, FallbackLLM) and combo.nome == "ollama+groq"


def test_criar_llm_invalido():
    with pytest.raises(ValueError, match="inválido"):
        criar_llm(_cfg(llm_provider="gpt"))
