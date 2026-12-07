import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.integrations.calendario import FakeCalendar
from app.llm import ChamadaFerramenta
from app.models import Agendamento, Cliente
from app.services import conhecimento, servicos
from app.services.conhecimento import No
from app.services.ferramentas import FERRAMENTAS, Contexto, executar
from tests.unit.horarios import gravar

DUR = {"servico": "Limpeza de pele"}
FUSO = ZoneInfo("America/Sao_Paulo")
AGORA = datetime(2026, 12, 9, 12, 0, tzinfo=FUSO)  # quarta
TEL = "5511999990000"


@pytest.fixture(autouse=True)
def horario(session, monkeypatch):
    monkeypatch.setattr(settings, "agenda_fuso", "America/Sao_Paulo")
    monkeypatch.setattr(settings, "agenda_passo_min", 60)
    gravar(session, abre="18:00", fecha="21:00")
    servicos.salvar_lista(session, [
        {"nome": "Limpeza de pele", "preco": "120", "duracao_min": "60"},
        {"nome": "Combo longo", "preco": "", "duracao_min": "120"},
        {"nome": "Retoque", "preco": "30", "duracao_min": "15"},
        {"nome": "Antigo", "preco": "30", "duracao_min": "60", "ativo": False},
    ])


def _ctx(session, cal, agora=AGORA):
    return Contexto(session, cal, TEL, "Ana", agora)


def _run(ctx, nome, args):
    return json.loads(executar(ctx, ChamadaFerramenta("c", nome, args)))


def test_schemas():
    nomes = [f["function"]["name"] for f in FERRAMENTAS]
    assert nomes == [
        "consultar_horarios", "agendar", "transferir_para_humano", "consultar_informacoes"
    ]
    ag = FERRAMENTAS[1]["function"]["parameters"]
    assert ag["required"] == ["data_hora", "servico"]
    cons = FERRAMENTAS[0]["function"]["parameters"]
    assert cons["required"] == ["data", "servico"]
    for params in (cons, ag):
        assert "duracao_min" not in params["properties"]
        assert params["properties"]["servico"] == {
            "type": "string",
            "description": "Nome do serviço, exatamente como na lista de serviços",
        }
    assert "telefone" not in ag["properties"]


def test_consultar_horarios(session, fake_cal):
    r = _run(_ctx(session, fake_cal), "consultar_horarios", {**DUR, "data": "2026-12-10"})
    assert r == {
        "data": "2026-12-10", "servico": "Limpeza de pele", "duracao_min": 60,
        "livres": ["18:00", "19:00", "20:00"],
    }


def test_consultar_domingo_fechado_explica_o_motivo(session, fake_cal):
    r = _run(_ctx(session, fake_cal), "consultar_horarios", {**DUR, "data": "2026-12-13"})
    assert r == {
        "data": "2026-12-13", "servico": "Limpeza de pele", "duracao_min": 60,
        "livres": [],
        "motivo": "dia fechado",
        "dias_abertos": ["segunda", "terça", "quarta", "quinta", "sexta", "sábado"],
    }


def test_consultar_dia_passado_e_fora_do_prazo(session, fake_cal):
    r = _run(_ctx(session, fake_cal), "consultar_horarios", {**DUR, "data": "2026-12-08"})
    assert r["livres"] == [] and r["motivo"] == "dia passado" and "dias_abertos" not in r
    r = _run(_ctx(session, fake_cal), "consultar_horarios", {**DUR, "data": "2027-06-01"})
    assert r["motivo"] == "fora do prazo"


def test_consultar_dia_lotado(session, fake_cal):
    for h in (18, 19, 20):
        _run(_ctx(session, fake_cal), "agendar", {**DUR, "data_hora": f"2026-12-10T{h}:00"})
    r = _run(_ctx(session, fake_cal), "consultar_horarios", {**DUR, "data": "2026-12-10"})
    assert r == {
        "data": "2026-12-10", "servico": "Limpeza de pele", "duracao_min": 60, "livres": [],
        "motivo": "sem vagas",
    }


def test_servico_obrigatorio_e_do_catalogo(session, fake_cal):
    for ruim in (None, "", "  ", 60, True, "Inexistente", "Antigo"):
        extra = {} if ruim is None else {"servico": ruim}
        r = _run(_ctx(session, fake_cal), "consultar_horarios", {"data": "2026-12-10"} | extra)
        assert "erro" in r, ruim
        r = _run(_ctx(session, fake_cal), "agendar", {"data_hora": "2026-12-10T19:00"} | extra)
        assert "erro" in r, ruim
    assert fake_cal.eventos == []


