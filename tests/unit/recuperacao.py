"""Apoio de testes para o recuperador (agente analisador que roda antes do principal)."""
import json

from app.llm import Consumo, FakeLLM, RespostaLLM


def rec(intencao="informacao", campos=(), trechos=(), suficiente=True, **extra) -> str:
    """JSON que o recuperador devolveria (`extra`: agendamento_tambem etc.)."""
    return json.dumps(
        {
            "intencao": intencao, "campos": list(campos), "trechos": list(trechos),
            "suficiente": suficiente, **extra,
        },
        ensure_ascii=False,
    )


SAUDACAO = rec("saudacao", suficiente=True)


class FakeLLMRecuperador(FakeLLM):
    """FakeLLM que atende o recuperador (chamada sem ferramentas) com um JSON fixo, fora da
    fila e fora de `chamadas`, para testes que só olham o agente principal."""

    def __init__(self, respostas=(), padrao="ok", recuperacao: str = SAUDACAO) -> None:
        super().__init__(respostas, padrao)
        self.recuperacao = recuperacao
        self.recuperacoes: list[list[dict]] = []

    def conversar(self, mensagens, ferramentas, so_texto=False, limite_seg=None,
                  formato_json=False):
        if not ferramentas:
            self.recuperacoes.append(list(mensagens))
            return RespostaLLM(
                self.recuperacao, [], {"role": "assistant", "content": self.recuperacao},
                Consumo(),
            )
        return super().conversar(mensagens, ferramentas, so_texto, limite_seg, formato_json)
