import json

import httpx
import pytest

from app.core.config import settings
from app.llm import (
    ChamadaFerramenta,
    FakeLLM,
    GroqLLM,
    IaNaoConfiguradaError,
    LLMError,
    RespostaLLM,
)

MSGS = [{"role": "system", "content": "regras"}, {"role": "user", "content": "oi"}]


def _client(handler, base_url="http://llm") -> httpx.Client:
    return httpx.Client(base_url=base_url, transport=httpx.MockTransport(handler))


def _json(dados, status=200):
    return lambda req: httpx.Response(status, json=dados)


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
        with pytest.raises(IaNaoConfiguradaError, match="IA não configurada"):
            criar_llm_provedor(prov, "", "m")
        with pytest.raises(IaNaoConfiguradaError, match="IA não configurada"):
            criar_llm_provedor(prov, "k", "")


def test_openai_usa_max_completion_tokens_e_nao_manda_temperature():
    from app.llm import OpenAICompativelLLM

    vistos = []

    def handler(req):
        vistos.append(json.loads(req.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "oi"}}]})

    llm = OpenAICompativelLLM("openai", "k", "gpt-x", "http://llm", max_tokens=77,
                              client=_client(handler))
    llm.responder(MSGS)
    llm.conversar(MSGS, FERRAMENTAS)
    for corpo in vistos:
        assert corpo["max_completion_tokens"] == 77
        assert corpo["reasoning_effort"] == "low"
        assert "max_tokens" not in corpo and "temperature" not in corpo


@pytest.mark.parametrize(("nome", "esforco"), [("gemini", "low"), ("groq", None)])
def test_gemini_e_groq_mantem_max_tokens_e_temperature(nome, esforco):
    from app.llm import OpenAICompativelLLM

    vistos = []

    def handler(req):
        vistos.append(json.loads(req.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "oi"}}]})

    OpenAICompativelLLM(nome, "k", "m", "http://llm", 0.3, 55, client=_client(handler)).responder(
        MSGS
    )
    assert vistos[0]["max_tokens"] == 55 and vistos[0]["temperature"] == 0.3
    assert "max_completion_tokens" not in vistos[0]
    assert vistos[0].get("reasoning_effort") == esforco


def test_limites_padrao_cabem_em_modelos_de_raciocinio(monkeypatch):
    from app.core.config import Settings
    from app.llm import OpenAICompativelLLM, Provedor, criar_llm_provedor

    assert Settings.model_fields["llm_max_tokens"].default == 2000
    assert Settings.model_fields["llm_timeout"].default == 20.0
    monkeypatch.setattr(settings, "llm_max_tokens", 2000)
    for prov in (Provedor.openai, Provedor.gemini, Provedor.groq):
        llm = criar_llm_provedor(prov, "k", "m")
        assert isinstance(llm, OpenAICompativelLLM) and llm.max_tokens == 2000
    assert OpenAICompativelLLM("openai", "k", "m", "http://llm").max_tokens == 2000


def test_so_texto_pede_tool_choice_none_e_mantem_ferramentas():
    from app.llm import OpenAICompativelLLM

    vistos = []

    def handler(req):
        vistos.append(json.loads(req.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "oi"}}]})

    llm = OpenAICompativelLLM("gemini", "k", "m", "http://llm", client=_client(handler))
    llm.conversar(MSGS, FERRAMENTAS)
    llm.conversar(MSGS, FERRAMENTAS, so_texto=True)
    assert "tool_choice" not in vistos[0] and vistos[0]["tools"] == FERRAMENTAS
    assert vistos[1]["tool_choice"] == "none" and vistos[1]["tools"] == FERRAMENTAS


def test_anthropic_client_tem_timeout_curto_e_uma_tentativa(monkeypatch):
    from app.core.config import settings
    from app.llm import AnthropicLLM

    monkeypatch.setattr(settings, "llm_timeout", 12.0)
    llm = AnthropicLLM("k", "claude-haiku-5-5")
    assert llm._client.timeout == 12.0
    assert llm._client.max_retries == 1


# Modelos sem raciocínio (gpt-4o, gemini 2.0...) recusam reasoning_effort com 400
_RECUSA_ESFORCO = {"error": {"message": "Unsupported parameter: 'reasoning_effort' is not "
                             "supported with this model.", "param": "reasoning_effort"}}


