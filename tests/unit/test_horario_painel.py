import re

import pytest

from app.core.config import settings
from app.services import horario
from tests.unit.horarios import gravar

AUTH = ("admin", "segredo-teste")
DADOS = "/painel/configuracoes/dados"
URL = DADOS + "/horario"


@pytest.fixture(autouse=True)
def preparo(tenant):
    pass


def _form(**extra):
    dados = {}
    for d in range(6):
        dados.update({f"aberto_{d}": "1", f"abre_{d}": "09:00", f"fecha_{d}": "18:00"})
    dados.update({"abre_6": "", "fecha_6": ""})
    dados.update(extra)
    return {k: v for k, v in dados.items() if v is not None}


def test_aba_mostra_os_sete_dias_com_valores_atuais(client_autenticado, session, tenant):
    gravar(session, tenant.id, abre="08:00", fecha="17:30")
    html = client_autenticado.get(DADOS).text
    assert "Horário de funcionamento" in html
    for d in range(7):
        assert f'name="aberto_{d}"' in html
        assert f'name="abre_{d}"' in html and f'name="fecha_{d}"' in html
    for nome in ("Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"):
        assert nome in html
    assert 'type="time"' in html
    assert 'value="08:00"' in html and 'value="17:30"' in html
    assert 'name="duracao' not in html and "Duração do atendimento" not in html
    assert "Serviços" in html  # a duração de cada serviço vem do catálogo, na mesma aba
    assert "<b>Onde:</b>" in html
    assert len(re.findall(r'name="aberto_\d" value="1" checked', html)) == 6  # domingo fechado


def test_salvar_grava_e_vale_na_hora(client_autenticado, session, tenant):
    r = client_autenticado.post(
        URL, data=_form(abre_5="09:00", fecha_5="13:00"),
        follow_redirects=False,
    )
    assert r.status_code == 303
    assert r.headers["location"] == DADOS + "?msg=horario_salvo"
    session.expire_all()
    h = horario.obter(session, tenant.id)
    assert h.dias[5][1].strftime("%H:%M") == "13:00" and h.dias[6] is None
    html = client_autenticado.get(r.headers["location"]).text
    assert "Horário de funcionamento salvo." in html


def test_informacoes_nao_tem_mais_o_horario(client_autenticado):
    html = client_autenticado.get("/painel/configuracoes/informacoes").text
    assert 'name="aberto_0"' not in html and "Salvar horário" not in html


def test_mensagem_de_query_arbitraria_nao_vira_html(client_autenticado):
    html = client_autenticado.get(DADOS + "?msg=<script>x</script>").text
    assert "<script>x" not in html


def test_rejeita_invalido_sem_gravar_e_devolve_o_digitado(client_autenticado, session, tenant):
    gravar(session, tenant.id)
    r = client_autenticado.post(URL, data=_form(abre_0="19:00", fecha_0="09:00"))
    assert r.status_code == 422
    assert "abrir" in r.text and 'class="aviso erro"' in r.text
    assert 'value="19:00"' in r.text  # devolve o que o dono digitou
    session.expire_all()
    assert horario.obter(session, tenant.id).dias[0][0].strftime("%H:%M") == "09:00"


def test_rejeita_nenhum_dia_aberto(client_autenticado, session):
    r = client_autenticado.post(URL, data={"abre_0": "09:00", "fecha_0": "18:00"})
    assert r.status_code == 422 and "ao menos um dia" in r.text


def test_exige_login(client):
    r = client.post(URL, data=_form(), follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/login")


def test_exige_csrf(client_autenticado, session, tenant):
    gravar(session, tenant.id)
    r = client_autenticado.post(
        URL, data=_form(abre_0="10:00"), headers={"Origin": "https://evil.example"}
    )
    assert r.status_code == 403
    session.expire_all()
    assert horario.obter(session, tenant.id).dias[0][0].strftime("%H:%M") == "09:00"
