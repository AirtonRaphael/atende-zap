"""Cliente mínimo da WhatsApp Cloud API (Meta)."""
import hashlib
import hmac
import logging

import httpx

log = logging.getLogger(__name__)

BASE = "https://graph.facebook.com"

_MENSAGENS = {
    190: "Token da Meta inválido ou vencido",
    131030: "Número fora da lista de destinatários do número de teste",
    130497: "A Meta bloqueia envio deste número para o país do cliente",
    100: "ID do número ou da conta inválido",
}


class WhatsAppError(Exception):
    def __init__(self, mensagem: str, codigo: int | None = None):
        super().__init__(mensagem)
        self.mensagem = mensagem
        self.codigo = codigo


def assinatura_valida(corpo: bytes, cabecalho: str | None, segredo: str) -> bool:
    if not segredo or not cabecalho:
        return False
    esperado = "sha256=" + hmac.new(segredo.encode(), corpo, hashlib.sha256).hexdigest()
    return hmac.compare_digest(esperado.encode(), cabecalho.encode())


class WhatsAppClient:
    def __init__(
        self,
        token: str,
        phone_number_id: str,
        versao: str = "v23.0",
        client: httpx.Client | None = None,
    ):
        self._token = token
        self._phone = phone_number_id
        self._versao = versao
        self._client = client  # None: abre e fecha um cliente a cada chamada

    def _requisitar(self, metodo: str, caminho: str, **kw) -> httpx.Response:
        args = (metodo, f"{BASE}/{self._versao}/{caminho}")
        kw["headers"] = {"Authorization": f"Bearer {self._token}"}
        if self._client is not None:
            return self._client.request(*args, **kw)
        with httpx.Client(timeout=15.0) as http:
            return http.request(*args, **kw)

    def _chamar(self, metodo: str, caminho: str, **kw) -> dict:
        try:
            r = self._requisitar(metodo, caminho, **kw)
        except httpx.HTTPError as e:
            log.warning("WhatsApp: falha de rede (%s)", type(e).__name__)
            raise WhatsAppError("Não foi possível falar com a Meta") from e
        try:
            dados = r.json()
        except ValueError:
            dados = {}
        if r.status_code >= 400:
            erro = dados.get("error") if isinstance(dados, dict) else None
            codigo = erro.get("code") if isinstance(erro, dict) else None
            log.warning("WhatsApp: erro da Meta (codigo=%s)", codigo)
            msg = _MENSAGENS.get(codigo) or (
                f"Erro da Meta ({codigo})" if codigo else f"Erro da Meta (HTTP {r.status_code})"
            )
            raise WhatsAppError(msg, codigo if isinstance(codigo, int) else None)
        return dados if isinstance(dados, dict) else {}

    def enviar_texto(self, telefone: str, texto: str) -> str:
        dados = self._chamar(
            "POST",
            f"{self._phone}/messages",
            json={
                "messaging_product": "whatsapp",
                "to": telefone,
                "type": "text",
                "text": {"body": texto},
            },
        )
        try:
            return dados["messages"][0]["id"]
        except (KeyError, IndexError, TypeError) as e:
            raise WhatsAppError("Resposta inesperada da Meta") from e

    def consultar_numero(self) -> dict:
        dados = self._chamar(
            "GET", self._phone, params={"fields": "display_phone_number,verified_name"}
        )
        numero = dados.get("display_phone_number")
        if not numero:
            # A Meta também aceita o ID da conta (WABA) nessa URL, mas sem campos de número.
            raise WhatsAppError(
                "Esse ID não é de um número de telefone. Confira se não colou o ID da conta "
                "(WABA) no campo do ID do número."
            )
        return {"numero": numero, "nome": dados.get("verified_name", "")}

    def inscrever_app(self, waba_id: str) -> None:
        self._chamar("POST", f"{waba_id}/subscribed_apps")
