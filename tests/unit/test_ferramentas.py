import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.integrations.calendario import FakeCalendar
from app.llm import ChamadaFerramenta
from app.models import Agendamento, Cliente
from app.services import servicos
from app.services.ferramentas import FERRAMENTAS, Contexto, executar
from tests.unit.horarios import gravar

DUR = {"servico": "Limpeza de pele"}
FUSO = ZoneInfo("America/Sao_Paulo")
AGORA = datetime(2026, 12, 9, 12, 0, tzinfo=FUSO)  # quarta
TEL = "5511999990000"


@pytest.fixture(autouse=True)
def horario(session, tenant, monkeypatch):
    monkeypatch.setattr(settings, "agenda_fuso", "America/Sao_Paulo")
    monkeypatch.setattr(settings, "agenda_passo_min", 60)
    gravar(session, tenant.id, abre="18:00", fecha="21:00")
    servicos.salvar_lista(session, tenant.id, [
        {"nome": "Limpeza de pele", "preco": "120", "duracao_min": "60"},
        {"nome": "Combo longo", "preco": "", "duracao_min": "120"},
        {"nome": "Retoque", "preco": "30", "duracao_min": "15"},
        {"nome": "Antigo", "preco": "30", "duracao_min": "60", "ativo": False},
    ])


def _ctx(session, tenant_id, cal, agora=AGORA):
    return Contexto(session, tenant_id, cal, TEL, "Ana", agora)


def _run(ctx, nome, args):
    return json.loads(executar(ctx, ChamadaFerramenta("c", nome, args)))


def test_schemas():
    nomes = [f["function"]["name"] for f in FERRAMENTAS]
    assert nomes == ["consultar_horarios", "agendar", "transferir_para_humano"]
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


def test_consultar_horarios(session, tenant, fake_cal):
    r = _run(_ctx(session, tenant.id, fake_cal), "consultar_horarios", {**DUR, "data": "2026-12-10"})
    assert r == {
        "data": "2026-12-10", "servico": "Limpeza de pele", "duracao_min": 60,
        "livres": ["18:00", "19:00", "20:00"],
    }


def test_consultar_domingo_fechado_explica_o_motivo(session, tenant, fake_cal):
    r = _run(_ctx(session, tenant.id, fake_cal), "consultar_horarios", {**DUR, "data": "2026-12-13"})
    assert r == {
        "data": "2026-12-13", "servico": "Limpeza de pele", "duracao_min": 60,
        "livres": [],
        "motivo": "dia fechado",
        "dias_abertos": ["segunda", "terça", "quarta", "quinta", "sexta", "sábado"],
    }


def test_consultar_dia_passado_e_fora_do_prazo(session, tenant, fake_cal):
    r = _run(_ctx(session, tenant.id, fake_cal), "consultar_horarios", {**DUR, "data": "2026-12-08"})
    assert r["livres"] == [] and r["motivo"] == "dia passado" and "dias_abertos" not in r
    r = _run(_ctx(session, tenant.id, fake_cal), "consultar_horarios", {**DUR, "data": "2027-06-01"})
    assert r["motivo"] == "fora do prazo"


def test_consultar_dia_lotado(session, tenant, fake_cal):
    for h in (18, 19, 20):
        _run(_ctx(session, tenant.id, fake_cal), "agendar", {**DUR, "data_hora": f"2026-12-10T{h}:00"})
    r = _run(_ctx(session, tenant.id, fake_cal), "consultar_horarios", {**DUR, "data": "2026-12-10"})
    assert r == {
        "data": "2026-12-10", "servico": "Limpeza de pele", "duracao_min": 60, "livres": [],
        "motivo": "sem vagas",
    }


def test_servico_obrigatorio_e_do_catalogo(session, tenant, fake_cal):
    for ruim in (None, "", "  ", 60, True, "Inexistente", "Antigo"):
        extra = {} if ruim is None else {"servico": ruim}
        r = _run(_ctx(session, tenant.id, fake_cal), "consultar_horarios", {"data": "2026-12-10"} | extra)
        assert "erro" in r, ruim
        r = _run(_ctx(session, tenant.id, fake_cal), "agendar", {"data_hora": "2026-12-10T19:00"} | extra)
        assert "erro" in r, ruim
    assert fake_cal.eventos == []


