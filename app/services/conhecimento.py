"""Base de conhecimento do negócio: árvore de tópicos com rascunho e versão publicada.

O agente só lê a versão publicada. O rascunho é a árvore organizada pela IA (ou editada
no painel) que o dono revisa antes de publicar.
"""
import unicodedata
from dataclasses import dataclass, field

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models.conhecimento import NoConhecimento
from app.services import configuracao

RASCUNHO = "rascunho"
PUBLICADO = "publicado"

TEXTO_MAX = 30000  # limite do texto livre que o dono cola
PROFUNDIDADE_MAX = 3
SEPARADOR = " > "
INDENTACAO = "  "


@dataclass
class No:
    titulo: str
    conteudo: str = ""
    filhos: list["No"] = field(default_factory=list)
    id: int | None = None


class SemRascunho(Exception):
    """Não há rascunho para publicar."""


def normalizar(texto: str) -> str:
    """Minúsculas e sem acento: 'Horário' -> 'horario'."""
    sem_acento = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return sem_acento.lower()


def limpar_titulo(titulo: str) -> str:
    """Título sem o separador de caminho (">"), que impediria abrir o nó."""
    return titulo.replace(">", "-").strip()[:120]


def _profundidade(nos: list[No]) -> int:
    return 1 + max((_profundidade(n.filhos) for n in nos), default=0) if nos else 0


def ler(session: Session, tenant_id: int, versao: str) -> list[No]:
    linhas = session.scalars(
        select(NoConhecimento)
        .where(NoConhecimento.tenant_id == tenant_id, NoConhecimento.versao == versao)
        .order_by(NoConhecimento.ordem, NoConhecimento.id)
    ).all()
    por_id = {r.id: No(r.titulo, r.conteudo, [], r.id) for r in linhas}
    raiz: list[No] = []
    for linha in linhas:
        pai = por_id.get(linha.pai_id) if linha.pai_id is not None else None
        (pai.filhos if pai else raiz).append(por_id[linha.id])
    return raiz


def _gravar(
    session: Session, tenant_id: int, versao: str, nos: list[No], pai_id: int | None
) -> None:
    for ordem, no in enumerate(nos):
        linha = NoConhecimento(
            tenant_id=tenant_id, versao=versao, pai_id=pai_id, titulo=limpar_titulo(no.titulo),
            conteudo=no.conteudo, ordem=ordem,
        )
        session.add(linha)
        session.flush()
        no.id = linha.id
        _gravar(session, tenant_id, versao, no.filhos, linha.id)


def substituir(session: Session, tenant_id: int, versao: str, nos: list[No]) -> None:
    """Apaga a versão e grava a nova árvore."""
    if _profundidade(nos) > PROFUNDIDADE_MAX:
        raise ValueError(f"A árvore passa de {PROFUNDIDADE_MAX} níveis.")
    session.execute(
        delete(NoConhecimento)
        .where(NoConhecimento.tenant_id == tenant_id, NoConhecimento.versao == versao)
        .execution_options(synchronize_session=False)
    )
    session.expire_all()
    _gravar(session, tenant_id, versao, nos, None)
    if versao == RASCUNHO:  # nova organização: edições manuais anteriores já entraram nela
        configuracao.obter(session, tenant_id).arvore_editada = False


def publicar(session: Session, tenant_id: int) -> None:
    """Rascunho vira o publicado; o rascunho fica vazio."""
    rascunho = session.scalars(
        select(NoConhecimento).where(
            NoConhecimento.tenant_id == tenant_id, NoConhecimento.versao == RASCUNHO
        )
    ).all()
    if not rascunho:
        raise SemRascunho("Não há rascunho para publicar.")
    session.execute(
        delete(NoConhecimento)
        .where(NoConhecimento.tenant_id == tenant_id, NoConhecimento.versao == PUBLICADO)
        .execution_options(synchronize_session=False)
    )
    session.expire_all()
    for linha in rascunho:
        linha.versao = PUBLICADO


def editar_no(session: Session, tenant_id: int, no_id: int, titulo: str, conteudo: str) -> None:
    linha = session.get(NoConhecimento, no_id)
    if linha is None or linha.tenant_id != tenant_id or linha.versao != RASCUNHO:
        raise ValueError("Só dá para editar nós do rascunho.")
    novo_titulo = limpar_titulo(titulo)
    if not novo_titulo:
        raise ValueError("O título do tópico não pode ficar vazio.")
    linha.titulo = novo_titulo
    linha.conteudo = conteudo
    configuracao.obter(session, tenant_id).arvore_editada = True


def caminhos(nos: list[No], prefixo: str = "") -> list[str]:
    resultado: list[str] = []
    for no in nos:
        caminho = prefixo + no.titulo
        resultado.append(caminho)
        resultado += caminhos(no.filhos, caminho + SEPARADOR)
    return resultado


def indice(nos: list[No]) -> str:
    return "\n".join(caminhos(nos))


def texto_conteudo(nos: list[No]) -> str:
    """Só o conteúdo dos nós (sem os títulos), um por linha."""
    linhas: list[str] = []
    for no in nos:
        linhas += [t.strip() for t in no.conteudo.splitlines() if t.strip()]
        sub = texto_conteudo(no.filhos)
        if sub:
            linhas.append(sub)
    return "\n".join(linhas)


def texto_completo(nos: list[No], nivel: int = 0) -> str:
    linhas: list[str] = []
    for no in nos:
        linhas.append(INDENTACAO * nivel + no.titulo)
        linhas += [INDENTACAO * (nivel + 1) + t for t in no.conteudo.splitlines() if t.strip()]
        sub = texto_completo(no.filhos, nivel + 1)
        if sub:
            linhas.append(sub)
    return "\n".join(linhas)


def _partes(caminho: str) -> list[str]:
    return [p.strip() for p in caminho.split(SEPARADOR.strip()) if p.strip()]


def _anexar_na_versao(
    session: Session, tenant_id: int, versao: str, partes: list[str], texto: str
) -> None:
    pai_id: int | None = None
    linha: NoConhecimento | None = None
    for parte in partes:
        irmaos = session.scalars(
            select(NoConhecimento)
            .where(
                NoConhecimento.tenant_id == tenant_id,
                NoConhecimento.versao == versao,
                NoConhecimento.pai_id == pai_id,
            )
            .order_by(NoConhecimento.ordem, NoConhecimento.id)
        ).all()
        alvo = normalizar(parte)
        linha = next((i for i in irmaos if normalizar(i.titulo) == alvo), None)
        if linha is None:
            linha = NoConhecimento(
                tenant_id=tenant_id, versao=versao, pai_id=pai_id, titulo=parte[:120],
                conteudo="", ordem=len(irmaos),
            )
            session.add(linha)
            session.flush()
        pai_id = linha.id
    assert linha is not None
    linha.conteudo = f"{linha.conteudo}\n{texto}" if linha.conteudo else texto


def anexar(session: Session, tenant_id: int, caminho: str, texto: str) -> None:
    """Acrescenta `texto` ao nó do caminho, criando os que faltam, no publicado e no
    rascunho (se houver um). Quem chama confirma a transação."""
    partes = _partes(caminho)
    if not partes or len(partes) > PROFUNDIDADE_MAX:
        raise ValueError("Caminho inválido.")
    versoes = [PUBLICADO]
    if session.scalar(
        select(NoConhecimento.id)
        .where(NoConhecimento.tenant_id == tenant_id, NoConhecimento.versao == RASCUNHO)
        .limit(1)
    ):
        versoes.append(RASCUNHO)
    for versao in versoes:
        _anexar_na_versao(session, tenant_id, versao, partes, texto)
