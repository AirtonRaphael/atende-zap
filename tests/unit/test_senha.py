from app.core.senha import hash_senha, verificar_senha


def test_hash_senha_nao_retorna_a_senha_em_texto_puro():
    hash_ = hash_senha("segredo123")
    assert hash_ != "segredo123"


def test_verificar_senha_aceita_senha_correta():
    hash_ = hash_senha("segredo123")
    assert verificar_senha("segredo123", hash_) is True


def test_verificar_senha_rejeita_senha_errada():
    hash_ = hash_senha("segredo123")
    assert verificar_senha("outra-senha", hash_) is False


def test_hash_senha_gera_hashes_diferentes_para_a_mesma_senha():
    assert hash_senha("segredo123") != hash_senha("segredo123")