@pytest.mark.parametrize("nome", ["openai", "gemini"])
def test_refaz_sem_reasoning_effort_quando_o_modelo_recusa(nome):
    from app.llm import OpenAICompativelLLM

    vistos = []

    def handler(req):
        corpo = json.loads(req.content)
        vistos.append(corpo)
        if "reasoning_effort" in corpo:
            return httpx.Response(400, json=_RECUSA_ESFORCO)
        return httpx.Response(200, json={"choices": [{"message": {"content": "oi"}}]})

    llm = OpenAICompativelLLM(nome, "k", "gpt-4o-mini", "http://llm", client=_client(handler))
    assert llm.conversar(MSGS, FERRAMENTAS).texto == "oi"
    assert len(vistos) == 2 and "reasoning_effort" not in vistos[1]
    # a próxima chamada já vai sem o parâmetro: uma requisição só
    assert llm.responder(MSGS) == "oi"
    assert len(vistos) == 3 and "reasoning_effort" not in vistos[2]


def test_outro_erro_400_nao_refaz():
    from app.llm import OpenAICompativelLLM

    vistos = []

    def handler(req):
        vistos.append(req)
        return httpx.Response(400, json={"error": {"message": "context length exceeded"}})

    llm = OpenAICompativelLLM("openai", "k", "m", "http://llm", client=_client(handler))
    with pytest.raises(LLMError, match="HTTP 400"):
        llm.responder(MSGS)
    assert len(vistos) == 1


def test_gemini_400_de_chave_invalida_e_marcado_sem_repassar_o_texto():
    from app.llm import OpenAICompativelLLM

    corpo = [{"error": {"code": 400, "message": "API key not valid. Please pass a valid API key.",
                        "status": "INVALID_ARGUMENT",
                        "details": [{"reason": "API_KEY_INVALID"}]}}]
    llm = OpenAICompativelLLM("gemini", "k", "m", "http://llm",
                              client=_client(_json(corpo, 400)))
    with pytest.raises(LLMError) as erro:
        llm.responder(MSGS)
    assert str(erro.value) == "gemini: HTTP 400 chave"


def test_conversar_com_formato_json_e_limite_proprio():
    vistos = []

    def handler(req):
        vistos.append((json.loads(req.content), req.extensions["timeout"]["read"]))
        return httpx.Response(200, json={"choices": [{"message": {"role": "assistant",
                                                                   "content": "{}"}}]})

    llm = GroqLLM("k", "m", client=_client(handler))
    llm.conversar(MSGS, [], so_texto=True, limite_seg=7.5, formato_json=True)
    llm.conversar(MSGS, FERRAMENTAS)
    assert vistos[0][0]["response_format"] == {"type": "json_object"} and vistos[0][1] == 7.5
    assert "response_format" not in vistos[1][0]  # o agente principal não é afetado
    assert vistos[1][1] != 7.5


def test_provedor_que_recusa_json_mode_refaz_sem_ele_e_lembra():
    vistos = []

    def handler(req):
        corpo = json.loads(req.content)
        vistos.append("response_format" in corpo)
        if "response_format" in corpo:
            return httpx.Response(400, json={"error": "response_format unsupported"})
        return httpx.Response(200, json={"choices": [{"message": {"role": "assistant",
                                                                   "content": "{}"}}]})

    llm = GroqLLM("k", "m", client=_client(handler))
    assert llm.conversar(MSGS, [], formato_json=True).texto == "{}"
    llm.conversar(MSGS, [], formato_json=True)
    assert vistos == [True, False, False]


def test_fake_registra_limite_e_formato():
    fake = FakeLLM(["{}"])
    fake.conversar(MSGS, [], so_texto=True, limite_seg=3.0, formato_json=True)
    assert (fake.limites_vistos, fake.json_vistos) == ([3.0], [True])


def test_conversar_sem_ferramentas_nao_envia_tools_nem_tool_choice():
    vistos = []

    def handler(req):
        vistos.append(json.loads(req.content))
        return httpx.Response(200, json={"choices": [{"message": {"role": "assistant",
                                                                   "content": "{}"}}]})

    llm = GroqLLM("k", "m", client=_client(handler))
    assert llm.conversar(MSGS, [], so_texto=True).texto == "{}"
    assert "tools" not in vistos[0] and "tool_choice" not in vistos[0]
