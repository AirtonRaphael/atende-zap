import json

import httpx
import pytest

from app.core.config import Settings
from app.llm import (
    ChamadaFerramenta,
    FakeLLM,
    FallbackLLM,
    GroqLLM,
    LLMError,
    OllamaLLM,
    RespostaLLM,
    criar_llm,
)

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
    assert len(fake.chamadas) == 3 and fake.chamadas[0] == MSGS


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


# Ferramentas
FERRAMENTAS = [{"type": "function", "function": {"name": "f", "parameters": {"type": "object"}}}]


def test_groq_conversar_envia_tools_e_le_tool_calls():
    vistos = {}
    msg = {"role": "assistant", "content": None, "tool_calls": [
        {"id": "c1", "type": "function",
         "function": {"name": "agendar", "arguments": '{"data_hora": "2026-12-10T19:00"}'}}]}

    def handler(req):
        vistos["body"] = json.loads(req.content)
        return httpx.Response(200, json={"choices": [{"message": msg}]})

    llm = GroqLLM("k", "m", client=_client(handler))
    r = llm.conversar(MSGS, FERRAMENTAS)
    assert vistos["body"]["tools"] == FERRAMENTAS
    assert r.texto is None
    assert r.chamadas == [ChamadaFerramenta("c1", "agendar", {"data_hora": "2026-12-10T19:00"})]


def test_groq_conversar_preserva_mensagem_bruta():
    msg = {"role": "assistant", "content": None, "tool_calls": [
        {"id": "c1", "type": "function", "function": {"name": "f", "arguments": "{}"},
         "extra_content": {"google": {"thought_signature": "SIG"}}}]}
    llm = GroqLLM("k", "m", client=_client(_json({"choices": [{"message": msg}]})))
    assert llm.conversar(MSGS, FERRAMENTAS).mensagem == msg


def test_groq_conversar_so_texto():
    msg = {"role": "assistant", "content": " Oi! "}
    llm = GroqLLM("k", "m", client=_client(_json({"choices": [{"message": msg}]})))
    r = llm.conversar(MSGS, FERRAMENTAS)
    assert (r.texto, r.chamadas) == ("Oi!", [])


def test_groq_conversar_argumentos_json_invalido_vira_llmerror():
    msg = {"role": "assistant", "tool_calls": [
        {"id": "c1", "type": "function", "function": {"name": "f", "arguments": "{quebrado"}}]}
    llm = GroqLLM("k", "m", client=_client(_json({"choices": [{"message": msg}]})))
    with pytest.raises(LLMError, match="formato"):
        llm.conversar(MSGS, FERRAMENTAS)


def test_groq_conversar_sem_texto_e_sem_chamada_vira_llmerror():
    llm = GroqLLM("k", "m", client=_client(_json({"choices": [{"message": {"content": ""}}]})))
    with pytest.raises(LLMError, match="vazia"):
        llm.conversar(MSGS, FERRAMENTAS)


def test_ollama_conversar_le_tool_calls_com_argumentos_dict():
    msg = {"role": "assistant", "content": "", "tool_calls": [
        {"function": {"name": "consultar_horarios", "arguments": {"data": "2026-12-10"}}}]}
    llm = OllamaLLM("http://llm", "q", client=_client(_json({"message": msg})))
    r = llm.conversar(MSGS, FERRAMENTAS)
    assert r.chamadas == [ChamadaFerramenta("call_0", "consultar_horarios", {"data": "2026-12-10"})]


def test_fallback_conversar_tenta_o_proximo():
    a = FakeLLM([LLMError("a caiu")])
    b = FakeLLM(["oi"])
    assert FallbackLLM([a, b]).conversar(MSGS, FERRAMENTAS).texto == "oi"


def test_fake_conversar_aceita_str_resposta_e_excecao():
    chamada = RespostaLLM(None, [ChamadaFerramenta("c", "f", {})], {"role": "assistant"})
    fake = FakeLLM([chamada, "fim", LLMError("x")])
    assert fake.conversar(MSGS, FERRAMENTAS) is chamada
    assert fake.conversar(MSGS, FERRAMENTAS).texto == "fim"
    with pytest.raises(LLMError):
        fake.conversar(MSGS, FERRAMENTAS)
    assert fake.ferramentas_vistas == [FERRAMENTAS] * 3


def test_fake_guarda_copia_das_mensagens():
    fake = FakeLLM(["a", "b"])
    msgs = list(MSGS)
    fake.conversar(msgs, FERRAMENTAS)
    msgs.append({"role": "user", "content": "mais"})
    fake.responder(msgs)
    assert fake.chamadas[0] == MSGS
    assert len(fake.chamadas[1]) == 3


# Provedores (Task 4)
def test_openai_compativel_le_consumo():
    from app.llm import Consumo, OpenAICompativelLLM

    msg = {"role": "assistant", "content": "oi"}
    com = {"prompt_tokens": 100, "completion_tokens": 9,
           "prompt_tokens_details": {"cached_tokens": 60}}
    llm = OpenAICompativelLLM(
        "openai", "k", "m", "http://llm",
        client=_client(_json({"choices": [{"message": msg}], "usage": com})),
    )
    assert llm.conversar(MSGS, []).consumo == Consumo(40, 9, 60)
    sem = {"prompt_tokens": 100, "completion_tokens": 9}
    llm = OpenAICompativelLLM(
        "openai", "k", "m", "http://llm",
        client=_client(_json({"choices": [{"message": msg}], "usage": sem})),
    )
    assert llm.conversar(MSGS, []).consumo == Consumo(100, 9, 0)
    llm = OpenAICompativelLLM(
        "openai", "k", "m", "http://llm", client=_client(_json({"choices": [{"message": msg}]}))
    )
    assert llm.conversar(MSGS, []).consumo == Consumo()


def test_criar_llm_provedor():
    from app.llm import AnthropicLLM, OpenAICompativelLLM, Provedor, criar_llm_provedor

    urls = {
        Provedor.openai: "https://api.openai.com/v1",
        Provedor.gemini: "https://generativelanguage.googleapis.com/v1beta/openai",
        Provedor.groq: "https://api.groq.com/openai/v1",
    }
    for prov, url in urls.items():
        llm = criar_llm_provedor(prov, "k", "m")
        assert isinstance(llm, OpenAICompativelLLM)
        assert llm.nome == prov.value
        assert str(llm._client.base_url).rstrip("/") == url
    a = criar_llm_provedor(Provedor.anthropic, "k", "claude-haiku-5-5")
    assert isinstance(a, AnthropicLLM)
    for prov in Provedor:
        with pytest.raises(LLMError, match="IA não configurada"):
            criar_llm_provedor(prov, "", "m")
        with pytest.raises(LLMError, match="IA não configurada"):
            criar_llm_provedor(prov, "k", "")
