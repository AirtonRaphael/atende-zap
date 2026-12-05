NOVO = {
    "pergunta": "Abre feriado?",
    "resposta": "Sim, horário normal.",
    "palavras_chave": "feriado",
}


def test_crud_completo(client):
    r = client.post("/faq", json=NOVO)
    assert r.status_code == 201
    faq_id = r.json()["id"]
    assert r.json()["ativo"] is True

    assert client.get(f"/faq/{faq_id}").json()["pergunta"] == "Abre feriado?"

    r = client.patch(f"/faq/{faq_id}", json={"ativo": False})
    assert r.status_code == 200
    assert r.json()["ativo"] is False
    assert r.json()["resposta"] == "Sim, horário normal."  # campo não enviado fica igual

    assert client.delete(f"/faq/{faq_id}").status_code == 204
    assert client.get(f"/faq/{faq_id}").status_code == 404


def test_listar_apenas_ativos(client):
    client.post("/faq", json=NOVO)
    client.post("/faq", json={**NOVO, "pergunta": "Inativa?", "ativo": False})
    assert len(client.get("/faq").json()) == 2
    ativos = client.get("/faq", params={"apenas_ativos": True}).json()
    assert [f["pergunta"] for f in ativos] == ["Abre feriado?"]


def test_validacao_texto_vazio(client):
    assert client.post("/faq", json={**NOVO, "pergunta": ""}).status_code == 422


def test_404_em_patch_e_delete(client):
    assert client.patch("/faq/999", json={"ativo": False}).status_code == 404
    assert client.delete("/faq/999").status_code == 404
