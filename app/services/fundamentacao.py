"""Guardas determinísticas sobre a resposta do bot (sem chamar o LLM).

1. Números: cada número da resposta precisa existir nas fontes (dados do formulário, serviços,
   horário, trechos verificados da base, resultados das ferramentas, mensagens do cliente e a
   data/hora atual) ou ser uma data real entre ontem e daqui a `JANELA_DIAS_FUTURO` dias.
   A comparação é por valor: "R$ 120,00" equivale a 120, "9:00" e "9h" a 9, "1.200" a 1200,
   e grupos só de zeros ("00") são ignorados. As respostas do próprio assistente NÃO são fonte.
2. Campos pedidos: o valor cadastrado do campo (endereço, telefone...) tem de aparecer na
   resposta; senão o código a troca por frases-modelo fixas.

Limites: só números e campos pedidos são conferidos. Um nome de rua inventado sem dígitos, um
serviço que não existe ou um preço por extenso não são pegos; um número que coincide com outro
número legítimo das fontes também passa. É uma rede de segurança, não uma garantia.
"""
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.core.config import settings
from app.services import conhecimento

JANELA_DIAS_PASSADO = 1
JANELA_DIAS_FUTURO = 60
TEXTO_LONGO = 120  # acima disso o campo é conferido por números + trecho principal

_UNIDADE = r"(?:horas?|hrs?|hs|h|minutos?|min|%|x|reais|real)(?![^\W\d_])"
_NUMERO = re.compile(rf"(R\$\s*)?(\d+(?:[.,:]\d+)*)(\s*{_UNIDADE})?", re.IGNORECASE)
_MILHAR = re.compile(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?")
_SEPARADORES = re.compile(r"[.,:]")
_DATA = re.compile(r"(?<!\d)(\d{1,2})/(\d{1,2})(?:/(\d{4}|\d{2}))?(?!\d)")
_DATA_ISO = re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)")
_DIA = re.compile(r"\b(dia\s+)(\d{1,2})(?!\d|/\d)", re.IGNORECASE)


def _valor(grupo: str, primeiro: bool = False) -> str | None:
    """Grupo de dígitos sem zeros à esquerda (sem `int`: imune a corridas longas). Grupo só de
    zeros após "," ou ":" ("00" de "9:00", "120,00") não conta; o primeiro grupo sempre conta
    (zero é "0")."""
    limpo = grupo.lstrip("0")
    return limpo or ("0" if primeiro else None)


def _candidatos(token: str) -> list[set[str]]:
    """Leituras de um número escrito. Com padrão de milhar ("1.200", "1.200,50") vale SÓ a
    leitura junta ({1200, 50}); senão, os grupos separados ("9:30" -> {9, 30})."""
    if _MILHAR.fullmatch(token):
        inteiro, _, decimal = token.partition(",")
        grupos = [inteiro.replace(".", ""), decimal]
    else:
        grupos = _SEPARADORES.split(token)
    valores = {v for i, g in enumerate(grupos) if (v := _valor(g, primeiro=i == 0))}
    return [valores]


def _conhecidos(fontes: list[str]) -> set[str]:
    achados: set[str] = set()
    for fonte in fontes:
        for m in _NUMERO.finditer(fonte):
            for leitura in _candidatos(m.group(2)):
                achados |= leitura
    return achados


def _janela(agora: datetime) -> list[date]:
    hoje = agora.astimezone(ZoneInfo(settings.agenda_fuso)).date()
    return [
        hoje + timedelta(days=d) for d in range(-JANELA_DIAS_PASSADO, JANELA_DIAS_FUTURO + 1)
    ]


def _data_na_janela(janela: list[date], dia: int, mes: int, ano: int | None) -> bool:
    anos = [ano] if ano is not None else sorted({d.year for d in janela})
    for a in anos:
        try:
            if date(a, mes, dia) in janela:
                return True
        except ValueError:
            continue
    return False


def _sem_datas_validas(texto: str, agora: datetime) -> str:
    """Troca por espaço as datas reais da janela, para não serem conferidas como números."""
    janela = _janela(agora)

    def numerica(m: re.Match) -> str:
        dia, mes, ano = int(m.group(1)), int(m.group(2)), m.group(3)
        if ano is not None:
            ano_inteiro = int(ano) + (2000 if len(ano) == 2 else 0)
            return " " if _data_na_janela(janela, dia, mes, ano_inteiro) else m.group(0)
        return " " if _data_na_janela(janela, dia, mes, None) else m.group(0)

    def iso(m: re.Match) -> str:
        ano, mes, dia = int(m.group(1)), int(m.group(2)), int(m.group(3))
        return " " if _data_na_janela(janela, dia, mes, ano) else m.group(0)

    def dia_do_mes(m: re.Match) -> str:
        valido = any(d.day == int(m.group(2)) for d in janela)
        return m.group(1) if valido else m.group(0)

    texto = _DATA_ISO.sub(iso, texto)
    texto = _DATA.sub(numerica, texto)
    return _DIA.sub(dia_do_mes, texto)


