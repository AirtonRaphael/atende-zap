import pytest
from sqlalchemy import select

from app.models import Configuracao, NoConhecimento
from app.services import conhecimento
from app.services.conhecimento import PUBLICADO, RASCUNHO, No, SemRascunho

ARVORE = [
    No("Horários", "Seg a sex 9h às 18h", [No("Sábado", "9h às 13h")]),
    No("Serviços", "", [No("Corte", "R$ 50", [No("Infantil", "R$ 35")])]),
]


def _titulos(nos):
    return [(n.titulo, n.conteudo, _titulos(n.filhos)) for n in nos]


def test_substituir_e_ler_preserva_ordem_e_hierarquia(session):
    conhecimento.substituir(session, RASCUNHO, ARVORE)
    lido = conhecimento.ler(session, RASCUNHO)
    assert _titulos(lido) == _titulos(ARVORE)
    assert all(n.id for n in lido)
    conhecimento.substituir(session, RASCUNHO, [No("Novo")])  # apaga a versão anterior
    assert [n.titulo for n in conhecimento.ler(session, RASCUNHO)] == ["Novo"]
    assert conhecimento.ler(session, PUBLICADO) == []


def test_publicar_troca_versao_e_limpa_rascunho(session):
    conhecimento.substituir(session, PUBLICADO, [No("Antigo")])
    conhecimento.substituir(session, RASCUNHO, ARVORE)
    conhecimento.publicar(session)
    assert _titulos(conhecimento.ler(session, PUBLICADO)) == _titulos(ARVORE)
    assert conhecimento.ler(session, RASCUNHO) == []
    assert session.scalar(select(NoConhecimento).where(NoConhecimento.titulo == "Antigo")) is None


def test_publicar_sem_rascunho_levanta(session):
    conhecimento.substituir(session, PUBLICADO, [No("Antigo")])
    with pytest.raises(SemRascunho):
        conhecimento.publicar(session)
    assert [n.titulo for n in conhecimento.ler(session, PUBLICADO)] == ["Antigo"]


def test_abrir_sem_acento_e_caixa(session):
    assert conhecimento.abrir(ARVORE, "serviços > corte").titulo == "Corte"
    assert conhecimento.abrir(ARVORE, "SERVICOS>CORTE>infantil").conteudo == "R$ 35"
    assert conhecimento.abrir(ARVORE, "horarios").titulo == "Horários"
    assert conhecimento.abrir(ARVORE, "Serviços > Barba") is None


def test_indice_e_texto_completo():
    assert conhecimento.caminhos(ARVORE) == [
        "Horários", "Horários > Sábado", "Serviços", "Serviços > Corte",
        "Serviços > Corte > Infantil",
    ]
    assert conhecimento.indice(ARVORE).splitlines() == conhecimento.caminhos(ARVORE)
    texto = conhecimento.texto_completo(ARVORE)
    assert texto.splitlines()[:3] == ["Horários", "  Seg a sex 9h às 18h", "  Sábado"]
    assert "    R$ 35" in texto


def test_anexar_cria_caminho_nos_dois(session):
    conhecimento.substituir(session, PUBLICADO, ARVORE)
    conhecimento.substituir(session, RASCUNHO, ARVORE)
    conhecimento.anexar(session, "serviços > Barba", "R$ 30")
    conhecimento.anexar(session, "Horários", "Fechado em feriados")
    for versao in (PUBLICADO, RASCUNHO):
        nos = conhecimento.ler(session, versao)
        assert conhecimento.abrir(nos, "Serviços > Barba").conteudo == "R$ 30"
        assert conhecimento.abrir(nos, "Horários").conteudo == (
            "Seg a sex 9h às 18h\nFechado em feriados"
        )
        assert len(nos) == 2  # "serviços" casou com o existente


def test_anexar_sem_rascunho_so_publicado(session):
    conhecimento.anexar(session, "Novo", "x")
    assert conhecimento.ler(session, RASCUNHO) == []
    assert conhecimento.ler(session, PUBLICADO)[0].conteudo == "x"


