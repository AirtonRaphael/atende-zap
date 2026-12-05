from functools import lru_cache

from app.integrations.calendario import CalendarClient, criar_calendario
from app.llm import LLM, criar_llm


@lru_cache
def get_llm() -> LLM:
    return criar_llm()


@lru_cache
def get_calendario() -> CalendarClient:
    return criar_calendario()