def test_servico_nao_encontrado_lista_os_nomes_sem_quebrar(session, tenant, fake_cal):
    esperado = {
        "erro": "Serviço não encontrado",
        "servicos": ["Limpeza de pele", "Combo longo", "Retoque"],
    }
    r = _run(_ctx(session, tenant.id, fake_cal), "consultar_horarios",
             {"data": "2026-12-10", "servico": "Manicure"})
    assert r == esperado
    r = _run(_ctx(session, tenant.id, fake_cal), "agendar",
             {"data_hora": "2026-12-10T19:00", "servico": "Manicure"})
    assert r == esperado
    assert fake_cal.eventos == []


def test_servico_parcial_ecoa_o_nome_e_a_duracao_do_catalogo(session, tenant, fake_cal):
    r = _run(_ctx(session, tenant.id, fake_cal), "consultar_horarios",
             {"data": "2026-12-10", "servico": "Combo"})
    assert (r["servico"], r["duracao_min"]) == ("Combo longo", 120)
    r = _run(_ctx(session, tenant.id, fake_cal), "agendar",
             {"data_hora": "2026-12-10T18:00", "servico": "combo"})
    assert r["pedido_difere"] is True and r["servico"] == "Combo longo"


def test_pedido_maior_que_o_nome_do_catalogo_ecoa_o_servico_resolvido(session, tenant, fake_cal):
    servicos.salvar_lista(session, tenant.id, [{"nome": "Depilação", "duracao_min": "30"}])
    r = _run(_ctx(session, tenant.id, fake_cal), "consultar_horarios",
             {"data": "2026-12-10", "servico": "Depilação completa"})
    assert (r["servico"], r["duracao_min"]) == ("Depilação", 30)  # o bot vê o nome real
    r = _run(_ctx(session, tenant.id, fake_cal), "agendar",
             {"data_hora": "2026-12-10T18:00", "servico": "Depilação completa"})
    assert (r["pedido_difere"], r["servico"], r["duracao_min"]) == (True, "Depilação", 30)


def test_servico_inexistente_continua_erro_com_lista(session, tenant, fake_cal):
    servicos.salvar_lista(session, tenant.id, [{"nome": "Depilação", "duracao_min": "30"}])
    r = _run(_ctx(session, tenant.id, fake_cal), "agendar",
             {"data_hora": "2026-12-10T18:00", "servico": "Massagem"})
    assert r == {"erro": "Serviço não encontrado", "servicos": ["Depilação"]}
    assert fake_cal.eventos == []


def test_servico_ambiguo_e_nao_encontrado(session, tenant, fake_cal):
    servicos.salvar_lista(session, tenant.id, [
        {"nome": "Massagem relaxante", "duracao_min": "60"},
        {"nome": "Massagem modeladora", "duracao_min": "45"},
    ])
    r = _run(_ctx(session, tenant.id, fake_cal), "agendar",
             {"data_hora": "2026-12-10T18:00", "servico": "massagem"})
    assert r["erro"] == "Serviço não encontrado"
    assert set(r["servicos"]) == {"Massagem relaxante", "Massagem modeladora"}


def test_evento_leva_o_nome_do_servico(session, tenant, fake_cal):
    _run(_ctx(session, tenant.id, fake_cal), "agendar", {**DUR, "data_hora": "2026-12-10T19:00"})
    ev = fake_cal.eventos[0]
    assert ev.titulo == "Reserva: Ana - Limpeza de pele"
    assert "Serviço: Limpeza de pele" in ev.descricao


def test_servico_parecido_traz_sugestoes(session, tenant, fake_cal):
    r = _run(_ctx(session, tenant.id, fake_cal), "consultar_horarios",
             {"data": "2026-12-10", "servico": "Limpesa"})
    assert r["erro"] == "Serviço não encontrado" and "Limpeza de pele" in r["servicos"]


def test_servico_aceita_acento_e_caixa(session, tenant, fake_cal):
    r = _run(_ctx(session, tenant.id, fake_cal), "consultar_horarios",
             {"data": "2026-12-10", "servico": "LIMPEZA DE PELE"})
    assert r["livres"] == ["18:00", "19:00", "20:00"]


