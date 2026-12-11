import anthropic
import httpx
import pytest

from app.llm import AnthropicLLM, ChamadaFerramenta, Consumo, LLMError
from app.llm.anthropic import _converter

USAGE = {"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": 0}


def _msg(content, stop="end_turn", usage=None, cls=anthropic.types.Message):
    return cls.model_validate(
        {
            "id": "msg_1", "type": "message", "role": "assistant", "model": "m",
            "content": content, "stop_reason": stop, "stop_sequence": None,
            "usage": usage or USAGE,
        }
    )


class _Metodo:
    def __init__(self, resposta):
        self.resposta = resposta
        self.kwargs = None

    def create(self, **kwargs):
        self.kwargs = kwargs
        if isinstance(self.resposta, Exception):
            raise self.resposta
        return self.resposta


class _Client:
    def __init__(self, resposta):
        self.messages = _Metodo(resposta)
        self.beta = type("B", (), {})()
        self.beta.messages = _Metodo(resposta)


def _llm(resposta, modelo="claude-haiku-5-5"):
    client = _Client(resposta)
    return AnthropicLLM("k", modelo, client=client), client


TEXTO = [{"type": "text", "text": "Olá!"}]
FERR = [{"type": "function", "function": {"name": "f", "description": "d",
                                           "parameters": {"type": "object", "properties": {}}}}]


def test_limite_proprio_usa_cliente_sem_retentativa_e_ignora_json():
    llm, c = _llm(_msg(TEXTO))
    opcoes = {}

    def com_opcoes(**kw):
        opcoes.update(kw)
        return c

    c.with_options = com_opcoes
    llm.conversar([{"role": "user", "content": "oi"}], [], so_texto=True, limite_seg=9.0,
                  formato_json=True)
    assert opcoes == {"timeout": 9.0, "max_retries": 0}
    assert "response_format" not in c.messages.kwargs


def test_converte_historico_e_ferramentas():
    llm, c = _llm(_msg(TEXTO))
    historico = [
        {"role": "system", "content": "regras"},
        {"role": "system", "content": "agora"},
        {"role": "user", "content": "oi"},
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": "a", "type": "function", "function": {"name": "f", "arguments": '{"x": 1}'}},
            {"id": "b", "type": "function", "function": {"name": "g", "arguments": {"y": 2}}},
        ]},
        {"role": "tool", "tool_call_id": "a", "content": "1"},
        {"role": "tool", "tool_call_id": "b", "content": "2"},
    ]
    llm.conversar(historico, FERR)
    k = c.messages.kwargs
    assert k["system"] == [
        {"type": "text", "text": "regras", "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": "agora"},
    ]
    assert k["messages"] == [
        {"role": "user", "content": "oi"},
        {"role": "assistant", "content": [
            {"type": "tool_use", "id": "a", "name": "f", "input": {"x": 1}},
            {"type": "tool_use", "id": "b", "name": "g", "input": {"y": 2}},
        ]},
        {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "a", "content": "1"},
            {"type": "tool_result", "tool_use_id": "b", "content": "2"},
        ]},
    ]
    assert k["tools"] == [{"name": "f", "description": "d",
                           "input_schema": {"type": "object", "properties": {}}}]
    assert "temperature" not in k
    assert k["output_config"] == {"effort": "low"}
    assert k["max_tokens"] == 4000


def test_assistant_com_texto_e_chamadas_sem_blocos_brutos():
    _, msgs = _converter([
        {"role": "user", "content": "oi"},
        {"role": "assistant", "content": "um momento", "tool_calls": [
            {"id": "a", "function": {"name": "f", "arguments": ""}}]},
    ])
    assert msgs[1:] == [{"role": "assistant", "content": [
        {"type": "text", "text": "um momento"},
        {"type": "tool_use", "id": "a", "name": "f", "input": {}},
    ]}]


def test_pula_mensagens_vazias():
    _, msgs = _converter([
        {"role": "user", "content": "  "},
        {"role": "assistant", "content": None},
        {"role": "assistant", "content": "", "tool_calls": []},
        {"role": "user", "content": "oi"},
    ])
    assert msgs == [{"role": "user", "content": "oi"}]


def test_historico_comecando_pelo_assistant_e_descartado_ate_o_cliente():
    system, msgs = _converter([
        {"role": "system", "content": "regras"},
        {"role": "assistant", "content": "resposta antiga do bot"},
        {"role": "tool", "tool_call_id": "x", "content": "órfão"},
        {"role": "assistant", "content": "outra"},
        {"role": "user", "content": "oi"},
        {"role": "assistant", "content": "olá"},
        {"role": "user", "content": "tudo bem?"},
    ])
    assert len(system) == 1
    assert msgs == [
        {"role": "user", "content": "oi"},
        {"role": "assistant", "content": "olá"},
        {"role": "user", "content": "tudo bem?"},
    ]


