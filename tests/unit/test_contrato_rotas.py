"""Garante que extrair serviços do painel não mudou nenhuma URL nem método."""
from app.main import app

# Congelado nesta refatoração (fase de serviços do painel): qualquer mudança aqui precisa
# vir junto com uma mudança deliberada de rota, nunca como efeito colateral de um reparo.
ROTAS_ESPERADAS = {
    ("GET", "/health"),
    ("GET", "/painel"),
    ("GET", "/painel/conversas/{conversa_id}"),
    ("POST", "/painel/conversas/{conversa_id}/devolver-bot"),
    ("POST", "/painel/conversas/{conversa_id}/mensagens"),
    ("GET", "/painel/conversas/{conversa_id}/novas"),
    ("GET", "/painel/barra"),
    ("GET", "/painel/configuracoes"),
    ("GET", "/painel/configuracoes/{aba}"),
    ("POST", "/painel/configuracoes/{aba}"),
    ("POST", "/painel/configuracoes/testar"),
    ("POST", "/painel/configuracoes/ativar"),
    ("POST", "/painel/configuracoes/testar-ia"),
    ("POST", "/painel/configuracoes/informacoes"),
    ("POST", "/painel/configuracoes/dados/horario"),
    ("POST", "/painel/configuracoes/dados/fatos"),
    ("POST", "/painel/configuracoes/dados/servicos"),
    ("POST", "/painel/configuracoes/informacoes/organizar"),
    ("POST", "/painel/configuracoes/informacoes/nos/{no_id}"),
    ("POST", "/painel/configuracoes/informacoes/publicar"),
    ("POST", "/painel/aprendizados/{aprendizado_id}/aprovar"),
    ("POST", "/painel/aprendizados/{aprendizado_id}/descartar"),
}


def _rotas_planas(rotas):
    """FastAPI recente envolve cada include_router em _IncludedRouter; desce até as rotas."""
    for rota in rotas:
        sub = getattr(getattr(rota, "original_router", None), "routes", None)
        if sub is not None:
            yield from _rotas_planas(sub)
        elif hasattr(rota, "methods"):
            yield rota


def test_rotas_do_painel_nao_mudaram():
    achadas = {
        (metodo, rota.path)
        for rota in _rotas_planas(app.routes)
        for metodo in rota.methods
        if rota.path.startswith("/painel") or rota.path == "/health"
    }
    assert achadas == ROTAS_ESPERADAS