def test_duracao_longa_so_oferece_inicios_que_cabem(session, tenant, fake_cal):
    r = _run(_ctx(session, tenant.id, fake_cal), "consultar_horarios",
             {"data": "2026-12-10", "servico": "Combo longo"})
    assert r["livres"] == ["18:00", "19:00"]
    r = _run(_ctx(session, tenant.id, fake_cal), "consultar_horarios",
             {"data": "2026-12-10", "servico": "Retoque"})
    assert r["livres"] == ["18:00", "19:00", "20:00"]  # grade de 60 neste teste


def test_agendar_usa_a_duracao_do_catalogo(session, tenant, fake_cal):
    r = _run(_ctx(session, tenant.id, fake_cal), "agendar",
             {"data_hora": "2026-12-10T18:00", "servico": "Combo longo"})
    assert r["ok"] is True
    ag = session.scalars(select(Agendamento)).one()
    assert (ag.fim - ag.inicio).total_seconds() == 120 * 60


def test_duracao_min_enviada_pelo_modelo_e_ignorada(session, tenant, fake_cal):
    r = _run(_ctx(session, tenant.id, fake_cal), "agendar",
             {"data_hora": "2026-12-10T18:00", "servico": "Combo longo", "duracao_min": 15})
    assert r["ok"] is True
    ag = session.scalars(select(Agendamento)).one()
    assert (ag.fim - ag.inicio).total_seconds() == 120 * 60


def test_agendar_cria_evento_e_confirma(session, tenant, fake_cal):
    ctx = _ctx(session, tenant.id, fake_cal)
    r = _run(ctx, "agendar", {**DUR, "data_hora": "2026-12-10T19:00", "nome": "Ana"})
    assert r == {
        "ok": True, "inicio": "10/12/2026 às 19:00", "fim": "20:00",
        "servico": "Limpeza de pele", "duracao_min": 60,
    }
    assert len(fake_cal.eventos) == 1
    assert ctx.agendado == datetime(2026, 12, 10, 19, 0, tzinfo=FUSO)


def test_agendar_fora_do_horario_devolve_erro(session, tenant, fake_cal):
    ctx = _ctx(session, tenant.id, fake_cal)
    r = _run(ctx, "agendar", {**DUR, "data_hora": "2026-12-13T19:00"})  # domingo
    assert r == {"erro": "Fora do horário de atendimento"}
    assert ctx.agendado is None and fake_cal.eventos == []


def test_agendar_usa_telefone_da_conversa(session, tenant, fake_cal):
    args = {**DUR, "data_hora": "2026-12-10T19:00", "telefone": "5599000000000"}
    assert _run(_ctx(session, tenant.id, fake_cal), "agendar", args)["ok"] is True
    ag = session.scalars(select(Agendamento)).one()
    assert session.get(Cliente, ag.cliente_id).telefone == TEL


def test_agendar_horario_ocupado(session, tenant, fake_cal):
    _run(_ctx(session, tenant.id, fake_cal), "agendar", {**DUR, "data_hora": "2026-12-10T19:00"})
    outro = Contexto(session, tenant.id, fake_cal, "5511777770000", "Caio", AGORA)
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
def test_ferramenta_com_argumento_invalido_devolve_erro(session, tenant, fake_cal, nome, args):
    assert "erro" in _run(_ctx(session, tenant.id, fake_cal), nome, args)


def test_agenda_fora_do_ar(session, tenant):
    cal = FakeCalendar(falhar=True)
    r = _run(_ctx(session, tenant.id, cal), "consultar_horarios", {**DUR, "data": "2026-12-10"})
    assert r == {"erro": "Agenda indisponível agora"}
    r = _run(_ctx(session, tenant.id, cal), "agendar", {**DUR, "data_hora": "2026-12-10T19:00"})
    assert r == {"erro": "Agenda indisponível agora"}


def test_transferir_marca_contexto(session, tenant, fake_cal):
    ctx = _ctx(session, tenant.id, fake_cal)
    assert _run(ctx, "transferir_para_humano", {"motivo": "reclamação"}) == {"ok": True}
    assert ctx.transferir is True


