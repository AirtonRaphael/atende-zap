from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.services import fatos
from app.services.fundamentacao import (
    campos_nao_respeitados,
    frases_modelo,
    numeros_sem_fundamento,
)

FUSO = ZoneInfo("America/Sao_Paulo")
AGORA = datetime(2026, 12, 9, 12, 0, tzinfo=FUSO)
FONTE = (
    "Sobre o negócio: Nily Estética, R. Dr. Paulo Pinto, 2234 - Vila Independencia, "
    "Piracicaba - SP, 13418-050. Limpeza de pele: R$ 120,00, 60 min. Horário: das 9h às 18h."
)


def _sem(resposta, fontes=(FONTE,)):
    return numeros_sem_fundamento(resposta, list(fontes), AGORA)


def test_endereco_inventado_e_pego():
    assert _sem("Fica na Rua das Flores, 123 - Sala 42, Centro.") == ["123", "42"]


def test_endereco_real_passa():
    assert _sem("Ficamos na R. Dr. Paulo Pinto, 2234, CEP 13418-050.") == []


def test_preco_inventado_e_reprovado_e_o_da_fonte_passa():
    assert _sem("A limpeza sai por R$ 25.") == ["25"]
    assert _sem("A limpeza sai por R$ 150.") == ["150"]
    assert _sem("A limpeza sai por R$ 120,00.") == []
    assert _sem("A limpeza sai por R$ 120.") == []  # "R$ 120,00" equivale a 120
    assert _sem("Sai por R$ 120,70.") == ["120,70"]


def test_preco_de_um_digito_com_cifrao_e_conferido():
    assert _sem("Custa R$ 5.") == ["5"]
    assert _sem("São 3 opções.") == []  # dígito solto, sem unidade, não é conferido


def test_hora_com_dois_pontos_equivale_a_hora_com_h():
    assert _sem("Abrimos às 9:00.") == []
    assert _sem("Abrimos às 18:00.") == []
    assert _sem("Abrimos às 7h.") == ["7"]
    assert _sem("Abrimos às 9:30.") == ["9:30"]
    assert _sem("Tenho 18:00 ou 19:30.", [FONTE, '{"livres": ["18:00", "19:30"]}']) == []


def test_milhar_e_decimal_equivalem():
    assert _sem("Fica R$ 1.200,50.", ["Valor 1200,50"]) == []
    assert _sem("Fica R$ 1200,50.", ["Valor R$ 1.200,50"]) == []
    assert _sem("Fica R$ 1.200.", ["Valor 1200"]) == []
    assert _sem("Fica R$ 1.300.", ["Valor 1200"]) == ["1.300"]


def test_milhar_usa_so_a_leitura_junta():
    assert _sem("Sai R$ 1.000.", ["Valor 1"]) == ["1.000"]
    assert _sem("Sai R$ 200.", ["Valor R$ 1.200"]) == ["200"]
    assert _sem("Sai R$ 1.200,50.", ["Valor 1200,50"]) == []
    assert _sem("Sai R$ 1.200.", ["Valor 1", "200"]) == ["1.200"]
    assert _sem("Sai R$ 1.200.", ["Valor R$ 1.200"]) == []


def test_zero_nao_passa_de_graca():
    assert _sem("Sai R$ 0.") == ["0"]
    assert _sem("Sai R$ 0,00.") == ["0,00"]
    assert _sem("Sai R$ 0,00.", ["gratuito: 0"]) == []


def test_grupos_so_de_zeros_sao_ignorados_e_zeros_a_esquerda_equivalem():
    assert _sem("Sai R$ 120,00.", ["120"]) == []
    assert _sem("CEP 13418-050", ["13418-50"]) == []


def test_data_calculada_na_janela_passa():
    assert _sem("Amanhã, 10/12/2026, às 9h.") == []
    assert _sem("Pode ser 08/12?") == []  # ontem ainda vale
    assert _sem("Pode ser dia 15?") == []
    assert _sem("Que tal 2026-12-10?") == []
    assert _sem("Janeiro, 05/02/2027?") == []  # dentro de 60 dias


def test_data_fora_da_janela_nao_vira_pretexto():
    assert _sem("Dia 07/12?") == ["07", "12"]  # anteontem
    assert _sem("Em 2031 abrimos filial.") == ["2031"]
    assert _sem("Dia 20/03/2027.") == ["20", "03", "2027"]
    assert _sem("São 31/02?") == ["31", "02"]  # data impossível


def test_numeros_de_um_dia_ou_mes_nao_passam_soltos():
    # a permissão genérica para 1-31 e 1-12 deixou de existir
    assert _sem("Ligue 4455-1234.") == ["4455", "1234"]
    assert _sem("A sala 27 fica no 3º andar.") == ["27"]


def test_horarios_do_resultado_da_ferramenta_passam():
    tool = '{"data": "2026-12-10", "livres": ["18:00", "19:30"]}'
    assert _sem("Tenho 18:00 ou 19:30.", [FONTE, tool]) == []
    assert _sem("Tenho 17:45.", [FONTE, tool]) == ["17:45"]


