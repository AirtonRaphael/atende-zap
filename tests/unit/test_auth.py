def test_get_login_renderiza_sem_erro(client):
    resp = client.get("/login")
    assert resp.status_code == 200
    assert "login" in resp.text.lower()
