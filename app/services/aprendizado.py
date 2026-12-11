"""Aprendizados do atendimento humano: a IA propõe, o dono aprova.

Nada entra na base de conhecimento sem aprovação. Não registra texto de cliente em log;
falhas da IA só devolvem 0.
"""
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.llm.base import LLM, LLMError
from app.models import Conversa, Mensagem
from app.models.aprendizado import Aprendizado
from app.models.mensagem import Origem
from app.services import configuracao, conhecimento
from app.services.conhecimento import PROFUNDIDADE_MAX, TEXTO_MAX
from app.services.organizador import OrganizacaoInvalida, extrair_json

PENDENTE, APROVADO, DESCARTADO = "pendente", "aprovado", "descartado"
CABECALHO = "Aprendizados aprovados:"
ANTES_DA_TRANSFERENCIA = 3
TRECHO_MAX = 8000  # caracteres enviados à IA (fica o fim do atendimento)
MAXIMO_POR_CONVERSA = 5
CAMINHO_PADRAO = "Aprendizados"
_ROTULOS = {Origem.cliente: "Cliente", Origem.bot: "Bot", Origem.humano: "Atendente"}

INSTRUCOES = """Você analisa um trecho de atendimento em que uma PESSOA (o "Atendente") \
respondeu um cliente, para extrair conhecimento que o atendente virtual poderá reutilizar.

Regras:
- Responda apenas com JSON puro, neste formato:
  {"aprendizados": [{"pergunta": "...", "resposta": "...", "caminho": "..."}]}
- Extraia só fatos GERAIS e REUTILIZÁVEIS sobre o negócio que o Atendente (pessoa) afirmou \
(serviços, preços, horários, regras, prazos, formas de pagamento). Ignore o que só o Cliente \
ou o Bot disseram.
- Ignore combinados pontuais com este cliente (um desconto, um horário marcado), dados \
pessoais (telefones, nomes, endereços ou documentos do cliente) e saudações.
- "pergunta" é uma pergunta genérica que outro cliente poderia fazer, sem dados pessoais; \
"resposta" é a resposta do Atendente, fiel e sem inventar.
- "caminho" é o tópico onde guardar: prefira um caminho do índice abaixo (formato \
"Tópico > Subtópico"); se nenhum servir, proponha um novo, curto, com no máximo 3 níveis.
- Se não houver nada geral e reutilizável, devolva {"aprendizados": []}."""


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def trecho_atendido(session: Session, tenant_id: int, conversa: Conversa) -> list[Mensagem]:
    """3 mensagens antes da transferência e todas as depois (em ordem)."""
    mensagens = list(session.scalars(
        select(Mensagem)
        .where(Mensagem.tenant_id == tenant_id, Mensagem.conversa_id == conversa.id)
        .order_by(Mensagem.id)
    ))
    inicio = None
    if conversa.transferida_em is not None:
        corte = _aware(conversa.transferida_em)
        inicio = next((i for i, m in enumerate(mensagens) if _aware(m.criado_em) >= corte), None)
    if inicio is None:  # sem registro de transferência: a partir da primeira resposta humana
        inicio = next((i for i, m in enumerate(mensagens) if m.origem == Origem.humano), None)
        if inicio is None:
            return []
    return mensagens[max(0, inicio - ANTES_DA_TRANSFERENCIA) :]


def _como_texto(trecho: list[Mensagem]) -> str:
    linhas = [f"{_ROTULOS[m.origem]}: {m.texto}" for m in trecho]
    return "\n".join(linhas)[-TRECHO_MAX:]


def _caminho_valido(caminho: str) -> str:
    partes = [conhecimento.limpar_titulo(p) for p in caminho.split(">")]
    partes = [p for p in partes if p][:PROFUNDIDADE_MAX]
    return " > ".join(partes)[:300] if partes else CAMINHO_PADRAO


