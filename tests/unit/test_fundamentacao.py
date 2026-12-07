from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.services.fundamentacao import numeros_sem_fundamento

FUSO = ZoneInfo("America/Sao_Paulo")
AGORA = datetime(2026, 12, 9, 12, 0, tzinfo=FUSO)
ARVORE = (
    "Sobre o negócio: Nily Estética, R. Dr. Paulo Pinto, 2234 - Vila Independencia, "
    "Piracicaba - SP, 13418-050. Limpeza de pele: R$ 120, 60 min. Horário: das 9h às 18h."
)


def _sem(resposta, fontes=(ARVORE,)):
    return numeros_sem_fundamento(resposta, list(fontes), AGORA)


def test_endereco_inventado_e_pego():
    assert _sem("Fica na Rua das Flores, 123 - Sala 42, Centro.") == ["123", "42"]


def test_endereco_real_passa():
    assert _sem("Ficamos na R. Dr. Paulo Pinto, 2234, CEP 13418-050.") == []


@pytest.mark.parametrize("texto", ["A limpeza de pele sai por R$ 120.", "Das 9h às 18h."])
def test_dados_da_arvore_passam(texto):
    assert _sem(texto) == []


def test_preco_errado_e_pego():
    assert _sem("A limpeza de pele sai por R$ 150.") == ["150"]


def test_data_calculada_passa():
    assert _sem("Amanhã, 10/12/2026, às 9h.") == []
    assert _sem("Pode ser 08/12?") == []  # ontem ainda vale


def test_data_muito_distante_nao_vira_pretexto_para_ano_inventado():
    assert _sem("Em 2031 abrimos filial.") == ["2031"]


def test_horarios_do_resultado_da_ferramenta_passam():
    tool = '{"data": "2026-12-10", "livres": ["18:00", "19:30"]}'
    assert _sem("Tenho 18:00 ou 19:30.", [ARVORE, tool]) == []
    assert _sem("Tenho 17:45.", [ARVORE, tool]) == ["45"]  # 17 vale como dia do mês


def test_mensagem_do_cliente_fundamenta():
    assert _sem("Anotei o 4455.", [ARVORE, "meu pedido é 4455"]) == []


def test_resposta_sem_numeros_e_unico_digito_nao_sao_barrados():
    assert _sem("Olá! Como posso ajudar?") == []
    assert _sem("São 3 opções.") == []


def test_zeros_a_esquerda_valem_o_mesmo_inteiro():
    assert _sem("CEP 13418-050", ["13418-50"]) == []