def test_servico_nao_encontrado_lista_os_nomes_sem_quebrar(session, fake_cal):
    esperado = {
        "erro": "Serviço não encontrado",
        "servicos": ["Limpeza de pele", "Combo longo", "Retoque"],
    }
    r = _run(_ctx(session, fake_cal), "consultar_horarios",
             {"data": "2026-12-10", "servico": "Manicure"})
    assert r == esperado
    r = _run(_ctx(session, fake_cal), "agendar",
             {"data_hora": "2026-12-10T19:00", "servico": "Manicure"})
    assert r == esperado
    assert fake_cal.eventos == []


def test_servico_parcial_ecoa_o_nome_e_a_duracao_do_catalogo(session, fake_cal):
    r = _run(_ctx(session, fake_cal), "consultar_horarios",
             {"data": "2026-12-10", "servico": "Combo"})
    assert (r["servico"], r["duracao_min"]) == ("Combo longo", 120)
    r = _run(_ctx(session, fake_cal), "agendar",
             {"data_hora": "2026-12-10T18:00", "servico": "combo"})
    assert (r["servico"], r["duracao_min"]) == ("Combo longo", 120)


def test_pedido_maior_que_o_nome_do_catalogo_ecoa_o_servico_resolvido(session, fake_cal):
    servicos.salvar_lista(session, [{"nome": "Depilação", "duracao_min": "30"}])
    r = _run(_ctx(session, fake_cal), "consultar_horarios",
             {"data": "2026-12-10", "servico": "Depilação completa"})
    assert (r["servico"], r["duracao_min"]) == ("Depilação", 30)  # o bot vê o nome real
    r = _run(_ctx(session, fake_cal), "agendar",
             {"data_hora": "2026-12-10T18:00", "servico": "Depilação completa"})
    assert (r["servico"], r["duracao_min"]) == ("Depilação", 30)


def test_servico_inexistente_continua_erro_com_lista(session, fake_cal):
    servicos.salvar_lista(session, [{"nome": "Depilação", "duracao_min": "30"}])
    r = _run(_ctx(session, fake_cal), "agendar",
             {"data_hora": "2026-12-10T18:00", "servico": "Massagem"})
    assert r == {"erro": "Serviço não encontrado", "servicos": ["Depilação"]}
    assert fake_cal.eventos == []


def test_servico_ambiguo_e_nao_encontrado(session, fake_cal):
    servicos.salvar_lista(session, [
        {"nome": "Massagem relaxante", "duracao_min": "60"},
        {"nome": "Massagem modeladora", "duracao_min": "45"},
    ])
    r = _run(_ctx(session, fake_cal), "agendar",
             {"data_hora": "2026-12-10T18:00", "servico": "massagem"})
    assert r["erro"] == "Serviço não encontrado"
    assert set(r["servicos"]) == {"Massagem relaxante", "Massagem modeladora"}


def test_evento_leva_o_nome_do_servico(session, fake_cal):
    _run(_ctx(session, fake_cal), "agendar", {**DUR, "data_hora": "2026-12-10T19:00"})
    ev = fake_cal.eventos[0]
    assert ev.titulo == "Reserva: Ana - Limpeza de pele"
    assert "Serviço: Limpeza de pele" in ev.descricao


def test_servico_parecido_traz_sugestoes(session, fake_cal):
    r = _run(_ctx(session, fake_cal), "consultar_horarios",
             {"data": "2026-12-10", "servico": "Limpesa"})
    assert r["erro"] == "Serviço não encontrado" and "Limpeza de pele" in r["servicos"]


def test_servico_aceita_acento_e_caixa(session, fake_cal):
    r = _run(_ctx(session, fake_cal), "consultar_horarios",
             {"data": "2026-12-10", "servico": "LIMPEZA DE PELE"})
    assert r["livres"] == ["18:00", "19:00", "20:00"]


def test_duracao_longa_so_oferece_inicios_que_cabem(session, fake_cal):
    r = _run(_ctx(session, fake_cal), "consultar_horarios",
             {"data": "2026-12-10", "servico": "Combo longo"})
    assert r["livres"] == ["18:00", "19:00"]
    r = _run(_ctx(session, fake_cal), "consultar_horarios",
             {"data": "2026-12-10", "servico": "Retoque"})
    assert r["livres"] == ["18:00", "19:00", "20:00"]  # grade de 60 neste teste


