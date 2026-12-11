"""Catálogo de serviços (nome, preço, duração): fonte autoritativa do bot e da agenda."""
import difflib
import re
from decimal import Decimal, InvalidOperation

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import Servico
from app.services.conhecimento import normalizar

DURACAO_MIN, DURACAO_MAX = 15, 480
MAXIMO = 100  # serviços no catálogo
NOME_MAX = 120
DESCRICAO_MAX = 300
PRECO_MAX = Decimal("1000000")
CORTE_PARECIDO = 0.8
CORTE_SUGESTAO = 0.4
SUGESTOES_MAX = 5
TAMANHO_MIN_PARTE = 3  # busca por "contém" só com pelo menos isto
_PRECO = re.compile(r"\d+([.,]\d{1,2})?|\d{1,3}(\.\d{3})+(,\d{1,2})?")
_MILHAR = re.compile(r"\d{1,3}(\.\d{3})+")


class ServicosInvalidos(ValueError):
    """Lista rejeitada; a mensagem é em português e segura para exibir."""


def listar(session: Session, tenant_id: int, so_ativos: bool = True) -> list[Servico]:
    stmt = (
        select(Servico)
        .where(Servico.tenant_id == tenant_id)
        .order_by(Servico.ordem, Servico.id)
    )
    if so_ativos:
        stmt = stmt.where(Servico.ativo.is_(True))
    return list(session.scalars(stmt))


def _preco(valor: object) -> Decimal | None:
    if valor is None:
        return None
    if isinstance(valor, Decimal):
        achado = valor
        if not achado.is_finite():
            raise ValueError
    else:
        texto = str(valor).strip().removeprefix("R$").strip()
        if not texto:
            return None
        if not _PRECO.fullmatch(texto):
            raise ValueError
        if "," in texto or _MILHAR.fullmatch(texto):  # 1.200,50 e 1.200 (ponto de milhar)
            texto = texto.replace(".", "").replace(",", ".")
        try:
            achado = Decimal(texto)
        except InvalidOperation:
            raise ValueError from None
    try:
        if achado < 0 or achado >= PRECO_MAX:
            raise ValueError
        return achado.quantize(Decimal("0.01"))
    except InvalidOperation:  # valor estranho (NaN, expoente enorme)
        raise ValueError from None


def _duracao(valor: object) -> int:
    texto = str(valor).strip() if valor is not None else ""
    if not (texto.isascii() and texto.isdigit()) or not (
        DURACAO_MIN <= int(texto) <= DURACAO_MAX
    ):
        raise ValueError
    return int(texto)


def salvar_lista(session: Session, tenant_id: int, itens: list[dict]) -> list[Servico]:
    """Substitui o catálogo (a rota confirma), na ordem recebida. Cada item tem `nome`, `preco`
    (vazio = sob consulta), `duracao_min`, `descricao` e `ativo`. Levanta `ServicosInvalidos`
    sem gravar nada."""
    if len(itens) > MAXIMO:
        raise ServicosInvalidos(f"Cadastre até {MAXIMO} serviços.")
    novos: list[Servico] = []
    vistos: set[str] = set()
    for n, item in enumerate(itens, start=1):
        rotulo = f"Serviço {item.get('linha', n)}"  # `linha`: posição na tela, se informada
        nome = " ".join(str(item.get("nome") or "").split())
        if not nome:
            raise ServicosInvalidos(f"{rotulo}: informe o nome.")
        if len(nome) > NOME_MAX:
            raise ServicosInvalidos(f"{rotulo}: o nome passa de {NOME_MAX} caracteres.")
        chave = normalizar(nome)
        if chave in vistos:
            raise ServicosInvalidos(f"{rotulo}: já existe outro serviço com esse nome.")
        vistos.add(chave)
        try:
            preco = _preco(item.get("preco"))
        except ValueError:
            raise ServicosInvalidos(
                f"{rotulo}: preço inválido (use números, ex.: 120,00)."
            ) from None
        try:
            duracao = _duracao(item.get("duracao_min"))
        except ValueError:
            raise ServicosInvalidos(
                f"{rotulo}: a duração deve ficar entre {DURACAO_MIN} e {DURACAO_MAX} minutos."
            ) from None
        descricao = " ".join(str(item.get("descricao") or "").split())
        if len(descricao) > DESCRICAO_MAX:
            raise ServicosInvalidos(
                f"{rotulo}: a descrição passa de {DESCRICAO_MAX} caracteres."
            )
        novos.append(
            Servico(
                tenant_id=tenant_id, nome=nome, preco=preco, duracao_min=duracao,
                descricao=descricao, ativo=bool(item.get("ativo", True)), ordem=n - 1,
            )
        )
    session.execute(delete(Servico).where(Servico.tenant_id == tenant_id))
    session.add_all(novos)
    return novos


