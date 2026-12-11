"""Log com ID de requisição e formato opcional em JSON (uma linha por evento).

Regra de LGPD: nenhum log carrega texto do cliente nem da resposta; só ids, contagens e
valores fixos (como o motivo de transferência).
"""
import json
import logging
import re
from contextvars import ContextVar
from datetime import UTC, datetime

request_id: ContextVar[str] = ContextVar("request_id", default="-")

# aceita só ids curtos e inofensivos vindos de fora, para o header não injetar linhas no log
ID_VALIDO = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


class FiltroRequestId(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id.get()
        return True


class FormatoJson(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        dados = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "nivel": record.levelname,
            "logger": record.name,
            "request_id": getattr(record, "request_id", "-"),
            "mensagem": record.getMessage(),
        }
        if record.exc_info:
            dados["excecao"] = self.formatException(record.exc_info)
        return json.dumps(dados, ensure_ascii=False)


_MARCA = "_atende_handler"


def configurar_logging(formato: str = "texto") -> None:
    """Liga o log do app na raiz. Idempotente: chamar de novo só troca o formato."""
    raiz = logging.getLogger()
    handler = next((h for h in raiz.handlers if getattr(h, _MARCA, False)), None)
    if handler is None:
        handler = logging.StreamHandler()
        setattr(handler, _MARCA, True)
        handler.addFilter(FiltroRequestId())
        raiz.addHandler(handler)
    if formato == "json":
        handler.setFormatter(FormatoJson())
    else:
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s [%(request_id)s] %(name)s: %(message)s")
        )
    if raiz.level == logging.NOTSET or raiz.level > logging.INFO:
        raiz.setLevel(logging.INFO)