def test_agendar_usa_a_duracao_do_catalogo(session, fake_cal):
    r = _run(_ctx(session, fake_cal), "agendar",
             {"data_hora": "2026-12-10T18:00", "servico": "Combo longo"})
    assert r["ok"] is True
    ag = session.scalars(select(Agendamento)).one()
    assert (ag.fim - ag.inicio).total_seconds() == 120 * 60


def test_duracao_min_enviada_pelo_modelo_e_ignorada(session, fake_cal):
    r = _run(_ctx(session, fake_cal), "agendar",
             {"data_hora": "2026-12-10T18:00", "servico": "Combo longo", "duracao_min": 15})
    assert r["ok"] is True
    ag = session.scalars(select(Agendamento)).one()
    assert (ag.fim - ag.inicio).total_seconds() == 120 * 60


def test_agendar_cria_evento_e_confirma(session, fake_cal):
    ctx = _ctx(session, fake_cal)
    r = _run(ctx, "agendar", {**DUR, "data_hora": "2026-12-10T19:00", "nome": "Ana"})
    assert r == {
        "ok": True, "inicio": "10/12/2026 às 19:00", "fim": "20:00",
        "servico": "Limpeza de pele", "duracao_min": 60,
    }
    assert len(fake_cal.eventos) == 1
    assert ctx.agendado == datetime(2026, 12, 10, 19, 0, tzinfo=FUSO)


def test_agendar_fora_do_horario_devolve_erro(session, fake_cal):
    ctx = _ctx(session, fake_cal)
    r = _run(ctx, "agendar", {**DUR, "data_hora": "2026-12-13T19:00"})  # domingo
    assert r == {"erro": "Fora do horário de atendimento"}
    assert ctx.agendado is None and fake_cal.eventos == []


def test_agendar_usa_telefone_da_conversa(session, fake_cal):
    args = {**DUR, "data_hora": "2026-12-10T19:00", "telefone": "5599000000000"}
    assert _run(_ctx(session, fake_cal), "agendar", args)["ok"] is True
    ag = session.scalars(select(Agendamento)).one()
    assert session.get(Cliente, ag.cliente_id).telefone == TEL


def test_agendar_horario_ocupado(session, fake_cal):
    _run(_ctx(session, fake_cal), "agendar", {**DUR, "data_hora": "2026-12-10T19:00"})
    outro = Contexto(session, fake_cal, "5511777770000", "Caio", AGORA)
    assert _run(outro, "agendar", {**DUR, "data_hora": "2026-12-10T19:00"}) == {
        "erro": "Horário indisponível"
    }


@pytest.mark.parametrize(
    ("nome", "args"),
    [
        ("consultar_horarios", {**DUR, "data": "amanhã"}),
        ("consultar_horarios", {}),
        ("agendar", {**DUR, "data_hora": "2026-12-10"}),
        ("agendar", {**DUR, "data_hora": "2026-12-01T19:00"}),
        ("agendar", {**DUR, "data_hora": 5}),
        ("nao_existe", {}),
    ],
)
def test_ferramenta_com_argumento_invalido_devolve_erro(session, fake_cal, nome, args):
    assert "erro" in _run(_ctx(session, fake_cal), nome, args)


def test_agenda_fora_do_ar(session):
    cal = FakeCalendar(falhar=True)
    r = _run(_ctx(session, cal), "consultar_horarios", {**DUR, "data": "2026-12-10"})
    assert r == {"erro": "Agenda indisponível agora"}
    r = _run(_ctx(session, cal), "agendar", {**DUR, "data_hora": "2026-12-10T19:00"})
    assert r == {"erro": "Agenda indisponível agora"}


def test_transferir_marca_contexto(session, fake_cal):
    ctx = _ctx(session, fake_cal)
    assert _run(ctx, "transferir_para_humano", {"motivo": "reclamação"}) == {"ok": True}
    assert ctx.transferir is True