def test_erro_inesperado_desfaz_so_o_que_nao_foi_gravado(session, tenant, fake_cal, monkeypatch):
    cliente = Cliente(tenant_id=tenant.id, telefone=TEL, nome="Ana")
    session.add(cliente)
    session.commit()  # como conversa.processar: a mensagem do cliente já foi gravada

    def quebra(s, *a, **k):
        s.add(Cliente(tenant_id=tenant.id, telefone=TEL))  # erro de banco: sessão pendente de rollback
        s.flush()

    monkeypatch.setattr("app.services.ferramentas.horarios_livres", quebra)
    r = _run(_ctx(session, tenant.id, fake_cal), "consultar_horarios", {**DUR, "data": "2026-12-10"})
    assert r == {"erro": "Não foi possível concluir a ação"}
    # a sessão continua utilizável e o que foi gravado antes sobrevive
    session.add(Cliente(tenant_id=tenant.id, telefone="5511888880000"))
    session.commit()
    assert session.scalars(select(Cliente).where(Cliente.telefone == TEL)).one().nome == "Ana"


def test_agendar_persiste_no_caminho_feliz(session, tenant, fake_cal):
    _run(_ctx(session, tenant.id, fake_cal), "agendar", {**DUR, "data_hora": "2026-12-10T20:00"})
    session.expire_all()
    assert len(session.scalars(select(Agendamento)).all()) == 1


def test_consultar_hoje_depois_de_fechar_diz_dia_encerrado(session, tenant, fake_cal):
    tarde = datetime(2026, 12, 9, 22, 0, tzinfo=FUSO)  # quarta, depois das 21h
    r = _run(_ctx(session, tenant.id, fake_cal, tarde), "consultar_horarios", {**DUR, "data": "2026-12-09"})
    assert r == {
        "data": "2026-12-09", "servico": "Limpeza de pele", "duracao_min": 60, "livres": [],
        "motivo": "dia encerrado",
    }


def test_consultar_hoje_com_vagas_restantes_nao_e_encerrado(session, tenant, fake_cal):
    for h in (19, 20):
        _run(_ctx(session, tenant.id, fake_cal), "agendar", {**DUR, "data_hora": f"2026-12-09T{h}:00"})
    meio = datetime(2026, 12, 9, 18, 30, tzinfo=FUSO)
    r = _run(_ctx(session, tenant.id, fake_cal, meio), "consultar_horarios", {**DUR, "data": "2026-12-09"})
    assert r["motivo"] == "sem vagas"


def test_motivo_nao_consulta_o_provedor_de_novo(session, tenant, fake_cal, monkeypatch):
    chamadas = []
    original = fake_cal.livre
    monkeypatch.setattr(fake_cal, "livre", lambda i, f: chamadas.append(1) or original(i, f))
    _run(_ctx(session, tenant.id, fake_cal), "consultar_horarios", {**DUR, "data": "2026-12-13"})  # fechado
    assert chamadas == []
    for h in (18, 19, 20):  # ocupado só no provedor: cada horário é consultado nele
        inicio = datetime(2026, 12, 10, h, tzinfo=FUSO)
        fake_cal.criar_evento("x", inicio, inicio.replace(hour=h + 1), "")
    r = _run(_ctx(session, tenant.id, fake_cal), "consultar_horarios", {**DUR, "data": "2026-12-10"})
    assert r["motivo"] == "sem vagas"
    assert len(chamadas) == 3  # uma só varredura, sem repetir para achar o motivo


def test_agendar_duas_vezes_mesmo_cliente_e_idempotente(session, tenant, fake_cal):
    ctx = _ctx(session, tenant.id, fake_cal)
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


def test_outro_cliente_no_mesmo_horario_continua_em_conflito(session, tenant, fake_cal):
    _run(_ctx(session, tenant.id, fake_cal), "agendar", {**DUR, "data_hora": "2026-12-10T19:00"})
    outro = Contexto(session, tenant.id, fake_cal, "5511888880000", "Beto", AGORA)
    r = _run(outro, "agendar", {**DUR, "data_hora": "2026-12-10T19:00"})
    assert r == {"erro": "Horário indisponível"}