def test_so_texto_manda_tool_choice_none_com_ferramentas():
    llm, c = _llm(_msg(TEXTO))
    llm.conversar([{"role": "user", "content": "oi"}], FERR, so_texto=True)
    assert c.messages.kwargs["tool_choice"] == {"type": "none"}
    assert c.messages.kwargs["tools"][0]["name"] == "f"
    llm.conversar([{"role": "user", "content": "oi"}], FERR)
    assert "tool_choice" not in c.messages.kwargs


def test_consumo_soma_escrita_de_cache_na_entrada():
    usage = {"input_tokens": 20, "output_tokens": 7, "cache_read_input_tokens": 800,
             "cache_creation_input_tokens": 300}
    llm, _ = _llm(_msg(TEXTO, usage=usage))
    assert llm.conversar([{"role": "user", "content": "oi"}], []).consumo == Consumo(320, 7, 800)


BLOCOS = [
    {"type": "thinking", "thinking": "hmm", "signature": "sig"},
    {"type": "tool_use", "id": "tu1", "name": "f", "input": {"x": 1}},
]


def test_tool_use_vira_chamada_e_preserva_blocos():
    llm, _ = _llm(_msg(BLOCOS, stop="tool_use"))
    r = llm.conversar([{"role": "user", "content": "oi"}], FERR)
    assert r.chamadas == [ChamadaFerramenta("tu1", "f", {"x": 1})]
    assert r.texto is None
    assert [b["type"] for b in r.mensagem["_anthropic"]] == ["thinking", "tool_use"]
    assert r.mensagem["_anthropic"][0]["signature"] == "sig"
    assert r.mensagem["tool_calls"][0]["function"]["name"] == "f"


def test_reenvia_blocos_brutos_na_rodada_seguinte():
    llm, _ = _llm(_msg(BLOCOS, stop="tool_use"))
    r = llm.conversar([{"role": "user", "content": "oi"}], FERR)
    _, msgs = _converter([{"role": "user", "content": "oi"}, r.mensagem])
    assert msgs[1] == {"role": "assistant", "content": r.mensagem["_anthropic"]}


def test_assistant_so_texto():
    _, msgs = _converter([{"role": "user", "content": "?"}, {"role": "assistant", "content": "oi"}])
    assert msgs[1:] == [{"role": "assistant", "content": "oi"}]


def test_consumo_com_cache():
    usage = {"input_tokens": 20, "output_tokens": 7, "cache_read_input_tokens": 800}
    llm, _ = _llm(_msg(TEXTO, usage=usage))
    r = llm.conversar([{"role": "user", "content": "oi"}], [])
    assert r.consumo == Consumo(20, 7, 800)
    assert r.texto == "Olá!"


def test_responder_devolve_texto():
    llm, c = _llm(_msg(TEXTO))
    assert llm.responder([{"role": "user", "content": "oi"}]) == "Olá!"
    assert "tools" not in c.messages.kwargs


def test_recusa_vira_llmerror():
    llm, _ = _llm(_msg([], stop="refusal"))
    with pytest.raises(LLMError, match="recusa"):
        llm.conversar([{"role": "user", "content": "oi"}], [])


def test_erro_do_sdk_vira_llmerror():
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    erro = anthropic.APIStatusError(
        "texto do cliente", response=httpx.Response(529, request=req), body=None
    )
    llm, _ = _llm(erro)
    with pytest.raises(LLMError, match="HTTP 529") as e:
        llm.conversar([{"role": "user", "content": "oi"}], [])
    assert "texto do cliente" not in str(e.value)
    llm, _ = _llm(anthropic.APIConnectionError(request=req))
    with pytest.raises(LLMError, match="APIConnectionError"):
        llm.conversar([{"role": "user", "content": "oi"}], [])


@pytest.mark.parametrize("modelo", ["claude-opus-5-5", "claude-sonnet-5-5", "claude-fable-5-2"])
def test_fallback_nos_modelos_que_suportam(modelo):
    resp = _msg(TEXTO, cls=anthropic.types.beta.BetaMessage)
    llm, c = _llm(resp, modelo)
    llm.conversar([{"role": "user", "content": "oi"}], [])
    assert c.messages.kwargs is None
    assert c.beta.messages.kwargs["fallbacks"] == "default"
    assert c.beta.messages.kwargs["betas"] == ["server-side-fallback-2026-07-01"]


def test_sem_fallback_no_haiku():
    llm, c = _llm(_msg(TEXTO), "claude-haiku-5-5")
    llm.conversar([{"role": "user", "content": "oi"}], [])
    assert c.beta.messages.kwargs is None
    assert "fallbacks" not in c.messages.kwargs