def test_erro_inesperado_desfaz_so_o_que_nao_foi_gravado(session, fake_cal, monkeypatch):
    cliente = Cliente(telefone=TEL, nome="Ana")
    session.add(cliente)
    session.commit()  # como conversa.processar: a mensagem do cliente já foi gravada

    def quebra(s, *a, **k):
        s.add(Cliente(telefone=TEL))  # erro de banco: sessão pendente de rollback
        s.flush()

    monkeypatch.setattr("app.services.ferramentas.horarios_livres", quebra)
    r = _run(_ctx(session, fake_cal), "consultar_horarios", {**DUR, "data": "2026-12-10"})
    assert r == {"erro": "Não foi possível concluir a ação"}
    # a sessão continua utilizável e o que foi gravado antes sobrevive
    session.add(Cliente(telefone="5511888880000"))
    session.commit()
    assert session.scalars(select(Cliente).where(Cliente.telefone == TEL)).one().nome == "Ana"


def test_agendar_persiste_no_caminho_feliz(session, fake_cal):
    _run(_ctx(session, fake_cal), "agendar", {**DUR, "data_hora": "2026-12-10T20:00"})
    session.expire_all()
    assert len(session.scalars(select(Agendamento)).all()) == 1


def _publicar_servicos(session):
    conhecimento.substituir(session, conhecimento.PUBLICADO, [
        No("Serviços", "Atendemos com hora marcada.", [
            No("Limpeza de pele", "R$ 120, dura 1h."),
            No("Massagem", "R$ 90."),
        ]),
        No("Endereço", "Rua A, 1."),
    ])
    conhecimento.substituir(session, conhecimento.RASCUNHO, [No("Serviços", "rascunho secreto")])


def test_consultar_abre_galho(session, fake_cal):
    _publicar_servicos(session)
    r = _run(_ctx(session, fake_cal), "consultar_informacoes", {"caminho": "Serviços"})
    assert r == {
        "caminho": "Serviços",
        "conteudo": "Atendemos com hora marcada.",
        "subtopicos": ["Serviços > Limpeza de pele", "Serviços > Massagem"],
    }
    r = _run(
        _ctx(session, fake_cal), "consultar_informacoes", {"caminho": "Serviços > Massagem"}
    )
    assert r["conteudo"] == "R$ 90." and r["subtopicos"] == []


def test_consultar_ignora_acento_e_caixa(session, fake_cal):
    _publicar_servicos(session)
    r = _run(
        _ctx(session, fake_cal), "consultar_informacoes", {"caminho": "servicos > LIMPEZA de pele"}
    )
    assert r["conteudo"] == "R$ 120, dura 1h."
    assert r["caminho"] == "Serviços > Limpeza de pele"


def test_consultar_caminho_inexistente(session, fake_cal):
    _publicar_servicos(session)
    r = _run(_ctx(session, fake_cal), "consultar_informacoes", {"caminho": "Serviços > Limpeza"})
    assert r["erro"] == "Assunto não encontrado"
    assert "Serviços > Limpeza de pele" in r["caminhos_proximos"]
    assert len(r["caminhos_proximos"]) <= 5
    r = _run(_ctx(session, fake_cal), "consultar_informacoes", {"caminho": "xyzzy"})
    assert r["erro"] == "Assunto não encontrado" and r["caminhos_proximos"] == []


def test_consultar_le_so_o_publicado(session, fake_cal):
    _publicar_servicos(session)
    r = _run(_ctx(session, fake_cal), "consultar_informacoes", {"caminho": "Serviços"})
    assert "secreto" not in json.dumps(r)


def test_consultar_sem_caminho_devolve_erro(session, fake_cal):
    r = _run(_ctx(session, fake_cal), "consultar_informacoes", {})
    assert "erro" in r


def test_consultar_hoje_depois_de_fechar_diz_dia_encerrado(session, fake_cal):
    tarde = datetime(2026, 12, 9, 22, 0, tzinfo=FUSO)  # quarta, depois das 21h
    r = _run(_ctx(session, fake_cal, tarde), "consultar_horarios", {**DUR, "data": "2026-12-09"})
    assert r == {
        "data": "2026-12-09", "servico": "Limpeza de pele", "duracao_min": 60, "livres": [],
        "motivo": "dia encerrado",
    }


def test_consultar_hoje_com_vagas_restantes_nao_e_encerrado(session, fake_cal):
    for h in (19, 20):
        _run(_ctx(session, fake_cal), "agendar", {**DUR, "data_hora": f"2026-12-09T{h}:00"})
    meio = datetime(2026, 12, 9, 18, 30, tzinfo=FUSO)
    r = _run(_ctx(session, fake_cal, meio), "consultar_horarios", {**DUR, "data": "2026-12-09"})
    assert r["motivo"] == "sem vagas"