def extrair(llm: LLM, trecho: list[Mensagem], indice: str) -> list[tuple[str, str, str]]:
    """Pede à IA os pares (pergunta, resposta, caminho). Levanta LLMError/OrganizacaoInvalida."""
    sistema = f"{INSTRUCOES}\n\nÍndice atual da base:\n{indice or '(vazio)'}"
    bruto = llm.responder(
        [{"role": "system", "content": sistema}, {"role": "user", "content": _como_texto(trecho)}]
    )
    dados = extrair_json(bruto)
    itens = dados.get("aprendizados") if isinstance(dados, dict) else None
    if not isinstance(itens, list):
        raise OrganizacaoInvalida("Formato inesperado na resposta da IA.")
    pares: list[tuple[str, str, str]] = []
    for item in itens:
        if not isinstance(item, dict):
            continue
        pergunta, resposta = item.get("pergunta"), item.get("resposta")
        if not (isinstance(pergunta, str) and isinstance(resposta, str)):
            continue
        pergunta, resposta = pergunta.strip(), resposta.strip()
        if not pergunta or not resposta:
            continue
        caminho = item.get("caminho")
        caminho = _caminho_valido(caminho if isinstance(caminho, str) else "")
        pares.append((pergunta, resposta, caminho))
    return pares[:MAXIMO_POR_CONVERSA]


def gerar_ao_devolver(session: Session, tenant_id: int, llm: LLM, conversa: Conversa) -> int:
    """Cria aprendizados pendentes a partir do atendimento humano. Nunca levanta por falha da IA."""
    trecho = trecho_atendido(session, tenant_id, conversa)
    if not any(m.origem == Origem.humano for m in trecho):
        return 0
    indice = conhecimento.indice(conhecimento.ler(session, tenant_id, conhecimento.PUBLICADO))
    try:
        pares = extrair(llm, trecho, indice)
    except (LLMError, OrganizacaoInvalida):
        return 0
    for pergunta, resposta, caminho in pares:
        session.add(Aprendizado(
            tenant_id=tenant_id, conversa_id=conversa.id, pergunta=pergunta, resposta=resposta,
            caminho_sugerido=caminho, status=PENDENTE,
        ))
    return len(pares)


def pendentes(session: Session, tenant_id: int) -> list[Aprendizado]:
    return list(session.scalars(
        select(Aprendizado)
        .where(Aprendizado.tenant_id == tenant_id, Aprendizado.status == PENDENTE)
        .order_by(Aprendizado.id)
    ))


def contar_pendentes(session: Session, tenant_id: int, conversa_id: int | None = None) -> int:
    """Total de pendentes; com `conversa_id`, só os dessa conversa."""
    stmt = (
        select(func.count()).select_from(Aprendizado)
        .where(Aprendizado.tenant_id == tenant_id, Aprendizado.status == PENDENTE)
    )
    if conversa_id is not None:
        stmt = stmt.where(Aprendizado.conversa_id == conversa_id)
    return session.scalar(stmt) or 0


def _pendente(session: Session, tenant_id: int, aprendizado_id: int) -> Aprendizado:
    a = session.get(Aprendizado, aprendizado_id)
    if a is None or a.tenant_id != tenant_id or a.status != PENDENTE:
        raise ValueError("Este aprendizado não está mais pendente.")
    return a


def aprovar(
    session: Session, tenant_id: int, aprendizado_id: int, pergunta: str, resposta: str,
    caminho: str,
) -> None:
    """Publica o par (editável) na árvore e no texto livre, para a reorganização preservá-lo.

    Se o texto livre estouraria TEXTO_MAX, levanta ValueError sem gravar nada.
    """
    a = _pendente(session, tenant_id, aprendizado_id)
    pergunta, resposta = pergunta.strip(), resposta.strip()
    if not pergunta or not resposta:
        raise ValueError("Pergunta e resposta não podem ficar vazias.")
    caminho = _caminho_valido(caminho)
    par = f"P: {pergunta}\nR: {resposta}"
    cfg = configuracao.obter(session, tenant_id)
    texto = cfg.informacoes_texto or ""
    if CABECALHO in texto:
        novo = f"{texto.rstrip()}\n\n{par}"
    else:
        novo = f"{texto.rstrip()}\n\n{CABECALHO}\n{par}" if texto.strip() else f"{CABECALHO}\n{par}"
    if len(novo) > TEXTO_MAX:
        raise ValueError(
            f"O texto das informações passaria de {TEXTO_MAX} caracteres. "
            "Reduza o texto em Informações antes de aprovar."
        )
    # árvore, texto livre e status: um único commit na rota, juntos ou nada
    conhecimento.anexar(session, tenant_id, caminho, par)
    cfg.informacoes_texto = novo
    a.pergunta, a.resposta, a.caminho_sugerido = pergunta, resposta, caminho
    a.status = APROVADO


def descartar(session: Session, tenant_id: int, aprendizado_id: int) -> None:
    _pendente(session, tenant_id, aprendizado_id).status = DESCARTADO
