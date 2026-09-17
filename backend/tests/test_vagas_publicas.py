"""Visibilidade pública versus administrativa de vagas (item 1 da
PENDENCIAS_TECNICAS.md — GET /api/vagas e /api/vagas/{id})."""


def test_listagem_sem_auth_so_mostra_publicada(client, criar_vaga):
    criar_vaga(titulo="Publicada", status="publicada")
    criar_vaga(titulo="Rascunho", status="rascunho")

    resposta = client.get("/api/vagas")

    assert resposta.status_code == 200
    titulos = [v["titulo"] for v in resposta.json()]
    assert titulos == ["Publicada"]


def test_status_all_sem_auth_e_ignorado_mostra_so_publicada(client, criar_vaga):
    criar_vaga(titulo="Publicada", status="publicada")
    criar_vaga(titulo="Aguardando", status="aguardando_aprovacao")

    resposta = client.get("/api/vagas?status=all")

    assert resposta.status_code == 200
    titulos = [v["titulo"] for v in resposta.json()]
    assert titulos == ["Publicada"]


def test_status_especifico_nao_publico_sem_auth_e_ignorado(client, criar_vaga):
    criar_vaga(titulo="Publicada", status="publicada")
    criar_vaga(titulo="Rascunho", status="rascunho")

    resposta = client.get("/api/vagas?status=rascunho")

    titulos = [v["titulo"] for v in resposta.json()]
    assert titulos == ["Publicada"]


def test_recrutador_sem_permissao_de_vagas_ve_so_publicada(client, criar_vaga, criar_recrutador, criar_perfil_acesso, token_recrutador):
    criar_vaga(titulo="Publicada", status="publicada")
    criar_vaga(titulo="Rascunho", status="rascunho")
    criar_perfil_acesso("so_dashboard", dashboard="visualizar")
    recrutador = criar_recrutador(perfil="so_dashboard")

    resposta = client.get("/api/vagas?status=all", headers=token_recrutador(recrutador))

    titulos = [v["titulo"] for v in resposta.json()]
    assert titulos == ["Publicada"]


def test_recrutador_com_permissao_de_vagas_ve_status_all(client, criar_vaga, criar_recrutador, criar_perfil_acesso, token_recrutador):
    criar_vaga(titulo="Publicada", status="publicada")
    criar_vaga(titulo="Rascunho", status="rascunho")
    criar_perfil_acesso("ve_vagas", vagas="visualizar")
    recrutador = criar_recrutador(perfil="ve_vagas")

    resposta = client.get("/api/vagas?status=all", headers=token_recrutador(recrutador))

    titulos = {v["titulo"] for v in resposta.json()}
    assert titulos == {"Publicada", "Rascunho"}


def test_obter_vaga_nao_publica_sem_permissao_da_404(client, criar_vaga):
    vaga = criar_vaga(titulo="Rascunho", status="rascunho")

    resposta = client.get(f"/api/vagas/{vaga.id}")

    assert resposta.status_code == 404


def test_obter_vaga_nao_publica_com_permissao_funciona(client, criar_vaga, criar_recrutador, criar_perfil_acesso, token_recrutador):
    vaga = criar_vaga(titulo="Rascunho", status="rascunho")
    criar_perfil_acesso("ve_vagas", vagas="visualizar")
    recrutador = criar_recrutador(perfil="ve_vagas")

    resposta = client.get(f"/api/vagas/{vaga.id}", headers=token_recrutador(recrutador))

    assert resposta.status_code == 200
    assert resposta.json()["titulo"] == "Rascunho"


def test_obter_vaga_publica_sem_auth_funciona(client, criar_vaga):
    vaga = criar_vaga(titulo="Publicada", status="publicada")

    resposta = client.get(f"/api/vagas/{vaga.id}")

    assert resposta.status_code == 200


def test_stats_exige_permissao_de_dashboard(client, criar_vaga, criar_recrutador, criar_perfil_acesso, token_recrutador):
    criar_vaga(status="publicada")

    assert client.get("/api/stats").status_code == 401

    criar_perfil_acesso("sem_dashboard", vagas="editar")
    recrutador_sem_dashboard = criar_recrutador(email="a@teste.com", perfil="sem_dashboard")
    assert client.get("/api/stats", headers=token_recrutador(recrutador_sem_dashboard)).status_code == 403

    criar_perfil_acesso("com_dashboard", dashboard="visualizar")
    recrutador_com_dashboard = criar_recrutador(email="b@teste.com", perfil="com_dashboard")
    assert client.get("/api/stats", headers=token_recrutador(recrutador_com_dashboard)).status_code == 200