def _reais(valor: Decimal) -> str:
    inteiro, centavos = f"{valor:,.2f}".split(".")
    return f"R$ {inteiro.replace(',', '.')},{centavos}"


def preco_texto(s: Servico) -> str:
    return "sob consulta" if s.preco is None else _reais(s.preco)


def descrever(lista: list[Servico]) -> str:
    """Bloco do prompt: uma linha por serviço, na ordem do catálogo (determinístico)."""
    if not lista:
        return "Serviços: (nenhum cadastrado)"
    linhas = ["Serviços (nome — preço — duração):"]
    for s in lista:
        linhas.append(f"- {' '.join(s.nome.split())} — {preco_texto(s)} — {s.duracao_min} min")
    return "\n".join(linhas)


def _contem_palavras(texto: str, parte: str) -> bool:
    """`parte` aparece em `texto` como palavra(s) inteira(s)."""
    return re.search(rf"(?<!\w){re.escape(parte)}(?!\w)", texto) is not None


def _palavras_inteiras(alvo: str, nome: str) -> bool:
    """Contenção por palavras inteiras nos dois sentidos: o pedido dentro do nome do catálogo
    ("depilação" para "Depilação completa") ou o nome dentro do pedido ("Depilação completa"
    para "Depilação"). Só vale quando um único serviço casa (ver `buscar`)."""
    return _contem_palavras(nome, alvo) or (
        len(nome) >= TAMANHO_MIN_PARTE and _contem_palavras(alvo, nome)
    )


def buscar(session: Session, tenant_id: int, nome: str) -> Servico | None:
    """Serviço ativo pelo nome: igualdade (sem acento/caixa); depois contenção por palavras
    inteiras em qualquer sentido, só se exatamente UM serviço casar (com "Depilação axila" e
    "Depilação perna", "depilação" é ambíguo = None); por fim parecido (corte 0,8), também
    único. Quem usa o resultado deve ecoar o nome resolvido ao cliente para ele conferir."""
    alvo = normalizar(" ".join((nome or "").split()))
    if not alvo:
        return None
    por_nome = {normalizar(s.nome): s for s in listar(session, tenant_id)}
    if alvo in por_nome:
        return por_nome[alvo]
    if len(alvo) >= TAMANHO_MIN_PARTE:
        contem = [s for n, s in por_nome.items() if _palavras_inteiras(alvo, n)]
        if contem:
            return contem[0] if len(contem) == 1 else None
    parecidos = difflib.get_close_matches(alvo, list(por_nome), n=2, cutoff=CORTE_PARECIDO)
    return por_nome[parecidos[0]] if len(parecidos) == 1 else None


def sugestoes(session: Session, tenant_id: int, nome: str) -> list[str]:
    """Até 5 nomes de serviços ativos parecidos com `nome` (para o bot oferecer ao cliente)."""
    alvo = normalizar(" ".join((nome or "").split()))
    if not alvo:
        return []
    por_nome = {normalizar(s.nome): s.nome for s in listar(session, tenant_id)}
    achados = [
        n for n in por_nome if len(alvo) >= TAMANHO_MIN_PARTE and _palavras_inteiras(alvo, n)
    ]
    for n in difflib.get_close_matches(
        alvo, list(por_nome), n=SUGESTOES_MAX, cutoff=CORTE_SUGESTAO
    ):
        if n not in achados:
            achados.append(n)
    return [por_nome[n] for n in achados[:SUGESTOES_MAX]]