def test_editar_no_so_rascunho_marca_arvore_editada(session):
    conhecimento.substituir(session, PUBLICADO, [No("Pub")])
    conhecimento.substituir(session, RASCUNHO, [No("Rasc", "a")])
    pub_id = conhecimento.ler(session, PUBLICADO)[0].id
    rasc_id = conhecimento.ler(session, RASCUNHO)[0].id
    with pytest.raises(ValueError):
        conhecimento.editar_no(session, pub_id, "X", "Y")
    with pytest.raises(ValueError):
        conhecimento.editar_no(session, 9999, "X", "Y")
    assert session.get(Configuracao, 1) is None or not session.get(Configuracao, 1).arvore_editada
    conhecimento.editar_no(session, rasc_id, "Rasc2", "b")
    no = conhecimento.ler(session, RASCUNHO)[0]
    assert (no.titulo, no.conteudo) == ("Rasc2", "b")
    assert session.get(Configuracao, 1).arvore_editada is True
    conhecimento.substituir(session, RASCUNHO, [No("Reorganizado")])  # nova organização
    assert session.get(Configuracao, 1).arvore_editada is False


def test_profundidade_maxima(session):
    quatro = [No("a", "", [No("b", "", [No("c", "", [No("d")])])])]
    with pytest.raises(ValueError):
        conhecimento.substituir(session, RASCUNHO, quatro)
    assert conhecimento.ler(session, RASCUNHO) == []
    tres = [No("a", "", [No("b", "", [No("c")])])]
    conhecimento.substituir(session, RASCUNHO, tres)


@pytest.mark.parametrize("rota", ["/faq", "/faq/1"])
def test_rotas_faq_removidas(client, rota):
    assert client.get(rota).status_code == 404


def test_migracao_converte_faq_em_informacoes_texto(tmp_path, monkeypatch):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text

    from app.core.config import settings

    url = f"sqlite:///{tmp_path / 'm.db'}"
    monkeypatch.setattr(settings, "database_url", url)
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "0006")
    eng = create_engine(url)
    with eng.begin() as c:
        c.execute(text(
            "INSERT INTO faq (pergunta, resposta, palavras_chave, ativo) VALUES "
            "('Abre quando?', 'Das 9h às 18h.', '', 1), ('Antiga?', 'Inativa.', '', 0), "
            "('Entrega?', 'Sim.', '', 1)"
        ))
    command.upgrade(cfg, "0007")
    with eng.connect() as c:
        linha = c.execute(
            text("SELECT informacoes_texto, arvore_editada FROM configuracao")
        ).one()
        assert tuple(linha) == ("P: Abre quando?\nR: Das 9h às 18h.\n\nP: Entrega?\nR: Sim.", 0)
        assert "faq" not in {
            r[0] for r in c.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))
        }
    command.downgrade(cfg, "0006")
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM faq")).scalar() == 0
    eng.dispose()


def test_titulo_com_separador_e_substituido_e_abre(session):
    conhecimento.substituir(session, RASCUNHO, [No("Pizza > Doce", "c", [No("A > B", "x")])])
    arvore = conhecimento.ler(session, RASCUNHO)
    assert arvore[0].titulo == "Pizza - Doce"
    assert conhecimento.abrir(arvore, "Pizza - Doce > A - B").conteudo == "x"
    linha = session.scalars(select(NoConhecimento).where(NoConhecimento.titulo == "A - B")).one()
    conhecimento.editar_no(session, linha.id, "C > D", "y")
    assert conhecimento.ler(session, RASCUNHO)[0].filhos[0].titulo == "C - D"


@pytest.mark.parametrize("titulo", ["", "   "])
def test_editar_no_rejeita_titulo_vazio(session, titulo):
    conhecimento.substituir(session, RASCUNHO, [No("Rasc", "a")])
    no_id = conhecimento.ler(session, RASCUNHO)[0].id
    with pytest.raises(ValueError, match="título"):
        conhecimento.editar_no(session, no_id, titulo, "b")
    assert conhecimento.ler(session, RASCUNHO)[0].titulo == "Rasc"