def test_mensagem_do_cliente_fundamenta():
    assert _sem("Anotei o 4455.", [FONTE, "meu pedido é 4455"]) == []


def test_resposta_sem_numeros_nao_e_barrada():
    assert _sem("Olá! Como posso ajudar?") == []


def test_corrida_enorme_de_digitos_nao_quebra():
    assert _sem("9" * 5000) == ["9" * 5000]
    assert _sem("9" * 5000, ["9" * 5000]) == []
    assert _sem("0" * 5000) == ["0" * 5000]  # zero só vale se a fonte o tem


# --- verificação de campos ------------------------------------------------------


CAMPOS = {c.chave: "" for c in fatos.CAMPOS} | {
    "endereco": "Rua das Acácias, 120, sala 3, Centro.",
    "telefone": "(11) 4000-1234",
    "pagamento": "Pix, dinheiro e cartão em até 3x.",
    "cancelamento": "Avisar com 24 horas de antecedência. " + "Sem aviso, cobramos 50% do serviço. "
    * 3,
}


def test_valor_exato_na_resposta_respeita():
    r = "Fica na Rua das Acácias, 120, sala 3, Centro. Venha!"
    assert campos_nao_respeitados(r, CAMPOS, ["endereco"]) == []


def test_pontuacao_e_acento_nao_importam_mas_o_numero_sim():
    assert campos_nao_respeitados("rua das acacias 120 sala 3 centro", CAMPOS, ["endereco"]) == []
    r = "Ficamos na Rua das Acácias, 12, sala 3, Centro."
    assert campos_nao_respeitados(r, CAMPOS, ["endereco"]) == ["endereco"]
    r = "Fica na Rua das Acácias, 120, sala 30"
    assert campos_nao_respeitados(r, CAMPOS, ["endereco"]) == ["endereco"]


def test_campo_nao_cadastrado_e_campo_desconhecido_sao_ignorados():
    assert campos_nao_respeitados("qualquer coisa", CAMPOS, ["site", "inexistente"]) == []


def test_texto_longo_exige_numeros_e_o_trecho_principal():
    ok = "Avisar com 24 horas de antecedência. Sem aviso, cobramos 50% do serviço."
    assert campos_nao_respeitados(ok, CAMPOS, ["cancelamento"]) == []
    sem_numero = "Avisar com 24 horas de antecedência. Sem aviso cobramos uma taxa."
    assert campos_nao_respeitados(sem_numero, CAMPOS, ["cancelamento"]) == ["cancelamento"]
    sem_trecho = "Precisa avisar antes, 24 e 50 são os números."
    assert campos_nao_respeitados(sem_trecho, CAMPOS, ["cancelamento"]) == ["cancelamento"]


def test_frases_modelo_por_campo_em_portugues():
    assert frases_modelo(CAMPOS, ["endereco", "telefone", "pagamento"]) == (
        "Nosso endereço é Rua das Acácias, 120, sala 3, Centro. "
        "Nosso telefone é (11) 4000-1234. "
        "Aceitamos Pix, dinheiro e cartão em até 3x."
    )


def test_frases_modelo_cobrem_todos_os_campos():
    from app.services.fundamentacao import _FRASES

    assert set(_FRASES) == {c.chave for c in fatos.CAMPOS}


@pytest.mark.parametrize("chave", [c.chave for c in fatos.CAMPOS])
def test_todo_campo_tem_frase_modelo_que_contem_o_valor(chave):
    valores = dict.fromkeys((c.chave for c in fatos.CAMPOS), "valor 9")
    frase = frases_modelo(valores, [chave])
    assert "valor 9" in frase
    assert campos_nao_respeitados(frase, valores, [chave]) == []


def test_frase_modelo_nao_repete_a_palavra_de_abertura():
    valores = dict.fromkeys((c.chave for c in fatos.CAMPOS), "")
    valores["pagamento"] = "Aceitamos Pix e cartão."
    valores["estacionamento"] = "Estacionamento próprio gratuito"
    assert frases_modelo(valores, ["pagamento", "estacionamento"]) == (
        "Aceitamos Pix e cartão. Estacionamento próprio gratuito."
    )


def test_frase_modelo_nao_poe_ponto_depois_de_link_ou_pontuacao():
    valores = dict.fromkeys((c.chave for c in fatos.CAMPOS), "")
    valores["mapa"] = "https://maps.exemplo.com/abc"
    valores["site"] = "https://exemplo.com.br"
    valores["atraso"] = "até 10 minutos!"
    assert frases_modelo(valores, ["mapa", "site", "atraso"]) == (
        "Link do mapa: https://maps.exemplo.com/abc Nosso site é https://exemplo.com.br "
        "Sobre atraso: até 10 minutos!"
    )


def test_frase_modelo_respeita_o_limite_em_fim_de_frase():
    valores = dict.fromkeys((c.chave for c in fatos.CAMPOS), "")
    valores["endereco"] = "Rua A, 1"
    valores["pagamento"] = "x" * 100
    frase = frases_modelo(valores, ["endereco", "pagamento"], limite=60)
    assert frase == "Nosso endereço é Rua A, 1."
