"""Agente organizador: texto livre do dono vira o rascunho da base de conhecimento.

Não registra o texto do cliente nem do dono em log; erros levam só mensagens genéricas.
"""
import json
import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.llm.base import LLM
from app.services import configuracao, conhecimento
from app.services.conhecimento import PROFUNDIDADE_MAX, RASCUNHO, TEXTO_MAX, No

INSTRUCOES = """Você organiza as informações de um negócio para um atendente virtual consultar.
Receba o texto livre escrito pelo dono e devolva a base de conhecimento em árvore.

Regras:
- Responda apenas com JSON puro, sem explicações, neste formato:
  {"nos": [{"titulo": "...", "conteudo": "...", "filhos": [ ... ]}], "lacunas": ["..."]}
- Preserve o conteúdo literalmente: não reescreva, não resuma, não arredonde nem altere \
valores (preços, durações, horários, telefones, endereços, prazos). Não invente nada.
- Mantenha a duração e o preço de cada serviço juntos, literalmente, no nó do próprio serviço \
(por exemplo "Limpeza de pele": "R$ 120, 60 min").
- Agrupe por assunto (por exemplo serviços, preços, horário de funcionamento, endereço, \
formas de pagamento, regras de cancelamento).
- Títulos curtos, de poucas palavras.
- No máximo 3 níveis de profundidade (nó, filho, neto). O que não couber em subníveis \
fica no conteúdo do nó.
- Todo trecho do texto deve aparecer em algum nó.
- Se o texto citar, dentro de outra frase, o endereço do negócio, telefone/WhatsApp, redes \
sociais, site ou como chegar, crie TAMBÉM um nó próprio ("Endereço" e/ou "Contato") com esse \
trecho copiado literalmente. Pode duplicar o trecho nos dois lugares.
- Em "lacunas", liste em português os assuntos comuns que o texto não cobre, entre: preços, \
duração de cada serviço, horário de funcionamento, endereço, contato (telefone/WhatsApp), \
formas de pagamento, cancelamento e remarcação. \
Cada item é uma frase curta, como "faltou: horário de funcionamento". \
Se nada faltar, use lista vazia."""

_NUMERO = re.compile(r"\d+(?:[.,:]\d+)*")
_ESPACO_ENTRE_DIGITOS = re.compile(r"(?<=\d) +(?=\d)")
_BLOCO = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)


class OrganizacaoInvalida(Exception):
    """Texto inaceitável ou saída da IA fora do formato; nada foi gravado."""


@dataclass(frozen=True)
class ResultadoOrganizacao:
    nos: list[No]
    lacunas: list[str]
    numeros_ausentes: list[str]


def extrair_json(bruto: str) -> Any:
    texto = bruto.strip()
    bloco = _BLOCO.search(texto)
    if bloco:
        texto = bloco.group(1).strip()
    try:
        return json.loads(texto)
    except ValueError:
        pass
    ini, fim = texto.find("{"), texto.rfind("}")  # JSON cercado por prosa
    if 0 <= ini < fim:
        try:
            return json.loads(texto[ini : fim + 1])
        except ValueError:
            pass
    raise OrganizacaoInvalida("A IA não devolveu um JSON válido.")


def _converter(itens: Any, nivel: int) -> list[No]:
    if not isinstance(itens, list):
        raise OrganizacaoInvalida("Formato inesperado na árvore.")
    nos: list[No] = []
    for item in itens:
        if nivel > PROFUNDIDADE_MAX:  # só falha se existe um item além do limite
            raise OrganizacaoInvalida(f"A árvore passa de {PROFUNDIDADE_MAX} níveis.")
        if not isinstance(item, dict):
            raise OrganizacaoInvalida("Formato inesperado na árvore.")
        titulo, conteudo = item.get("titulo"), item.get("conteudo", "")
        if not isinstance(titulo, str) or not titulo.strip():
            raise OrganizacaoInvalida("Há um tópico sem título.")
        if conteudo is None:
            conteudo = ""
        if not isinstance(conteudo, str):
            raise OrganizacaoInvalida("Formato inesperado na árvore.")
        filhos = _converter(item.get("filhos") or [], nivel + 1)
        nos.append(No(conhecimento.limpar_titulo(titulo), conteudo.strip(), filhos))
    return nos


def _numeros(texto: str) -> list[str]:
    return _NUMERO.findall(_ESPACO_ENTRE_DIGITOS.sub("", texto))


def numeros_ausentes(texto: str, nos: list[No]) -> list[str]:
    """Números do texto livre que não aparecem na árvore (alerta para o dono)."""
    # Comparação por conjunto: valores repetidos no texto não são contados.
    presentes = set(_numeros(conhecimento.texto_completo(nos)))
    ausentes: list[str] = []
    for numero in _numeros(texto):
        if numero not in presentes and numero not in ausentes:
            ausentes.append(numero)
    return ausentes


def organizar(llm: LLM, texto: str) -> ResultadoOrganizacao:
    """Pede à IA a árvore do texto livre. Não grava nada."""
    if not texto.strip():
        raise OrganizacaoInvalida("Escreva as informações do negócio antes de organizar.")
    if len(texto) > TEXTO_MAX:
        raise OrganizacaoInvalida(f"O texto passa de {TEXTO_MAX} caracteres.")
    bruto = llm.responder(
        [{"role": "system", "content": INSTRUCOES}, {"role": "user", "content": texto}]
    )
    dados = extrair_json(bruto)
    if not isinstance(dados, dict):
        raise OrganizacaoInvalida("Formato inesperado na resposta da IA.")
    nos = _converter(dados.get("nos"), 1)
    if not nos:
        raise OrganizacaoInvalida("A IA não devolveu nenhum tópico.")
    lacunas_brutas = dados.get("lacunas") or []
    if not isinstance(lacunas_brutas, list):
        raise OrganizacaoInvalida("Formato inesperado na resposta da IA.")
    lacunas = [x.strip() for x in lacunas_brutas if isinstance(x, str) and x.strip()]
    return ResultadoOrganizacao(nos, lacunas, numeros_ausentes(texto, nos))


def organizar_e_gravar(session: Session, llm: LLM) -> ResultadoOrganizacao:
    """Organiza `informacoes_texto` e substitui o rascunho (zera `arvore_editada`)."""
    resultado = organizar(llm, configuracao.obter(session).informacoes_texto)
    conhecimento.substituir(session, RASCUNHO, resultado.nos)
    return resultado
