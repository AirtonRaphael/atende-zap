import pytest

from app.core.config import settings
from app.services import horario
from tests.unit.horarios import gravar

AUTH = ("admin", "segredo-teste")
INFO = "/painel/configuracoes/informacoes"
URL = INFO + "/horario"


@pytest.fixture(autouse=True)
def preparo(monkeypatch):
    monkeypatch.setattr(settings, "painel_usuario", AUTH[0])
    monkeypatch.setattr(settings, "painel_senha", AUTH[1])


def _form(**extra):
    dados = {"duracao": "60"}
    for d in range(6):
        dados.update({f"aberto_{d}": "1", f"abre_{d}": "09:00", f"fecha_{d}": "18:00"})
    dados.update({"abre_6": "", "fecha_6": ""})
    dados.update(extra)
    return {k: v for k, v in dados.items() if v is not None}


def test_aba_mostra_os_sete_dias_com_valores_atuais(client, session):
    gravar(session, abre="08:00", fecha="17:30", duracao=45)
    html = client.get(INFO, auth=AUTH).text
    assert "Horário de funcionamento" in html
    for d in range(7):
        assert f'name="aberto_{d}"' in html
        assert f'name="abre_{d}"' in html and f'name="fecha_{d}"' in html
    for nome in ("Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"):
        assert nome in html
    assert 'type="time"' in html
    assert 'value="08:00"' in html and 'value="17:30"' in html
    assert 'name="duracao"' in html and 'value="45"' in html
    assert "Duração do atendimento (min)" in html
    assert "<b>Onde:</b>" in html
    assert html.count(" checked") == 6  # domingo fechado


def test_salvar_grava_e_vale_na_hora(client, session):
    r = client.post(
        URL, data=_form(abre_5="09:00", fecha_5="13:00", duracao="30"), auth=AUTH,
        follow_redirects=False,
    )
    assert r.status_code == 303
    assert r.headers["location"] == INFO + "?msg=horario_salvo"
    session.expire_all()
    h = horario.obter(session)
    assert h.duracao_min == 30
    assert h.dias[5][1].strftime("%H:%M") == "13:00" and h.dias[6] is None
    html = client.get(r.headers["location"], auth=AUTH).text
    assert "Horário de funcionamento salvo." in html


def test_mensagem_de_query_arbitraria_nao_vira_html(client):
    html = client.get(INFO + "?msg=<script>x</script>", auth=AUTH).text
    assert "<script>x" not in html


def test_rejeita_invalido_sem_gravar_e_devolve_o_digitado(client, session):
    gravar(session)
    r = client.post(URL, data=_form(abre_0="19:00", fecha_0="09:00"), auth=AUTH)
    assert r.status_code == 422
    assert "abrir" in r.text and 'class="aviso erro"' in r.text
    assert 'value="19:00"' in r.text  # devolve o que o dono digitou
    session.expire_all()
    assert horario.obter(session).dias[0][0].strftime("%H:%M") == "09:00"


def test_rejeita_nenhum_dia_aberto(client, session):
    dados = {"duracao": "60"}
    r = client.post(URL, data=dados, auth=AUTH)
    assert r.status_code == 422 and "ao menos um dia" in r.text


@pytest.mark.parametrize("duracao", ["10", "999", "abc", ""])
def test_rejeita_duracao_invalida(client, duracao):
    r = client.post(URL, data=_form(duracao=duracao), auth=AUTH)
    assert r.status_code == 422 and "Duração" in r.text


def test_exige_login(client):
    assert client.post(URL, data=_form()).status_code == 401


def test_exige_csrf(client, session):
    gravar(session)
    r = client.post(
        URL, data=_form(duracao="30"), auth=AUTH, headers={"Origin": "https://evil.example"}
    )
    assert r.status_code == 403
    session.expire_all()
    assert horario.obter(session).duracao_min == 60