def numeros_sem_fundamento(resposta: str, fontes: list[str], agora: datetime) -> list[str]:
    """Números (como escritos) da resposta sem respaldo nas fontes; vazio = tudo fundamentado."""
    conhecidos = _conhecidos(fontes)
    sem: list[str] = []
    for m in _NUMERO.finditer(_sem_datas_validas(resposta, agora)):
        token = m.group(2)
        if len(token) == 1 and not m.group(1) and not m.group(3):
            continue  # dígito solto ("3 opções"); só confere com R$ ou unidade (h, min, %)
        if not any(leitura <= conhecidos for leitura in _candidatos(token)):
            sem.append(token)
    return sem


# --- campos do formulário pedidos pelo cliente ----------------------------------------

_FRASES = {
    "endereco": "Nosso endereço é {v}",
    "referencia": "Ponto de referência: {v}",
    "mapa": "Link do mapa: {v}",
    "telefone": "Nosso telefone é {v}",
    "instagram": "Nosso Instagram é {v}",
    "site": "Nosso site é {v}",
    "pagamento": "Aceitamos {v}",
    "cancelamento": "Sobre cancelamento e remarcação: {v}",
    "atraso": "Sobre atraso: {v}",
    "convenios": "Convênios: {v}",
    "estacionamento": "Estacionamento: {v}",
}
_NAO_ALFANUM = re.compile(r"[^a-z0-9]+")
_FIM_DE_FRASE = re.compile(r"(?<=[.!?])\s+|\n")


def _chave(texto: str) -> str:
    """Minúsculas, sem acento nem pontuação, espaços colapsados."""
    return " ".join(_NAO_ALFANUM.sub(" ", conhecimento.normalizar(texto)).split())


def _contem(resposta_chave: str, trecho: str) -> bool:
    return f" {_chave(trecho)} " in f" {resposta_chave} "


def _numeros_do_valor(valor: str) -> list[str]:
    return [v for g in re.findall(r"\d+", valor) if (v := _valor(g))]


def _respeita(resposta: str, valor: str) -> bool:
    chave = _chave(resposta)
    if len(valor) <= TEXTO_LONGO:
        return _contem(chave, valor)
    principal = _FIM_DE_FRASE.split(valor.strip())[0]
    no_texto = {v for g in re.findall(r"\d+", resposta) if (v := _valor(g))}
    return _contem(chave, principal) and all(n in no_texto for n in _numeros_do_valor(valor))


def campos_nao_respeitados(resposta: str, campos: dict[str, str], pedidos: list[str]) -> list[str]:
    """Campos pedidos, com valor cadastrado, cujo valor não aparece na resposta."""
    faltando = []
    for c in pedidos:
        valor = " ".join(campos.get(c, "").split())
        if valor and not _respeita(resposta, valor):
            faltando.append(c)
    return faltando


def _ponto(texto: str) -> str:
    """Ponto final, exceto depois de pontuação ou de link (o ponto viraria parte da URL)."""
    if texto.endswith((".", "!", "?", ":", ";")) or "://" in texto.split()[-1]:
        return texto
    return texto + "."


def _sem_repetir(modelo: str, valor: str) -> str:
    """Frase com a abertura do modelo, a não ser que o valor já comece pela mesma palavra."""
    abertura = modelo.split("{v}")[0].split()[0]
    if _chave(valor).startswith(_chave(abertura)):
        return valor
    return modelo.format(v=valor)


def frases_modelo(campos: dict[str, str], pedidos: list[str], limite: int = 1000) -> str:
    """Resposta fixa, só com os valores cadastrados dos campos pedidos. Nunca passa de `limite`
    caracteres (corta em fim de frase; a primeira sempre entra)."""
    partes: list[str] = []
    for c in pedidos:
        valor = " ".join(campos.get(c, "").split())
        if valor and c in _FRASES:
            partes.append(_ponto(_sem_repetir(_FRASES[c], valor)))
    saida = ""
    for parte in partes:
        candidata = f"{saida} {parte}".strip()
        if saida and len(candidata) > limite:
            break
        saida = candidata
    return saida