def test_mesmo_cliente_em_inicio_diferente_que_sobrepoe_e_conflito(session, tenant, fake_cal):
    ctx = _ctx(session, tenant.id, fake_cal)
    _run(ctx, "agendar", {"data_hora": "2026-12-10T18:00", "servico": "Combo longo"})
    r = _run(ctx, "agendar", {**DUR, "data_hora": "2026-12-10T19:00"})
    assert r == {"erro": "Horário indisponível"}  # regra: só o mesmo início é idempotente


def test_mesmo_inicio_com_duracao_diferente_e_conflito_e_nao_altera_a_reserva(session, tenant, fake_cal):
    ctx = _ctx(session, tenant.id, fake_cal)
    _run(ctx, "agendar", {**DUR, "data_hora": "2026-12-10T19:00"})
    r = _run(ctx, "agendar", {"data_hora": "2026-12-10T19:00", "servico": "Combo longo"})
    assert "erro" in r and "outra duração" in r["erro"] and "ja_agendado" not in r
    ag = session.scalars(select(Agendamento)).one()
    assert (ag.fim - ag.inicio).total_seconds() == 3600 and ag.servico == "Limpeza de pele"
    assert len(fake_cal.eventos) == 1


def test_ja_agendado_devolve_a_reserva_existente(session, tenant, fake_cal):
    ctx = _ctx(session, tenant.id, fake_cal)
    _run(ctx, "agendar", {"data_hora": "2026-12-10T19:00", "servico": "Combo longo"})
    r = _run(ctx, "agendar", {"data_hora": "2026-12-10T19:00", "servico": "Combo longo"})
    assert r["ja_agendado"] is True and r["fim"] == "21:00" and r["servico"] == "Combo longo"
    assert ctx.agendado is not None


def test_agendamento_guarda_o_servico(session, tenant, fake_cal):
    _run(_ctx(session, tenant.id, fake_cal), "agendar", {**DUR, "data_hora": "2026-12-10T19:00"})
    assert session.scalars(select(Agendamento)).one().servico == "Limpeza de pele"


# --- A1: agendar só com o nome exato do catálogo ---------------------------------


def test_agendar_com_nome_diferente_nao_reserva_e_pede_confirmacao(session, tenant, fake_cal):
    ctx = _ctx(session, tenant.id, fake_cal)
    r = _run(ctx, "agendar", {"data_hora": "2026-12-10T18:00", "servico": "combo"})
    assert r["pedido_difere"] is True
    assert (r["servico"], r["duracao_min"], r["preco"]) == ("Combo longo", 120, "sob consulta")
    assert "Confirme com o cliente" in r["instrucao"] and "Combo longo" in r["instrucao"]
    assert "ok" not in r
    assert fake_cal.eventos == [] and ctx.agendado is None
    session.expire_all()
    assert session.scalars(select(Agendamento)).all() == []


def test_agendar_com_nome_exato_do_catalogo_reserva_ignorando_caixa_e_acento(session, tenant, fake_cal):
    ctx = _ctx(session, tenant.id, fake_cal)
    r = _run(ctx, "agendar", {"data_hora": "2026-12-10T19:00", "servico": "  LIMPEZA  de   PELE "})
    assert r["ok"] is True and r["servico"] == "Limpeza de pele"
    assert ctx.agendado is not None and len(fake_cal.eventos) == 1


def test_pedido_difere_traz_o_preco_do_catalogo(session, tenant, fake_cal):
    args = {"data_hora": "2026-12-10T19:00", "servico": "limpeza"}
    r = _run(_ctx(session, tenant.id, fake_cal), "agendar", args)
    assert (r["pedido_difere"], r["servico"], r["preco"]) == (True, "Limpeza de pele", "R$ 120,00")


def test_consultar_horarios_continua_tolerante(session, tenant, fake_cal):
    args = {"data": "2026-12-10", "servico": "limpeza"}
    r = _run(_ctx(session, tenant.id, fake_cal), "consultar_horarios", args)
    assert r["servico"] == "Limpeza de pele" and "pedido_difere" not in r