def test_motivo_nao_consulta_o_provedor_de_novo(session, fake_cal, monkeypatch):
    chamadas = []
    original = fake_cal.livre
    monkeypatch.setattr(fake_cal, "livre", lambda i, f: chamadas.append(1) or original(i, f))
    _run(_ctx(session, fake_cal), "consultar_horarios", {**DUR, "data": "2026-12-13"})  # fechado
    assert chamadas == []
    for h in (18, 19, 20):  # ocupado só no provedor: cada horário é consultado nele
        inicio = datetime(2026, 12, 10, h, tzinfo=FUSO)
        fake_cal.criar_evento("x", inicio, inicio.replace(hour=h + 1), "")
    r = _run(_ctx(session, fake_cal), "consultar_horarios", {**DUR, "data": "2026-12-10"})
    assert r["motivo"] == "sem vagas"
    assert len(chamadas) == 3  # uma só varredura, sem repetir para achar o motivo


def test_agendar_duas_vezes_mesmo_cliente_e_idempotente(session, fake_cal):
    ctx = _ctx(session, fake_cal)
    args = {**DUR, "data_hora": "2026-12-10T19:00", "nome": "Ana"}
    primeiro = _run(ctx, "agendar", args)
    segundo = _run(ctx, "agendar", {**args, "nome": "Ana Souza"})
    assert primeiro == {
        "ok": True, "inicio": "10/12/2026 às 19:00", "fim": "20:00",
        "servico": "Limpeza de pele", "duracao_min": 60,
    }
    assert segundo == {
        "ok": True, "ja_agendado": True, "inicio": "10/12/2026 às 19:00", "fim": "20:00",
        "servico": "Limpeza de pele", "duracao_min": 60,
    }
    assert len(fake_cal.eventos) == 1
    assert len(session.scalars(select(Agendamento)).all()) == 1


def test_outro_cliente_no_mesmo_horario_continua_em_conflito(session, fake_cal):
    _run(_ctx(session, fake_cal), "agendar", {**DUR, "data_hora": "2026-12-10T19:00"})
    outro = Contexto(session, fake_cal, "5511888880000", "Beto", AGORA)
    r = _run(outro, "agendar", {**DUR, "data_hora": "2026-12-10T19:00"})
    assert r == {"erro": "Horário indisponível"}


def test_mesmo_cliente_em_inicio_diferente_que_sobrepoe_e_conflito(session, fake_cal):
    ctx = _ctx(session, fake_cal)
    _run(ctx, "agendar", {"data_hora": "2026-12-10T18:00", "servico": "Combo longo"})
    r = _run(ctx, "agendar", {**DUR, "data_hora": "2026-12-10T19:00"})
    assert r == {"erro": "Horário indisponível"}  # regra: só o mesmo início é idempotente


def test_mesmo_inicio_com_duracao_diferente_e_conflito_e_nao_altera_a_reserva(session, fake_cal):
    ctx = _ctx(session, fake_cal)
    _run(ctx, "agendar", {**DUR, "data_hora": "2026-12-10T19:00"})
    r = _run(ctx, "agendar", {"data_hora": "2026-12-10T19:00", "servico": "Combo longo"})
    assert "erro" in r and "outra duração" in r["erro"] and "ja_agendado" not in r
    ag = session.scalars(select(Agendamento)).one()
    assert (ag.fim - ag.inicio).total_seconds() == 3600 and ag.servico == "Limpeza de pele"
    assert len(fake_cal.eventos) == 1


def test_ja_agendado_devolve_a_reserva_existente(session, fake_cal):
    ctx = _ctx(session, fake_cal)
    _run(ctx, "agendar", {"data_hora": "2026-12-10T19:00", "servico": "Combo longo"})
    r = _run(ctx, "agendar", {"data_hora": "2026-12-10T19:00", "servico": "Combo longo"})
    assert r["ja_agendado"] is True and r["fim"] == "21:00" and r["servico"] == "Combo longo"
    assert ctx.agendado is not None


def test_agendamento_guarda_o_servico(session, fake_cal):
    _run(_ctx(session, fake_cal), "agendar", {**DUR, "data_hora": "2026-12-10T19:00"})
    assert session.scalars(select(Agendamento)).one().servico == "Limpeza de pele"
