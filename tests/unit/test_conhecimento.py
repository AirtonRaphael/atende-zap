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


def test_substituir_e_ler_preserva_ordem_e_hierarquia(session, tenant):
    conhecimento.substituir(session, tenant.id, RASCUNHO, ARVORE)
    lido = conhecimento.ler(session, tenant.id, RASCUNHO)
    assert _titulos(lido) == _titulos(ARVORE)
    assert all(n.id for n in lido)
    conhecimento.substituir(session, tenant.id, RASCUNHO, [No("Novo")])  # apaga a versão anterior
    assert [n.titulo for n in conhecimento.ler(session, tenant.id, RASCUNHO)] == ["Novo"]
    assert conhecimento.ler(session, tenant.id, PUBLICADO) == []


def test_publicar_troca_versao_e_limpa_rascunho(session, tenant):
    conhecimento.substituir(session, tenant.id, PUBLICADO, [No("Antigo")])
    conhecimento.substituir(session, tenant.id, RASCUNHO, ARVORE)
    conhecimento.publicar(session, tenant.id)
    assert _titulos(conhecimento.ler(session, tenant.id, PUBLICADO)) == _titulos(ARVORE)
    assert conhecimento.ler(session, tenant.id, RASCUNHO) == []
    assert session.scalar(select(NoConhecimento).where(NoConhecimento.titulo == "Antigo")) is None


def test_publicar_sem_rascunho_levanta(session, tenant):
    conhecimento.substituir(session, tenant.id, PUBLICADO, [No("Antigo")])
    with pytest.raises(SemRascunho):
        conhecimento.publicar(session, tenant.id)
    assert [n.titulo for n in conhecimento.ler(session, tenant.id, PUBLICADO)] == ["Antigo"]


def test_indice_e_texto_completo():
    assert conhecimento.caminhos(ARVORE) == [
        "Horários", "Horários > Sábado", "Serviços", "Serviços > Corte",
        "Serviços > Corte > Infantil",
    ]
    assert conhecimento.indice(ARVORE).splitlines() == conhecimento.caminhos(ARVORE)
    texto = conhecimento.texto_completo(ARVORE)
    assert texto.splitlines()[:3] == ["Horários", "  Seg a sex 9h às 18h", "  Sábado"]
    assert "    R$ 35" in texto


def test_anexar_cria_caminho_nos_dois(session, tenant):
    conhecimento.substituir(session, tenant.id, PUBLICADO, ARVORE)
    conhecimento.substituir(session, tenant.id, RASCUNHO, ARVORE)
    conhecimento.anexar(session, tenant.id, "serviços > Barba", "R$ 30")
    conhecimento.anexar(session, tenant.id, "Horários", "Fechado em feriados")
    for versao in (PUBLICADO, RASCUNHO):
        nos = conhecimento.ler(session, tenant.id, versao)
        servicos = next(n for n in nos if n.titulo == "Serviços")
        horarios = next(n for n in nos if n.titulo == "Horários")
        assert next(f for f in servicos.filhos if f.titulo == "Barba").conteudo == "R$ 30"
        assert horarios.conteudo == "Seg a sex 9h às 18h\nFechado em feriados"
        assert len(nos) == 2  # "serviços" casou com o existente


def test_anexar_sem_rascunho_so_publicado(session, tenant):
    conhecimento.anexar(session, tenant.id, "Novo", "x")
    assert conhecimento.ler(session, tenant.id, RASCUNHO) == []
    assert conhecimento.ler(session, tenant.id, PUBLICADO)[0].conteudo == "x"


def test_editar_no_so_rascunho_marca_arvore_editada(session, tenant):
    conhecimento.substituir(session, tenant.id, PUBLICADO, [No("Pub")])
    conhecimento.substituir(session, tenant.id, RASCUNHO, [No("Rasc", "a")])
    pub_id = conhecimento.ler(session, tenant.id, PUBLICADO)[0].id
    rasc_id = conhecimento.ler(session, tenant.id, RASCUNHO)[0].id
    with pytest.raises(ValueError):
        conhecimento.editar_no(session, tenant.id, pub_id, "X", "Y")
    with pytest.raises(ValueError):
        conhecimento.editar_no(session, tenant.id, 9999, "X", "Y")
    assert session.get(Configuracao, 1) is None or not session.get(Configuracao, 1).arvore_editada
    conhecimento.editar_no(session, tenant.id, rasc_id, "Rasc2", "b")
    no = conhecimento.ler(session, tenant.id, RASCUNHO)[0]
    assert (no.titulo, no.conteudo) == ("Rasc2", "b")
    assert session.get(Configuracao, 1).arvore_editada is True
    conhecimento.substituir(session, tenant.id, RASCUNHO, [No("Reorganizado")])  # nova organização
    assert session.get(Configuracao, 1).arvore_editada is False


def test_profundidade_maxima(session, tenant):
    quatro = [No("a", "", [No("b", "", [No("c", "", [No("d")])])])]
    with pytest.raises(ValueError):
        conhecimento.substituir(session, tenant.id, RASCUNHO, quatro)
    assert conhecimento.ler(session, tenant.id, RASCUNHO) == []
    tres = [No("a", "", [No("b", "", [No("c")])])]
    conhecimento.substituir(session, tenant.id, RASCUNHO, tres)


def test_arvore_e_isolada_por_tenant(session, tenant):
    from app.models.tenant import Tenant

    outro = Tenant(slug="outro-conhecimento", nome="Outro negócio")
    session.add(outro)
    session.commit()
    conhecimento.substituir(session, tenant.id, RASCUNHO, [No("Do tenant A")])
    conhecimento.substituir(session, outro.id, RASCUNHO, [No("Do tenant B")])
    assert [n.titulo for n in conhecimento.ler(session, tenant.id, RASCUNHO)] == ["Do tenant A"]
    assert [n.titulo for n in conhecimento.ler(session, outro.id, RASCUNHO)] == ["Do tenant B"]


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


def test_titulo_com_separador_e_substituido_e_abre(session, tenant):
    conhecimento.substituir(session, tenant.id, RASCUNHO, [No("Pizza > Doce", "c", [No("A > B", "x")])])
    arvore = conhecimento.ler(session, tenant.id, RASCUNHO)
    assert arvore[0].titulo == "Pizza - Doce"
    assert arvore[0].filhos[0].titulo == "A - B" and arvore[0].filhos[0].conteudo == "x"
    linha = session.scalars(select(NoConhecimento).where(NoConhecimento.titulo == "A - B")).one()
    conhecimento.editar_no(session, tenant.id, linha.id, "C > D", "y")
    assert conhecimento.ler(session, tenant.id, RASCUNHO)[0].filhos[0].titulo == "C - D"


@pytest.mark.parametrize("titulo", ["", "   "])
def test_editar_no_rejeita_titulo_vazio(session, tenant, titulo):
    conhecimento.substituir(session, tenant.id, RASCUNHO, [No("Rasc", "a")])
    no_id = conhecimento.ler(session, tenant.id, RASCUNHO)[0].id
    with pytest.raises(ValueError, match="título"):
        conhecimento.editar_no(session, tenant.id, no_id, titulo, "b")
    assert conhecimento.ler(session, tenant.id, RASCUNHO)[0].titulo == "Rasc"
