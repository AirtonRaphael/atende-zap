def test_middleware_gera_e_devolve_request_id(client):
    r = client.get("/health")
    assert r.headers["X-Request-ID"]


def test_middleware_propaga_id_recebido(client):
    r = client.get("/health", headers={"X-Request-ID": "abc-123"})
    assert r.headers["X-Request-ID"] == "abc-123"


def test_middleware_rejeita_id_malicioso_e_gera_outro(client):
    r = client.get("/health", headers={"X-Request-ID": "linha\ninjetada"})
    assert "\n" not in r.headers["X-Request-ID"]
    assert r.headers["X-Request-ID"] != "linha\ninjetada"
