from functools import lru_cache

from app.llm import LLM, criar_llm


@lru_cache
def get_llm() -> LLM:
    return criar_llm()
