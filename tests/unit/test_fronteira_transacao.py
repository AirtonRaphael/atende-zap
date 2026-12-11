"""Guarda a fronteira de transação única: serviços não confirmam, salvo as exceções
documentadas em docs/arquitetura.md. Quem confirma é a rota (a borda)."""
import ast
from pathlib import Path

SERVICOS = Path(__file__).resolve().parents[2] / "app" / "services"

# (arquivo, função): só estas podem chamar session.commit() dentro de um serviço.
EXCECOES = {
    ("agenda.py", "agendar"),
    ("configuracao.py", "obter"),
    ("conversa.py", "processar"),
    ("conversa.py", "_responder_bot"),  # chamada só por processar, mesma transação
}


def _funcoes_com_commit(caminho: Path) -> set[str]:
    arvore = ast.parse(caminho.read_text())
    achadas: set[str] = set()

    class Visitante(ast.NodeVisitor):
        def visit_FunctionDef(self, no: ast.FunctionDef) -> None:
            for filho in ast.walk(no):
                if (
                    isinstance(filho, ast.Call)
                    and isinstance(filho.func, ast.Attribute)
                    and filho.func.attr == "commit"
                ):
                    achadas.add(no.name)
            self.generic_visit(no)

    Visitante().visit(arvore)
    return achadas


def test_so_as_excecoes_documentadas_confirmam_dentro_de_um_servico():
    inesperadas: list[str] = []
    for caminho in sorted(SERVICOS.glob("*.py")):
        for funcao in _funcoes_com_commit(caminho):
            if (caminho.name, funcao) not in EXCECOES:
                inesperadas.append(f"{caminho.name}:{funcao}")
    assert inesperadas == []


def test_todas_as_excecoes_ainda_existem_e_confirmam():
    for arquivo, funcao in EXCECOES:
        caminho = SERVICOS / arquivo
        assert caminho.exists(), f"{arquivo} não existe mais; atualize EXCECOES"
        assert funcao in _funcoes_com_commit(caminho), (
            f"{arquivo}:{funcao} não confirma mais; remova de EXCECOES ou restaure o commit"
        )
