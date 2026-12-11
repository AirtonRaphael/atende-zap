"""Dados do negócio em formulário (endereço, contato, pagamento, políticas).

É a fonte autoritativa: o prompt do bot trata estes campos como mais confiáveis que o texto
livre. Campo vazio sai como "(não cadastrado)" e o bot transfere em vez de completar.
"""
import json
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.services import configuracao

NAO_CADASTRADO = "(não cadastrado)"
CABECALHO = "Dados confirmados do negócio (valem mais que o texto livre):"
_PREFIXOS_LINK = ("http://", "https://")


class FatosInvalidos(ValueError):
    """Valor rejeitado; a mensagem é em português e segura para exibir."""


@dataclass(frozen=True)
class Campo:
    chave: str
    rotulo: str  # no formulário
    nome: str  # no prompt
    ajuda: str
    multilinha: bool
    maximo: int
    link: bool = False
    secao: str = "politicas"  # "contato" (endereço e contato) ou "politicas"


CAMPOS: tuple[Campo, ...] = (
    Campo("endereco", "Endereço completo", "Endereço",
          "Rua, número, bairro, cidade e sala/andar. Ex.: Rua das Acácias, 120, sala 3, Centro.",
          True, 300, secao="contato"),
    Campo("referencia", "Ponto de referência / como chegar", "Ponto de referência",
          "Ajuda o cliente a achar o local. Ex.: em frente à farmácia, ao lado do banco.",
          True, 300, secao="contato"),
    Campo("mapa", "Link do mapa", "Link do mapa",
          "Link do Google Maps ou similar, começando com https://.", False, 300, link=True,
          secao="contato"),
    Campo("telefone", "Telefone / WhatsApp para contato", "Telefone/WhatsApp",
          "Número que o cliente pode usar para falar com o negócio. Ex.: (11) 4000-1234.",
          False, 60, secao="contato"),
    Campo("instagram", "Instagram", "Instagram", "Ex.: @meunegocio.", False, 100, secao="contato"),
    Campo("site", "Site", "Site", "Endereço do site, começando com https://.", False, 200,
          link=True, secao="contato"),
    Campo("pagamento", "Formas de pagamento", "Formas de pagamento",
          "Ex.: Pix, dinheiro, cartão de crédito em até 3x.", True, 300),
    Campo("cancelamento", "Cancelamento e remarcação", "Cancelamento e remarcação",
          "Regra para desmarcar ou remarcar. Ex.: avisar com 24 horas de antecedência.",
          True, 500),
    Campo("atraso", "Tolerância de atraso", "Tolerância de atraso",
          "Ex.: até 10 minutos; depois disso o horário pode ser remarcado.", False, 200),
    Campo("convenios", "Convênios", "Convênios",
          "Convênios aceitos. Escreva \"não aceitamos\" se não houver.", True, 300),
    Campo("estacionamento", "Estacionamento", "Estacionamento",
          "Ex.: estacionamento próprio gratuito, ou vaga na rua.", False, 200),
)
_POR_CHAVE = {c.chave: c for c in CAMPOS}


def _linha_unica(texto: str) -> str:
    return " ".join(texto.split())


def obter(session: Session, tenant_id: int) -> dict[str, str]:
    """Todos os campos, na ordem de CAMPOS ("" quando não cadastrado)."""
    try:
        bruto = json.loads(configuracao.obter(session, tenant_id).fatos_json or "{}")
    except ValueError:
        bruto = {}
    if not isinstance(bruto, dict):
        bruto = {}
    return {
        c.chave: bruto[c.chave].strip() if isinstance(bruto.get(c.chave), str) else ""
        for c in CAMPOS
    }


def _limpar(campo: Campo, valor: str) -> str:
    valor = (valor or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if campo.multilinha:
        valor = "\n".join(linha.strip() for linha in valor.split("\n"))
    else:
        valor = _linha_unica(valor)
    if len(valor) > campo.maximo:
        raise FatosInvalidos(f"{campo.rotulo}: use até {campo.maximo} caracteres.")
    if valor and campo.link and (
        not valor.lower().startswith(_PREFIXOS_LINK) or " " in valor
    ):
        raise FatosInvalidos(f"{campo.rotulo}: use um link que comece com http:// ou https://.")
    return valor


def salvar(session: Session, tenant_id: int, valores: dict[str, str]) -> dict[str, str]:
    """Valida e grava todos os campos (a rota confirma); ausentes ficam vazios.
    Levanta `FatosInvalidos` sem gravar nada."""
    limpo = {c.chave: _limpar(c, valores.get(c.chave, "")) for c in CAMPOS}
    configuracao.obter(session, tenant_id).fatos_json = json.dumps(limpo, ensure_ascii=False)
    return limpo


def descrever(fatos: dict[str, str]) -> str:
    """Bloco do prompt: uma linha por campo, sempre na ordem de CAMPOS (determinístico)."""
    linhas = [CABECALHO]
    for c in CAMPOS:
        valor = _linha_unica(fatos.get(c.chave, ""))
        linhas.append(f"{c.nome}: {valor or NAO_CADASTRADO}")
    return "\n".join(linhas)
